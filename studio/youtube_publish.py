"""Resumable YouTube Data API v3 Publisher: MP4 upload, AI thumbnails, playlists, captions & ledger.

Zero heavy third-party Google SDKs: uses pure Python stdlib resumable chunked uploads
(8 MB Content-Range chunks with automatic crash/network resume), QA safety gating,
daily quota tracking, and a per-book duplicate-safe publish ledger.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import diagnostics
import storage
from storage import StudioError, directory, read, safe, write
import youtube_ai
import youtube_auth

YT_UPLOAD_BASE = "https://www.googleapis.com/upload/youtube/v3"
CHUNK_BYTES = 8 * 1024 * 1024  # 8 MB (multiple of 256 KB required by Google Resumable Upload)

DEFAULTS = {
    "auto_publish": False,
    "privacy": "private",         # private | unlisted | public | scheduled
    "drip_days": 1,               # schedule gap in days for multi-chapter drip
    "drip_hour": 9,               # local hour (0-23) when scheduling
    "playlist_mode": "auto",      # auto | existing | none
    "playlist_id": "",
    "playlist_title": "",
    "upload_captions": True,
    "require_qa_pass": True,
}


def global_defaults():
    cfg = dict(DEFAULTS)
    saved = read(storage.DATA / "youtube_publish.json", {})
    if isinstance(saved, dict):
        cfg.update(saved)
    return cfg


def save_global_defaults(values):
    cfg = global_defaults()
    cfg.update({k: values[k] for k in DEFAULTS if k in values})
    write(storage.DATA / "youtube_publish.json", cfg)
    return cfg


def defaults(prefs=None):
    cfg = global_defaults()
    if isinstance(prefs, dict) and isinstance(prefs.get("youtube_publish"), dict):
        cfg.update(prefs["youtube_publish"])
    return cfg


def normalize_chapter_key(name):
    """Normalize a chapter title or export stem (ignoring 001/013 track prefixes and edition IDs)."""
    s = str(name or "").strip()
    if "/" in s:
        s = s.rsplit("/", 1)[-1]
    s = re.sub(r"\.mp4$", "", s, flags=re.I)
    s = re.sub(r"\s*-\s*Preview$", "", s, flags=re.I)
    s = re.sub(r"^\d{1,4}\s*[-_.]\s*", "", s)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s


def extract_chapter_number(name):
    """Extract integer chapter number (e.g., 'Chapter 13 ...' -> 13) for ordered playlist placement."""
    s = str(name or "")
    m = re.search(r"(?i)\bchapter\s+(\d+)\b", s)
    if m:
        return int(m.group(1))
    m2 = re.search(r"(?i)\bch\.?\s*(\d+)\b", s)
    if m2:
        return int(m2.group(1))
    return None


def ledger_path(root):
    return safe(Path(root) / "youtube_uploads.json")


def series_playlist_path(root):
    return safe(Path(root) / "youtube_series.json")


def load_series_playlist(root):
    """Return the saved YouTube playlist linked to this book series ({id, title}), or None."""
    data = read(series_playlist_path(root), {})
    if isinstance(data, dict) and data.get("id"):
        return data
    return None


def save_series_playlist(root, playlist_id, title):
    entry = dict(
        id=str(playlist_id),
        title=str(title),
        updated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    write(series_playlist_path(root), entry)
    return entry


def canonical_series_playlist_title(book_title, has_figures=True, publisher=""):
    clean = " ".join(str(book_title or "Audiobook").split()).strip()
    pub = " ".join(str(publisher or "").split()).strip()
    if pub and pub.lower() not in clean.lower():
        clean = f"{pub} {clean}"
    suffix = " — Full Audiobook + Synced Diagrams" if has_figures else " — Full Audiobook"
    if len(clean) + len(suffix) > 140:
        clean = clean[:140 - len(suffix) - 1].rsplit(" ", 1)[0] + "…"
    return f"{clean}{suffix}"


def load_ledger(root):
    data = read(ledger_path(root), {})
    return data if isinstance(data, dict) else {}


def save_ledger_entry(root, edition, stem, entry):
    data = load_ledger(root)
    key = f"{edition}/{stem}"
    ch_key = normalize_chapter_key(entry.get("chapter_title") or stem)
    ch_num = entry.get("chapter_number")
    if ch_num is None:
        ch_num = extract_chapter_number(entry.get("chapter_title") or stem)
    enriched = dict(
        entry,
        chapter_key=ch_key,
        chapter_title=entry.get("chapter_title") or re.sub(r"^\d{3}\s*-\s*", "", stem).strip(),
        chapter_number=ch_num,
        updated_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )
    data[key] = enriched
    write(ledger_path(root), data)
    return data[key]


def existing_upload(root, edition, stem):
    return load_ledger(root).get(f"{edition}/{stem}")


def find_uploaded_chapter(root, chapter_title_or_stem, edition=None):
    """Find an already-published chapter across ANY edition or track number in this book."""
    ledger = load_ledger(root)
    if edition:
        exact = ledger.get(f"{edition}/{chapter_title_or_stem}")
        if exact and exact.get("video_id"):
            return exact
    target_key = normalize_chapter_key(chapter_title_or_stem)
    if not target_key:
        return None
    for key, entry in ledger.items():
        if not isinstance(entry, dict) or not entry.get("video_id"):
            continue
        entry_key = entry.get("chapter_key") or normalize_chapter_key(entry.get("chapter_title") or key)
        if entry_key == target_key:
            return entry
    return None


def published_chapters_map(root):
    """Return {normalized_chapter_key: ledger_entry} for all chapters already uploaded for this book."""
    out = {}
    for key, entry in load_ledger(root).items():
        if not isinstance(entry, dict) or not entry.get("video_id"):
            continue
        ck = entry.get("chapter_key") or normalize_chapter_key(entry.get("chapter_title") or key)
        if ck:
            out[ck] = entry
    return out


def quota_stats():
    """Return today's local API upload & unit usage counter (UTC day)."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    q = read(storage.DATA / "youtube_quota.json", {})
    if q.get("date") != today:
        return dict(date=today, uploads=0, units=0)
    return dict(date=today, uploads=int(q.get("uploads", 0)), units=int(q.get("units", 0)))


def _record_quota(uploads=0, units=0):
    q = quota_stats()
    q["uploads"] += uploads
    q["units"] += units
    write(storage.DATA / "youtube_quota.json", q)
    return q


def next_schedule_iso(drip_days=1, drip_hour=9, slot_index=0):
    """Compute an RFC 3339 UTC publishAt timestamp at the user's local drip hour."""
    local_now = datetime.now().astimezone()
    target_local = (local_now + timedelta(days=max(1, int(drip_days)) * (slot_index + 1))).replace(
        hour=max(0, min(23, int(drip_hour))), minute=0, second=0, microsecond=0,
    )
    if target_local <= local_now + timedelta(minutes=20):
        target_local += timedelta(days=1)
    return target_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _session_file(mp4_path, title):
    key = hashlib.sha256(f"{Path(mp4_path).resolve()}|{Path(mp4_path).stat().st_size}|{title}".encode("utf8")).hexdigest()[:16]
    return safe(directory(storage.DATA / "temp") / f"yt_upload_session_{key}.json")


def _probe_resume_offset(upload_url, total_size, access_token):
    """Ask Google how many bytes of a resumable upload session are already stored."""
    req = urllib.request.Request(
        upload_url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Length": "0",
            "Content-Range": f"bytes */{total_size}",
            "User-Agent": "AudiobookFromPDF/1.0",
        },
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            if resp.status in (200, 201):
                return total_size, json.loads(resp.read().decode("utf8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 308:
            rng = exc.headers.get("Range", "")
            if rng.startswith("bytes=0-"):
                return int(rng.split("-", 1)[1]) + 1, None
            return 0, None
        return -1, None
    except Exception:
        return -1, None
    return 0, None


def upload_video_resumable(
    access_token, mp4_path, title, description, tags=None,
    category_id="27", language="en", privacy="private", made_for_kids=False,
    publish_at=None, progress=lambda d, t, m: None, cancelled=lambda: False,
    chunk_size=CHUNK_BYTES,
):
    """Upload an MP4 file via YouTube Data API v3 Resumable Upload Protocol (8 MB chunks + crash resume)."""
    mp4 = Path(mp4_path).resolve()
    if not mp4.is_file() or mp4.stat().st_size == 0:
        raise StudioError("Video MP4 file is missing or empty.")
    total_size = mp4.stat().st_size

    effective_privacy = "private" if (privacy == "scheduled" or publish_at) else privacy
    if effective_privacy not in ("private", "unlisted", "public"):
        effective_privacy = "private"

    snippet = {
        "title": title[:100],
        "description": youtube_ai.sanitize_description(description)[:5000],
        "categoryId": str(category_id or "27"),
        "defaultLanguage": language or "en",
        "defaultAudioLanguage": language or "en",
    }
    if tags:
        snippet["tags"] = list(tags)

    status = {
        "privacyStatus": effective_privacy,
        "selfDeclaredMadeForKids": bool(made_for_kids),
    }
    if publish_at:
        status["publishAt"] = publish_at

    sess_path = _session_file(mp4, title)
    upload_url = ""
    offset = 0

    # Check if an interrupted upload session can be resumed cleanly
    if sess_path.is_file():
        saved = read(sess_path, {})
        if saved.get("upload_url") and saved.get("total_size") == total_size:
            probed_offset, completed_json = _probe_resume_offset(saved["upload_url"], total_size, access_token)
            if completed_json is not None:
                sess_path.unlink(missing_ok=True)
                return _parse_video_response(completed_json, requested_privacy=effective_privacy)
            if probed_offset >= 0:
                upload_url = saved["upload_url"]
                offset = probed_offset

    # Start a new resumable upload session if needed
    if not upload_url:
        progress(0, total_size, "Initializing resumable YouTube upload session…")
        init_url = f"{YT_UPLOAD_BASE}/videos?uploadType=resumable&part=snippet,status"
        meta_bytes = json.dumps({"snippet": snippet, "status": status}, ensure_ascii=False).encode("utf8")
        init_req = urllib.request.Request(
            init_url,
            data=meta_bytes,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(total_size),
                "X-Upload-Content-Type": "video/mp4",
                "User-Agent": "AudiobookFromPDF/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(init_req, timeout=45) as resp:
                upload_url = resp.headers.get("Location", "")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf8", errors="replace")
            raise StudioError(f"YouTube upload could not start (HTTP {exc.code}): {detail[:260]}") from exc
        except Exception as exc:
            raise StudioError(f"Could not connect to YouTube upload server: {exc}") from exc
        if not upload_url:
            raise StudioError("YouTube did not return a resumable upload session URL.")
        write(sess_path, {"upload_url": upload_url, "total_size": total_size})

    # Stream chunks with automatic retry & live MB/s progress
    t0 = time.monotonic()
    start_offset = offset
    result_json = None

    with mp4.open("rb") as fh:
        while offset < total_size:
            if cancelled():
                raise StudioError("YouTube upload paused. Click Publish again anytime to resume where you left off.")
            fh.seek(offset)
            chunk = fh.read(min(chunk_size, total_size - offset))
            if not chunk:
                break
            end = offset + len(chunk) - 1
            for attempt in range(6):
                if cancelled():
                    raise StudioError("YouTube upload paused. Progress is saved to resume later.")
                req = urllib.request.Request(
                    upload_url,
                    data=chunk,
                    headers={
                        "Authorization": f"Bearer {access_token}",
                        "Content-Type": "video/mp4",
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {offset}-{end}/{total_size}",
                        "User-Agent": "AudiobookFromPDF/1.0",
                    },
                    method="PUT",
                )
                try:
                    with urllib.request.urlopen(req, timeout=120) as resp:
                        body = resp.read()
                        result_json = json.loads(body.decode("utf8")) if body else {}
                        offset = end + 1
                        break
                except urllib.error.HTTPError as exc:
                    if exc.code == 308:
                        rng = exc.headers.get("Range", "")
                        if rng.startswith("bytes=0-"):
                            offset = int(rng.split("-", 1)[1]) + 1
                        else:
                            offset = end + 1
                        break
                    if exc.code in (429, 500, 502, 503, 504) and attempt < 5:
                        time.sleep(min(16, 2 ** attempt))
                        probed, done_json = _probe_resume_offset(upload_url, total_size, access_token)
                        if done_json is not None:
                            result_json = done_json
                            offset = total_size
                            break
                        if probed >= 0 and probed != offset:
                            offset = probed
                            break
                        continue
                    detail = exc.read().decode("utf8", errors="replace")
                    raise StudioError(f"YouTube upload failed (HTTP {exc.code}): {detail[:260]}") from exc
                except (TimeoutError, OSError, urllib.error.URLError) as exc:
                    if attempt < 5:
                        time.sleep(min(16, 2 ** attempt))
                        continue
                    raise StudioError(f"Network interrupted during upload at {offset / 2**20:.1f} MB. Click Publish to resume.") from exc

            elapsed = max(0.05, time.monotonic() - t0)
            mb_s = ((offset - start_offset) / 2**20) / elapsed
            pct = 100.0 * offset / total_size
            progress(
                offset, total_size,
                f"Uploading to YouTube  ·  {offset / 2**20:.1f} / {total_size / 2**20:.1f} MB ({pct:.0f}%)  ·  {mb_s:.1f} MB/s",
            )

    sess_path.unlink(missing_ok=True)
    if not result_json or not result_json.get("id"):
        raise StudioError("Upload finished, but YouTube did not return a video ID.")
    _record_quota(uploads=1, units=1600)
    return _parse_video_response(result_json, requested_privacy=effective_privacy)


def _parse_video_response(resp_json, requested_privacy="private"):
    vid = resp_json.get("id", "")
    actual_privacy = (resp_json.get("status") or {}).get("privacyStatus", requested_privacy)
    return {
        "video_id": vid,
        "watch_url": f"https://www.youtube.com/watch?v={vid}",
        "studio_url": f"https://studio.youtube.com/video/{vid}/edit",
        "privacy": actual_privacy,
        "audit_locked_private": (requested_privacy != "private" and actual_privacy == "private"),
    }


def _ensure_under_2mb_jpeg(thumb_path):
    p = Path(thumb_path)
    raw = p.read_bytes()
    if p.suffix.lower() in (".jpg", ".jpeg") and len(raw) <= 1_980_000:
        return raw, "image/jpeg"
    if p.suffix.lower() == ".png" and len(raw) <= 1_980_000:
        return raw, "image/png"
    import video
    video._ensure_qt()
    from PySide6.QtGui import QImage
    img = QImage(str(p))
    tmp = safe(directory(storage.DATA / "temp") / f"thumb_upload_{os.getpid()}.jpg")
    for q in (90, 82, 74):
        img.save(str(tmp), "JPG", q)
        if tmp.stat().st_size <= 1_950_000:
            break
    data = tmp.read_bytes()
    tmp.unlink(missing_ok=True)
    return data, "image/jpeg"


def set_thumbnail(access_token, video_id, thumb_path):
    """Upload custom 1280x720 thumbnail (< 2 MB) to a YouTube video."""
    p = Path(thumb_path)
    if not p.is_file():
        return dict(ok=False, note="Thumbnail file missing.")
    data, mime = _ensure_under_2mb_jpeg(p)
    url = f"{YT_UPLOAD_BASE}/thumbnails/set?videoId={urllib.parse.quote(video_id)}&uploadType=media"
    req = urllib.request.Request(
        url, data=data,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": mime,
            "Content-Length": str(len(data)),
            "User-Agent": "AudiobookFromPDF/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45):
            _record_quota(units=50)
            return dict(ok=True, note="Custom AI thumbnail uploaded.")
    except urllib.error.HTTPError as exc:
        if exc.code == 403:
            return dict(
                ok=False,
                note="Channel needs one-time phone verification in YouTube Studio → Settings → Feature Eligibility for custom thumbnails.",
            )
        detail = exc.read().decode("utf8", errors="replace")
        return dict(ok=False, note=f"Thumbnail upload warning (HTTP {exc.code}): {detail[:180]}")
    except Exception as exc:
        return dict(ok=False, note=f"Thumbnail upload warning: {exc}")


def ensure_playlist(access_token, title, privacy="public", description=""):
    """Find an existing channel playlist matching title, or create it cleanly."""
    clean_title = " ".join(str(title or "").split())[:150]
    if not clean_title:
        return None
    existing = youtube_auth.list_playlists(access_token)
    for pl in existing:
        if pl["title"].strip().lower() == clean_title.lower():
            return pl
    pl_privacy = privacy if privacy in ("private", "unlisted", "public") else "public"
    created = youtube_auth.api_json(
        "POST", "playlists", access_token,
        params={"part": "snippet,status"},
        body={
            "snippet": {"title": clean_title, "description": description[:4000]},
            "status": {"privacyStatus": pl_privacy},
        },
    )
    _record_quota(units=50)
    return {
        "id": created.get("id", ""),
        "title": clean_title,
        "privacy": pl_privacy,
        "item_count": 0,
    }


def add_to_playlist(access_token, playlist_id, video_id, retry_on_new=False, chapter_number=None, ledger=None):
    """Append or chapter-order insert a video into a playlist (with propagation retry and duplicate guard)."""
    if not playlist_id or not video_id:
        return dict(ok=False, note="No playlist selected.", not_found=False)
    # Build video_id -> chapter_number lookup from local ledger so we can sort chapters cleanly even if YouTube title omits "Chapter N"
    vid_to_chap = {}
    for k, e in (ledger or {}).items():
        if isinstance(e, dict) and e.get("video_id"):
            cn = e.get("chapter_number")
            if cn is None:
                cn = extract_chapter_number(e.get("chapter_title") or k)
            if cn is not None:
                vid_to_chap[e["video_id"]] = int(cn)

    attempts = 4 if retry_on_new else 1
    last_err = None
    last_not_found = False
    for attempt in range(attempts):
        if attempt > 0:
            time.sleep(2.5 * attempt)
        try:
            items_resp = youtube_auth.api_json(
                "GET", "playlistItems", access_token,
                params={"part": "snippet", "playlistId": playlist_id, "maxResults": 50},
            )
            existing_items = items_resp.get("items") or []
            for it in existing_items:
                rid = (it.get("snippet") or {}).get("resourceId", {}).get("videoId")
                if rid == video_id:
                    return dict(ok=True, note="Already in playlist.", not_found=False)

            snippet_body = {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
            # Compute sorted 0-based playlist position when chapter_number is known (e.g., Chapter 1 lands before Chapter 13!)
            if chapter_number is not None and existing_items:
                insert_pos = None
                for idx, it in enumerate(existing_items):
                    sn = it.get("snippet") or {}
                    rid = sn.get("resourceId", {}).get("videoId", "")
                    other_num = vid_to_chap.get(rid)
                    if other_num is None:
                        other_num = extract_chapter_number(sn.get("title", ""))
                    if other_num is not None and int(chapter_number) < int(other_num):
                        insert_pos = idx
                        break
                if insert_pos is not None:
                    snippet_body["position"] = insert_pos

            youtube_auth.api_json(
                "POST", "playlistItems", access_token,
                params={"part": "snippet"},
                body={"snippet": snippet_body},
            )
            _record_quota(units=50)
            pos_note = f" (placed at position #{snippet_body['position'] + 1})" if "position" in snippet_body else ""
            return dict(ok=True, note=f"Added to playlist{pos_note}.", not_found=False)
        except Exception as exc:
            last_err = exc
            last_not_found = getattr(exc, "http_status", 0) == 404 or getattr(exc, "yt_reason", "") == "playlistNotFound"
            if not (retry_on_new and last_not_found):
                break
    return dict(ok=False, note=f"Playlist warning: {last_err}", not_found=last_not_found)


def upload_captions(access_token, video_id, srt_path, language="en", name="English (AudiobookFromPDF)"):
    """Upload sample-accurate English .srt captions track via multipart/related."""
    p = Path(srt_path) if srt_path else None
    if not p or not p.is_file():
        return dict(ok=False, note="No .srt caption file present.")
    boundary = f"audiobook_{uuid.uuid4().hex}"
    meta_json = json.dumps({
        "snippet": {"videoId": video_id, "language": language, "name": name, "isDraft": False}
    }).encode("utf8")
    srt_bytes = p.read_bytes()
    body = (
        f"--{boundary}\r\n"
        "Content-Type: application/json; charset=UTF-8\r\n\r\n"
    ).encode("utf8") + meta_json + (
        f"\r\n--{boundary}\r\n"
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("utf8") + srt_bytes + f"\r\n--{boundary}--\r\n".encode("utf8")

    url = f"{YT_UPLOAD_BASE}/captions?part=snippet&uploadType=multipart"
    req = urllib.request.Request(
        url, data=body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
            "Content-Length": str(len(body)),
            "User-Agent": "AudiobookFromPDF/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60):
            _record_quota(units=400)
            return dict(ok=True, note="Synced English captions (.srt) uploaded.")
    except Exception as exc:
        return dict(ok=False, note=f"Captions upload warning: {exc}")


def update_video_metadata(access_token, video_id, package, privacy=None, update_thumbnail=True):
    """Update title, description, tags, and optionally thumbnail on an already-uploaded YouTube video."""
    body = {
        "id": video_id,
        "snippet": {
            "title": package["title"][:100],
            "description": youtube_ai.sanitize_description(package["description"])[:5000],
            "tags": package.get("tags") or [],
            "categoryId": str(package.get("category_id") or "27"),
            "defaultLanguage": package.get("language") or "en",
        },
    }
    parts = "snippet"
    if privacy in ("private", "unlisted", "public"):
        body["status"] = {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(package.get("made_for_kids", False)),
        }
        parts = "snippet,status"
    youtube_auth.api_json("PUT", "videos", access_token, params={"part": parts}, body=body)
    _record_quota(units=50)
    thumb_res = None
    if update_thumbnail and package.get("selected_thumbnail") and Path(package["selected_thumbnail"]).is_file():
        thumb_res = set_thumbnail(access_token, video_id, package["selected_thumbnail"])
    return dict(video_id=video_id, thumbnail=thumb_res)


def _publish_single_chapter(
    root, book, prefs, edition, mp4_path, package, cfg,
    progress, cancelled, allow_duplicate, schedule_slot,
):
    """Upload one rendered chapter MP4 + AI thumbnail + sorted series playlist + captions."""
    stem = Path(mp4_path).stem
    chapter_title = (package or {}).get("chapter_title") or re.sub(r"^\d{3}\s*-\s*", "", stem).strip()
    chapter_num = extract_chapter_number(chapter_title)

    # 1. Cross-edition duplicate-safe chapter check!
    prev = find_uploaded_chapter(root, chapter_title, edition=edition)
    if prev and prev.get("video_id") and not allow_duplicate:
        progress(100, 100, f"Skipped (already on YouTube): {chapter_title} · {prev['watch_url']}")
        return dict(prev, skipped_duplicate=True)

    # 2. Ensure AI publish package exists for THIS specific chapter MP4
    if package is None:
        progress(5, 100, f"Preparing AI YouTube metadata & Vision thumbnails for {chapter_title}…")
        package = youtube_ai.build_publish_package(
            root, book, prefs, edition,
            progress=lambda d, t, m: progress(5 + int(20 * d / max(1, t)), 100, m),
            cancelled=cancelled,
            mp4_path=mp4_path,
        )

    # 3. Pre-Upload QA Safety Gate
    if cfg.get("require_qa_pass", True) and package.get("qa_overall") == "FAIL":
        raise StudioError(
            f"Upload blocked by Automated QA Gate for {chapter_title} because QA-Report.txt reported a FAIL check. "
            "Inspect the QA report and fix the issue before publishing."
        )

    mp4 = Path(package["mp4"])
    stem = mp4.stem

    # 4. Valid OAuth Access Token
    progress(26, 100, "Verifying YouTube channel sign-in…")
    token = youtube_auth.get_valid_access_token()

    # 5. Resumable Chunked Video Upload
    privacy = cfg.get("privacy", "private")
    publish_at = next_schedule_iso(cfg.get("drip_days", 1), cfg.get("drip_hour", 9), schedule_slot) if privacy == "scheduled" else None
    up = upload_video_resumable(
        access_token=token,
        mp4_path=mp4,
        title=package["title"],
        description=package["description"],
        tags=package.get("tags"),
        category_id=package.get("category_id", "27"),
        language=package.get("language", "en"),
        privacy=privacy,
        made_for_kids=package.get("made_for_kids", False),
        publish_at=publish_at,
        progress=lambda d, t, m: progress(28 + int(56 * d / max(1, t)), 100, m),
        cancelled=cancelled,
    )
    video_id = up["video_id"]

    warnings = []
    if up.get("audit_locked_private"):
        warnings.append(
            "YouTube kept this video Private because your Google Cloud project hasn't completed the free YouTube API Audit yet. "
            "Click 'Open in YouTube Studio' to flip it Public in one click."
        )

    # 6. Upload AI-Chosen Custom Thumbnail
    thumb_path = package.get("selected_thumbnail") or ""
    thumb_res = dict(ok=False, note="No thumbnail selected.")
    if thumb_path and Path(thumb_path).is_file():
        progress(86, 100, "Uploading AI-selected 1280×720 thumbnail…")
        thumb_res = set_thumbnail(token, video_id, thumb_path)
        if not thumb_res["ok"]:
            warnings.append(thumb_res["note"])

    # 7. Book-Series Playlist Persistence with automatic numerical chapter ordering!
    playlist_info = None
    pl_mode = cfg.get("playlist_mode", "auto")
    ledger_now = load_ledger(root)
    if pl_mode == "existing" and cfg.get("playlist_id"):
        progress(91, 100, "Adding chapter to your selected playlist…")
        pl_add = add_to_playlist(token, cfg["playlist_id"], video_id, chapter_number=chapter_num, ledger=ledger_now)
        if pl_add["ok"]:
            save_series_playlist(root, cfg["playlist_id"], cfg.get("playlist_title") or "Selected Playlist")
        playlist_info = dict(id=cfg["playlist_id"], title=cfg.get("playlist_title", ""), ok=pl_add["ok"], note=pl_add["note"], created=False)
        if not pl_add["ok"]:
            warnings.append(pl_add["note"])
    elif pl_mode == "auto":
        saved_series = load_series_playlist(root)
        pl_title = (
            (saved_series or {}).get("title")
            or cfg.get("playlist_title")
            or canonical_series_playlist_title(package.get("book_title", "Audiobook"), has_figures=True)
        )
        pl_desc = (
            f"Complete chapter-by-chapter study audiobook series for {package.get('book_title', 'this book')} "
            "with synced textbook diagrams, live captions, and auto-balanced study music."
        )
        if package.get("is_noncommercial"):
            pl_desc += "\n\nShared free for non-commercial educational study under Creative Commons."
        try:
            created_new = False
            if saved_series and saved_series.get("id"):
                progress(91, 100, f"Adding chapter to series playlist: {saved_series['title'][:42]}…")
                pl_add = add_to_playlist(token, saved_series["id"], video_id, chapter_number=chapter_num, ledger=ledger_now)
                if pl_add.get("not_found"):
                    pl = ensure_playlist(token, pl_title, privacy="private" if up["privacy"] == "private" else "public", description=pl_desc)
                    created_new = True
                    if pl and pl.get("id"):
                        save_series_playlist(root, pl["id"], pl["title"])
                        pl_add = add_to_playlist(token, pl["id"], video_id, retry_on_new=True, chapter_number=chapter_num, ledger=ledger_now)
                        playlist_info = dict(id=pl["id"], title=pl["title"], ok=pl_add["ok"], note=pl_add["note"], created=True)
                else:
                    playlist_info = dict(id=saved_series["id"], title=saved_series["title"], ok=pl_add["ok"], note=pl_add["note"], created=False)
            else:
                progress(91, 100, f"Creating/linking series playlist: {pl_title[:42]}…")
                before_ids = {p["id"] for p in youtube_auth.list_playlists(token)}
                pl = ensure_playlist(token, pl_title, privacy="private" if up["privacy"] == "private" else "public", description=pl_desc)
                if pl and pl.get("id"):
                    created_new = pl["id"] not in before_ids
                    save_series_playlist(root, pl["id"], pl["title"])
                    pl_add = add_to_playlist(token, pl["id"], video_id, retry_on_new=created_new, chapter_number=chapter_num, ledger=ledger_now)
                    playlist_info = dict(id=pl["id"], title=pl["title"], ok=pl_add["ok"], note=pl_add["note"], created=created_new)
            if playlist_info and not playlist_info.get("ok"):
                warnings.append(playlist_info.get("note", "Could not add video to series playlist."))
        except Exception as exc:
            warnings.append(f"Playlist step warning: {exc}")

    # 8. Upload Synced English Closed Captions (.srt)
    cap_res = dict(ok=False, note="Captions skipped.")
    if cfg.get("upload_captions", True) and package.get("srt") and Path(package["srt"]).is_file():
        progress(96, 100, "Uploading synced English closed captions (.srt)…")
        cap_res = upload_captions(token, video_id, package["srt"])
        if not cap_res["ok"]:
            warnings.append(cap_res["note"])

    entry = dict(
        video_id=video_id,
        watch_url=up["watch_url"],
        studio_url=up["studio_url"],
        playlist_url=(f"https://www.youtube.com/playlist?list={playlist_info['id']}" if playlist_info and playlist_info.get("id") else ""),
        title=package["title"],
        chapter_title=chapter_title,
        chapter_number=chapter_num,
        privacy=up["privacy"],
        publish_at=publish_at or "",
        audit_locked_private=up.get("audit_locked_private", False),
        thumbnail_id=package.get("selected_thumbnail_id", ""),
        thumbnail_ok=thumb_res["ok"],
        playlist=playlist_info,
        captions_ok=cap_res["ok"],
        warnings=warnings,
        skipped_duplicate=False,
    )
    save_ledger_entry(root, edition, stem, entry)
    diagnostics.info(f"Published YouTube video {video_id} ({up['privacy']}) for {chapter_title}")
    progress(100, 100, f"Published {chapter_title} ({up['privacy']}) · {up['watch_url']}")
    return entry


def publish_edition(
    root, book, prefs, edition, package=None, publish_cfg=None,
    progress=lambda d, t, m: None, cancelled=lambda: False,
    allow_duplicate=False, schedule_slot=0,
):
    """Full automated QA-gated YouTube publishing pipeline across ALL rendered chapters in an edition."""
    cfg = dict(defaults(prefs))
    if isinstance(publish_cfg, dict):
        cfg.update(publish_cfg)

    if package is not None and package.get("mp4"):
        targets = [(Path(package["mp4"]), package)]
    else:
        mp4s = youtube_ai.list_export_mp4s(root, edition)
        if not mp4s:
            raise StudioError("No rendered YouTube MP4 found for this export yet. Create the YouTube video first.")
        targets = [(m, None) for m in mp4s]

    total_n = len(targets)
    results = []
    published_n = 0
    skipped_n = 0
    next_slot = int(schedule_slot)

    for idx, (mp4_path, pkg_override) in enumerate(targets):
        if cancelled():
            raise StudioError("YouTube publishing stopped. Any completed chapter uploads are saved.")
        prefix = f"[{idx + 1}/{total_n}] " if total_n > 1 else ""
        def sub_prog(d, t, m, _idx=idx, _pre=prefix):
            overall = int(((_idx + (d / max(1, t))) / total_n) * 100)
            progress(overall, 100, f"{_pre}{m}")

        res = _publish_single_chapter(
            root=root, book=book, prefs=prefs, edition=edition,
            mp4_path=mp4_path, package=pkg_override, cfg=cfg,
            progress=sub_prog, cancelled=cancelled,
            allow_duplicate=allow_duplicate, schedule_slot=next_slot,
        )
        results.append(res)
        if res.get("skipped_duplicate"):
            skipped_n += 1
        else:
            published_n += 1
            next_slot += 1

    # Keep full backwards-compatibility with single-chapter callers while returning batch stats!
    primary = next((r for r in reversed(results) if not r.get("skipped_duplicate")), results[-1])
    out = dict(primary)
    out.update(
        results=results,
        published_count=published_n,
        skipped_count=skipped_n,
        total_chapters=total_n,
    )
    if total_n > 1:
        progress(100, 100, f"Batch complete: {published_n} published, {skipped_n} already on YouTube (skipped).")
    return out

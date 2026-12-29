"""Per-chapter completion scanner & one-by-one overnight Auto-Queue planner.

Inspects existing local exports (MP3/M4B audio + 1080p MP4 video + QA reports)
and the YouTube upload ledger so the desktop studio can:
  1. Show live completion badges (✓ Audio, ✓ Video, ✓ YT) on every chapter.
  2. Render chapters strictly one-by-one (Audio -> Video + QA -> YouTube Publish).
  3. Automatically skip completed chapters and resume mid-stage (e.g. Audio -> Video
     or Video -> Publish) without re-rendering finished work.
  4. Handle YouTube daily upload quotas gracefully during overnight batch runs.
"""
from pathlib import Path
import re

import policy
import storage
from storage import read
import video
import youtube_publish


_QUOTA_PATTERNS = (
    "quotaexceeded",
    "uploadlimitexceeded",
    "ratelimitexceeded",
    "exceeded the number of videos",
    "daily limit",
    "quota",
)


def is_youtube_quota_error(message):
    """Return True when a YouTube API error indicates daily upload or quota exhaustion."""
    low = str(message or "").lower()
    return any(pat in low for pat in _QUOTA_PATTERNS)


def target_stage(prefs, yt_connected=False):
    """Return the active pipeline target stage: 'youtube', 'video', or 'audio'."""
    vcfg = video.defaults(prefs)
    if vcfg.get("enabled"):
        pcfg = youtube_publish.defaults(prefs)
        if pcfg.get("auto_publish") and yt_connected:
            return "youtube"
        return "video"
    return "audio"


def _chapter_has_content(book, chapter_idx, prefs):
    """Return True if this chapter has at least one narratable row under current prefs."""
    if chapter_idx < 0 or chapter_idx >= len(book.get("chapters") or ()):
        return False
    ch = book["chapters"][chapter_idx]
    first = int(prefs.get("first", 1))
    last = int(prefs.get("last", book.get("pages", 999999)))
    for r in ch.get("rows") or ():
        if first <= r["page"] <= last and policy.includes(r, prefs) and policy.wording(r, prefs):
            return True
    return False


def _scan_local_exports(root):
    """Inspect exports/<edition>/index.json newest-first to find finished local audio & MP4 per chapter."""
    exports_dir = Path(root) / "exports"
    if not exports_dir.is_dir():
        return {}

    editions = [p for p in exports_dir.iterdir() if p.is_dir() and (p / "index.json").is_file()]
    editions.sort(key=lambda p: p.stat().st_mtime, reverse=True)

    by_key = {}
    for exp_dir in editions:
        index = read(exp_dir / "index.json", [])
        if not isinstance(index, list) or not index:
            continue
        is_single = (len(index) == 1)
        for rec in index:
            if not isinstance(rec, dict):
                continue
            title = str(rec.get("title") or "").strip()
            audio_name = str(rec.get("file") or "").strip()
            if not title or not audio_name:
                continue
            ck = youtube_publish.normalize_chapter_key(title)
            if not ck:
                continue
            audio_path = exp_dir / audio_name
            if not (audio_path.is_file() and audio_path.stat().st_size >= 4096):
                continue

            stem = audio_path.stem
            mp4_path = exp_dir / f"{stem}.mp4"
            has_video = bool(mp4_path.is_file() and mp4_path.stat().st_size >= 16384)
            qa_overall = ""
            if has_video:
                qa_json = exp_dir / f"{stem} - QA-Report.json"
                if qa_json.is_file():
                    qa_data = read(qa_json, {})
                    qa_overall = str(qa_data.get("overall") or "")
                    if qa_overall == "FAIL":
                        has_video = False

            cur = by_key.get(ck)
            if cur is None:
                cur = dict(
                    has_audio=False, audio_edition="", audio_path="", audio_single=False,
                    has_video=False, video_edition="", video_path="", video_single=False,
                    qa_overall="",
                )
                by_key[ck] = cur

            # Record newest audio (preferring single-chapter edition for clean 1-chapter resume!)
            if (not cur["has_audio"]) or (is_single and not cur["audio_single"]):
                cur["has_audio"] = True
                cur["audio_edition"] = exp_dir.name
                cur["audio_path"] = str(audio_path)
                cur["audio_single"] = is_single

            # Record newest passing full MP4 (preferring single-chapter edition)
            if has_video and ((not cur["has_video"]) or (is_single and not cur["video_single"])):
                cur["has_video"] = True
                cur["video_edition"] = exp_dir.name
                cur["video_path"] = str(mp4_path)
                cur["video_single"] = is_single
                cur["qa_overall"] = qa_overall

    return by_key


def scan_chapter_status(root, book):
    """Return {chapter_index: status_dict} combining YouTube ledger + local completed exports."""
    if not root or not book:
        return {}
    pub_map = youtube_publish.published_chapters_map(root)
    local_map = _scan_local_exports(root)

    statuses = {}
    for i, ch in enumerate(book.get("chapters") or ()):
        title = str(ch.get("title") or "").strip()
        ck = youtube_publish.normalize_chapter_key(title)
        pub = pub_map.get(ck)
        loc = local_map.get(ck) or {}
        has_audio = bool(loc.get("has_audio"))
        has_video = bool(loc.get("has_video"))

        if pub:
            stage, badge = "youtube", "✓ YT"
        elif has_video:
            stage, badge = "video", "✓ Video"
        elif has_audio:
            stage, badge = "audio", "✓ Audio"
        else:
            stage, badge = "none", ""

        statuses[i] = dict(
            index=i,
            title=title,
            chapter_key=ck,
            stage=stage,
            badge=badge,
            has_audio=has_audio,
            has_video=has_video,
            audio_edition=loc.get("audio_edition", "") if loc.get("audio_single") else "",
            audio_path=loc.get("audio_path", ""),
            video_edition=loc.get("video_edition", "") if loc.get("video_single") else "",
            video_path=loc.get("video_path", ""),
            qa_overall=loc.get("qa_overall", ""),
            published=pub,
        )
    return statuses


def is_stage_complete(stage, goal):
    """Return True if a chapter's current stage satisfies the target pipeline goal."""
    rank = {"none": 0, "audio": 1, "video": 2, "youtube": 3}
    return rank.get(stage, 0) >= rank.get(goal, 1)


def build_chapter_queue(root, book, prefs, yt_connected=False, chapter_indices=None,
                        skip_completed=True, include_matter=False):
    """Plan an ordered one-by-one chapter queue with automatic skip & mid-stage resume."""
    goal = target_stage(prefs, yt_connected=yt_connected)
    statuses = scan_chapter_status(root, book)
    chapters = book.get("chapters") or ()

    if chapter_indices is None:
        candidates = list(range(len(chapters)))
    else:
        candidates = sorted({int(i) for i in chapter_indices if 0 <= int(i) < len(chapters)})

    items = []
    skipped = []
    for idx in candidates:
        st = statuses.get(idx)
        if not st:
            continue
        title = st["title"]
        # Skip front/back matter unless explicitly chosen and containing active Drive passages
        if not include_matter and chapter_indices is None and title.casefold() in {"front matter", "back matter"}:
            continue
        if not _chapter_has_content(book, idx, prefs):
            continue

        if skip_completed and is_stage_complete(st["stage"], goal):
            reason = {
                "youtube": "Already published on YouTube",
                "video": "1080p video already rendered",
                "audio": "Audiobook already rendered",
            }.get(st["stage"], "Already rendered")
            skipped.append(dict(chapter_index=idx, title=title, stage=st["stage"], reason=reason))
            continue

        # Determine the smartest start stage so completed audio or video is never re-rendered needlessly
        start_action = "render"
        resume_edition = ""
        if skip_completed:
            if goal == "youtube" and st["stage"] == "video" and st["video_edition"]:
                start_action = "youtube_publish"
                resume_edition = st["video_edition"]
            elif goal in ("video", "youtube") and st["stage"] == "audio" and st["audio_edition"]:
                start_action = "youtube_video"
                resume_edition = st["audio_edition"]

        items.append(dict(
            chapter_index=idx,
            title=title,
            start_action=start_action,
            resume_edition=resume_edition,
            prior_stage=st["stage"],
        ))

    return dict(
        goal=goal,
        items=items,
        skipped=skipped,
        statuses=statuses,
        to_run_count=len(items),
        skipped_count=len(skipped),
        total_candidates=len(items) + len(skipped),
    )

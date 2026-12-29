"""Secure native Desktop OAuth 2.0 (RFC 8252 loopback + PKCE) and Windows DPAPI vault for YouTube.

Zero third-party OAuth libraries required: uses Python stdlib + Windows CryptProtectData
so refresh tokens stay encrypted per-Windows-user on disk and never leak into logs.
"""
import base64
import ctypes
from ctypes import wintypes
import hashlib
import html
import http.server
import json
import os
from pathlib import Path
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import storage
from storage import StudioError, directory, read, safe, write

SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube",
    "https://www.googleapis.com/auth/youtube.force-ssl",
)

AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
REVOKE_URI = "https://oauth2.googleapis.com/revoke"
YT_API_BASE = "https://www.googleapis.com/youtube/v3"

# Optional official Desktop App OAuth client (populated once Google OAuth + YouTube Audit completes).
BUILTIN_OAUTH_CLIENT = None

_DPAPI_ENTROPY = b"AudiobookFromPDF-YouTube-OAuth-v1"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def dpapi_encrypt(plaintext_bytes):
    """Encrypt bytes for the current Windows user via CryptProtectData."""
    raw = bytes(plaintext_bytes)
    if os.name != "nt":
        return base64.b64encode(raw)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), in_buf)
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    ent_blob = _DATA_BLOB(len(_DPAPI_ENTROPY), ent_buf)
    out_blob = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x01
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), "AudiobookFromPDF YouTube Token",
        ctypes.byref(ent_blob), None, None, 0x01, ctypes.byref(out_blob),
    )
    if not ok:
        raise StudioError("Windows credential encryption failed.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def dpapi_decrypt(cipher_bytes):
    """Decrypt bytes previously encrypted by dpapi_encrypt for the current Windows user."""
    raw = bytes(cipher_bytes)
    if os.name != "nt":
        return base64.b64decode(raw)
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DATA_BLOB(len(raw), in_buf)
    ent_buf = ctypes.create_string_buffer(_DPAPI_ENTROPY, len(_DPAPI_ENTROPY))
    ent_blob = _DATA_BLOB(len(_DPAPI_ENTROPY), ent_buf)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, ctypes.byref(ent_blob),
        None, None, 0x01, ctypes.byref(out_blob),
    )
    if not ok:
        raise StudioError("Saved YouTube sign-in could not be unlocked. Please sign in again.")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _cred_dir():
    return directory(storage.DATA / "credentials")


def client_config_path():
    return safe(_cred_dir() / "youtube_oauth_client.json")


def token_vault_path():
    return safe(_cred_dir() / "youtube_token.dpapi")


def avatar_path():
    return safe(_cred_dir() / "youtube_channel_avatar.jpg")


def import_client_secret(source):
    """Validate and save a Google Cloud 'Desktop app' OAuth client JSON into private credentials/."""
    if isinstance(source, (str, Path)):
        p = Path(source)
        if not p.is_file():
            raise StudioError("Selected Google OAuth JSON file does not exist.")
        try:
            raw = json.loads(p.read_text("utf8"))
        except Exception as exc:
            raise StudioError("Selected file is not valid JSON.") from exc
    elif isinstance(source, dict):
        raw = source
    else:
        raise StudioError("Invalid OAuth client configuration.")

    if "web" in raw and "installed" not in raw:
        raise StudioError(
            "This JSON is a 'Web application' OAuth client. In Google Cloud Console → Credentials, "
            "create an OAuth Client ID of type 'Desktop app' instead."
        )
    section = raw.get("installed") or raw
    client_id = str(section.get("client_id", "")).strip()
    client_secret = str(section.get("client_secret", "")).strip()
    if not client_id or ".apps.googleusercontent.com" not in client_id:
        raise StudioError("JSON does not contain a valid Google OAuth Desktop client_id.")

    clean = {
        "client_id": client_id,
        "client_secret": client_secret,
        "auth_uri": str(section.get("auth_uri") or AUTH_URI),
        "token_uri": str(section.get("token_uri") or TOKEN_URI),
    }
    encrypted = dpapi_encrypt(json.dumps(clean).encode("utf8"))
    write(client_config_path(), {
        "client_id_hint": client_id[:16] + "…" + client_id[-24:],
        "dpapi_b64": base64.b64encode(encrypted).decode("ascii"),
        "source": "custom",
    })
    return clean


def import_client_id_and_secret(client_id, client_secret):
    """Validate and DPAPI-encrypt a Desktop OAuth Client ID + Secret pasted manually."""
    cid = str(client_id or "").strip()
    sec = str(client_secret or "").strip()
    if not cid or ".apps.googleusercontent.com" not in cid:
        raise StudioError("Please paste a valid Google OAuth Client ID ending in .apps.googleusercontent.com.")
    if len(sec) < 8:
        raise StudioError("Please paste the matching Client Secret from Google Cloud Console.")
    return import_client_secret({
        "installed": {
            "client_id": cid,
            "client_secret": sec,
            "auth_uri": AUTH_URI,
            "token_uri": TOKEN_URI,
        }
    })


def find_latest_downloaded_client_json(search_dirs=None, max_age_seconds=3600):
    """Auto-detect a freshly downloaded Google Desktop OAuth JSON in the user's Downloads folder."""
    dirs = list(search_dirs) if search_dirs is not None else [
        Path.home() / "Downloads",
        Path.home() / "Desktop",
    ]
    now = time.time()
    best = None
    best_mtime = 0.0
    for d in dirs:
        p = Path(d)
        if not p.is_dir():
            continue
        for cand in p.glob("client_secret*.json"):
            try:
                st = cand.stat()
                if st.st_size < 40 or st.st_size > 16384:
                    continue
                if max_age_seconds and (now - st.st_mtime) > max_age_seconds:
                    continue
                raw = json.loads(cand.read_text("utf8"))
                if "installed" in raw and ".apps.googleusercontent.com" in str(raw["installed"].get("client_id", "")):
                    if st.st_mtime > best_mtime:
                        best = cand
                        best_mtime = st.st_mtime
            except Exception:
                continue
    return best


def load_oauth_client():
    """Return active Desktop OAuth client dict (custom imported JSON, env override, or built-in)."""
    env_file = os.environ.get("AUDIOBOOK_YOUTUBE_CLIENT", "").strip()
    if env_file and Path(env_file).is_file():
        data = json.loads(Path(env_file).read_text("utf8"))
        sec = data.get("installed") or data
        if sec.get("client_id"):
            return {
                "client_id": sec["client_id"],
                "client_secret": sec.get("client_secret", ""),
                "auth_uri": sec.get("auth_uri") or AUTH_URI,
                "token_uri": sec.get("token_uri") or TOKEN_URI,
                "source": "env",
            }
    cfg = read(client_config_path(), {})
    if cfg.get("dpapi_b64"):
        try:
            raw = dpapi_decrypt(base64.b64decode(cfg["dpapi_b64"]))
            parsed = json.loads(raw.decode("utf8"))
            parsed["source"] = "custom"
            return parsed
        except Exception:
            pass
    if BUILTIN_OAUTH_CLIENT and BUILTIN_OAUTH_CLIENT.get("client_id"):
        return dict(BUILTIN_OAUTH_CLIENT, source="builtin")
    return None


def clear_custom_client():
    client_config_path().unlink(missing_ok=True)


def save_token_vault(payload):
    """Encrypt and atomically persist the OAuth token + channel metadata."""
    blob = dpapi_encrypt(json.dumps(payload, ensure_ascii=False).encode("utf8"))
    target = token_vault_path()
    tmp = target.with_suffix(".dpapi.tmp")
    tmp.write_bytes(blob)
    os.replace(tmp, target)


def load_token_vault():
    """Decrypt and return the saved YouTube token payload, or None if not signed in."""
    target = token_vault_path()
    if not target.is_file():
        return None
    try:
        raw = dpapi_decrypt(target.read_bytes())
        return json.loads(raw.decode("utf8"))
    except Exception:
        return None


def connected_channel():
    """Return cached connected YouTube channel metadata without hitting the network."""
    vault = load_token_vault()
    if not vault or not vault.get("refresh_token"):
        return None
    ch = dict(vault.get("channel") or {})
    if not ch.get("channel_id"):
        return None
    av = avatar_path()
    ch["avatar_path"] = str(av) if av.is_file() else ""
    return ch


def _post_form(url, params, timeout=30):
    body = urllib.parse.urlencode(params).encode("utf8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "AudiobookFromPDF/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf8", errors="replace")
        try:
            err_json = json.loads(detail)
            msg = err_json.get("error_description") or err_json.get("error") or detail
        except Exception:
            msg = detail
        raise StudioError(f"Google sign-in error (HTTP {exc.code}): {msg[:240]}") from exc
    except Exception as exc:
        raise StudioError(f"Could not reach Google sign-in server: {exc}") from exc


def api_json(method, endpoint, access_token, params=None, body=None, timeout=45):
    """Execute an authenticated JSON call against the YouTube Data API v3."""
    url = endpoint if endpoint.startswith("http") else f"{YT_API_BASE}/{endpoint.lstrip('/')}"
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    headers = {
        "Authorization": f"Bearer {access_token}",
        "User-Agent": "AudiobookFromPDF/1.0",
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return json.loads(raw.decode("utf8")) if raw else {}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf8", errors="replace")
        reason = ""
        msg = detail
        try:
            ej = json.loads(detail).get("error", {})
            msg = ej.get("message") or detail
            errs = ej.get("errors") or []
            if errs:
                reason = errs[0].get("reason", "")
        except Exception:
            pass
        err = StudioError(f"YouTube API error (HTTP {exc.code}{f' · {reason}' if reason else ''}): {msg[:280]}")
        err.http_status = exc.code
        err.yt_reason = reason
        raise err from exc
    except Exception as exc:
        raise StudioError(f"Could not connect to YouTube API: {exc}") from exc


def fetch_channel_profile(access_token):
    """Fetch the authenticated user's YouTube channel metadata and cache its avatar locally."""
    data = api_json(
        "GET", "channels", access_token,
        params={"part": "snippet,statistics,status", "mine": "true"},
    )
    items = data.get("items") or []
    if not items:
        raise StudioError(
            "This Google account does not have a YouTube channel yet. "
            "Visit youtube.com once to create your channel, then sign in again."
        )
    item = items[0]
    snip = item.get("snippet", {})
    stats = item.get("statistics", {})
    status = item.get("status", {})
    thumbs = snip.get("thumbnails", {})
    thumb_url = (thumbs.get("medium") or thumbs.get("default") or thumbs.get("high") or {}).get("url", "")
    av = avatar_path()
    if thumb_url:
        try:
            with urllib.request.urlopen(urllib.request.Request(thumb_url, headers={"User-Agent": "AudiobookFromPDF/1.0"}), timeout=15) as r:
                av.write_bytes(r.read())
        except Exception:
            pass
    return {
        "channel_id": item.get("id", ""),
        "title": snip.get("title", "YouTube Channel"),
        "custom_url": snip.get("customUrl", ""),
        "thumbnail_url": thumb_url,
        "avatar_path": str(av) if av.is_file() else "",
        "subscriber_count": int(stats.get("subscriberCount") or 0),
        "video_count": int(stats.get("videoCount") or 0),
        "long_uploads_status": status.get("longUploadsStatus", ""),
    }


def get_valid_access_token():
    """Return a valid OAuth access token, refreshing automatically when near expiry."""
    vault = load_token_vault()
    if not vault or not vault.get("refresh_token"):
        raise StudioError("Not signed in to YouTube. Click 'Sign in with YouTube' first.")
    if vault.get("access_token") and float(vault.get("expires_at", 0)) > time.time() + 120:
        return vault["access_token"]

    client = load_oauth_client()
    if not client:
        raise StudioError("YouTube OAuth client configuration is missing. Re-import client_secret.json.")

    params = {
        "client_id": client["client_id"],
        "refresh_token": vault["refresh_token"],
        "grant_type": "refresh_token",
    }
    if client.get("client_secret"):
        params["client_secret"] = client["client_secret"]
    refreshed = _post_form(client.get("token_uri") or TOKEN_URI, params)
    vault["access_token"] = refreshed["access_token"]
    vault["expires_at"] = time.time() + int(refreshed.get("expires_in", 3500))
    if refreshed.get("refresh_token"):
        vault["refresh_token"] = refreshed["refresh_token"]
    save_token_vault(vault)
    return vault["access_token"]


def list_playlists(access_token=None):
    """Return all user-owned playlists on the connected YouTube channel."""
    token = access_token or get_valid_access_token()
    playlists = []
    page_token = ""
    for _ in range(5):
        params = {"part": "snippet,status,contentDetails", "mine": "true", "maxResults": 50}
        if page_token:
            params["pageToken"] = page_token
        data = api_json("GET", "playlists", token, params=params)
        for item in data.get("items") or []:
            snip = item.get("snippet", {})
            playlists.append({
                "id": item.get("id", ""),
                "title": snip.get("title", "Untitled Playlist"),
                "privacy": item.get("status", {}).get("privacyStatus", "public"),
                "item_count": int(item.get("contentDetails", {}).get("itemCount") or 0),
            })
        page_token = data.get("nextPageToken", "")
        if not page_token:
            break
    return playlists


def _pkce_pair():
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _callback_html(ok, message):
    color = "#10B981" if ok else "#EF4444"
    title = "Connected to YouTube" if ok else "YouTube Sign-In Cancelled"
    return (
        "<!doctype html><html><head><meta charset='utf-8'><title>AudiobookFromPDF</title>"
        "<style>body{font-family:'Segoe UI',system-ui,sans-serif;background:#F4F6FB;color:#111827;"
        "display:flex;align-items:center;justify-content:center;height:100vh;margin:0;}"
        ".card{background:#fff;border-radius:16px;padding:34px 40px;max-width:460px;text-align:center;"
        "box-shadow:0 12px 32px rgba(15,23,42,.08);border:1px solid #E5E7EB;}"
        f".badge{{display:inline-block;padding:6px 14px;border-radius:999px;background:{color};"
        "color:#fff;font-weight:700;font-size:13px;margin-bottom:14px;}}"
        "h1{margin:0 0 10px;font-size:22px;}p{color:#4B5563;line-height:1.5;margin:0;}</style></head>"
        f"<body><div class='card'><div class='badge'>AudiobookFromPDF</div><h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(message)}</p></div></body></html>"
    ).encode("utf8")


def sign_in(progress=lambda msg: None, cancelled=lambda: False, timeout=180, open_browser=webbrowser.open):
    """Run RFC 8252 loopback OAuth 2.0 + PKCE sign-in in the user's browser and return channel profile."""
    client = load_oauth_client()
    if not client:
        raise StudioError(
            "No Google OAuth Desktop client configured yet. Click 'Import client_secret.json…' "
            "to link your free Google Cloud Desktop OAuth client."
        )

    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(24)
    result = {}

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path not in ("/", "/callback"):
                self.send_response(404)
                self.end_headers()
                return
            qs = urllib.parse.parse_qs(parsed.query)
            err = (qs.get("error") or [""])[0]
            got_state = (qs.get("state") or [""])[0]
            code = (qs.get("code") or [""])[0]
            if err:
                result["error"] = f"Google sign-in was declined ({err})."
                body = _callback_html(False, "Sign-in was cancelled. You can close this tab.")
            elif got_state != state or not code:
                result["error"] = "Invalid OAuth state received from callback."
                body = _callback_html(False, "Security verification failed. Please retry from the app.")
            else:
                result["code"] = code
                body = _callback_html(True, "Your YouTube channel is connected! You can close this tab and return to AudiobookFromPDF.")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.HTTPServer(("127.0.0.1", 0), CallbackHandler)
    server.timeout = 0.4
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}/callback"

    auth_params = {
        "client_id": client["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "consent select_account",
    }
    auth_url = f"{client.get('auth_uri') or AUTH_URI}?{urllib.parse.urlencode(auth_params)}"

    progress("Opening Google sign-in in your browser… Choose your YouTube channel and click Allow.")
    open_browser(auth_url)

    deadline = time.monotonic() + timeout
    try:
        while not result and time.monotonic() < deadline:
            if cancelled():
                raise StudioError("YouTube sign-in cancelled.")
            server.handle_request()
    finally:
        server.server_close()

    if not result:
        raise StudioError("YouTube sign-in timed out waiting for browser authorization.")
    if "error" in result:
        raise StudioError(result["error"])

    progress("Exchanging authorization code for encrypted tokens…")
    token_params = {
        "code": result["code"],
        "client_id": client["client_id"],
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": verifier,
    }
    if client.get("client_secret"):
        token_params["client_secret"] = client["client_secret"]
    tok = _post_form(client.get("token_uri") or TOKEN_URI, token_params)
    access_token = tok.get("access_token", "")
    refresh_token = tok.get("refresh_token", "")
    if not access_token:
        raise StudioError("Google did not return an access token.")
    if not refresh_token:
        # Preserve an existing refresh token if Google omitted it on re-consent
        old = load_token_vault() or {}
        refresh_token = old.get("refresh_token", "")
    if not refresh_token:
        raise StudioError("Google did not return a refresh token. Try removing app access in your Google Account and signing in again.")

    progress("Loading your YouTube channel profile…")
    channel = fetch_channel_profile(access_token)
    vault = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_at": time.time() + int(tok.get("expires_in", 3500)),
        "scope": tok.get("scope", " ".join(SCOPES)),
        "channel": channel,
        "signed_in_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    save_token_vault(vault)
    return channel


def sign_out():
    """Revoke saved OAuth token with Google (best-effort) and wipe local DPAPI credentials."""
    vault = load_token_vault()
    if vault:
        tok = vault.get("refresh_token") or vault.get("access_token")
        if tok:
            try:
                body = urllib.parse.urlencode({"token": tok}).encode("utf8")
                req = urllib.request.Request(
                    REVOKE_URI, data=body,
                    headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST",
                )
                with urllib.request.urlopen(req, timeout=10):
                    pass
            except Exception:
                pass
    token_vault_path().unlink(missing_ok=True)
    avatar_path().unlink(missing_ok=True)

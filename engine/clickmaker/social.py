"""Connecting accounts and publishing clips through each platform's official API.

You register your own developer app on each platform (see README). Tokens live in the
Windows Credential Manager, never in the database."""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import socketserver
import threading
import time
import urllib.parse
from pathlib import Path

import httpx

from . import config, db, jobs, pipeline

PLATFORMS = ("youtube", "tiktok", "instagram", "facebook")
_pending: dict[str, dict] = {}   # state -> {status, platform, error}


class SocialError(RuntimeError):
    pass


# ---------------------------------------------------------- token store
def _tok_key(acct_id: str) -> str:
    return f"acct_{acct_id}"


def save_tokens(acct_id: str, tok: dict) -> None:
    config.set_secret(_tok_key(acct_id), json.dumps(tok))


def load_tokens(acct_id: str) -> dict:
    raw = config.get_secret(_tok_key(acct_id))
    if not raw:
        raise SocialError("This account is disconnected. Reconnect it in Accounts.")
    return json.loads(raw)


def _upsert_account(platform: str, ext_id: str, name: str, avatar: str, meta: dict, tok: dict) -> str:
    row = db.one("SELECT id FROM social_accounts WHERE platform=? AND ext_id=?", [platform, ext_id])
    acct_id = row["id"] if row else db.new_id("acc_")
    if row:
        db.update("social_accounts", acct_id, {"name": name, "avatar": avatar, "meta_json": db.jdump(meta),
                                               "status": "connected"})
    else:
        db.insert("social_accounts", {"id": acct_id, "platform": platform, "ext_id": ext_id, "name": name,
                                      "avatar": avatar, "meta_json": db.jdump(meta), "status": "connected",
                                      "created_at": db.now()})
    save_tokens(acct_id, tok)
    return acct_id


def disconnect(acct_id: str) -> None:
    config.delete_secret(_tok_key(acct_id))
    db.x("DELETE FROM social_accounts WHERE id=?", [acct_id])


# ------------------------------------------------------ loopback OAuth
class _OneShot(http.server.BaseHTTPRequestHandler):
    result: dict = {}

    def do_GET(self):  # noqa
        q = urllib.parse.urlparse(self.path)
        params = dict(urllib.parse.parse_qsl(q.query))
        if "code" in params or "error" in params:
            type(self).result.update(params)
            body = ("<html><body style='font-family:sans-serif;background:#0b0b10;color:#eee;padding:40px'>"
                    "<h2>ClickMaker</h2><p>You can close this tab and go back to ClickMaker.</p></body></html>")
        else:
            body = "waiting"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):  # silence
        pass


def _loopback(path: str) -> tuple[socketserver.TCPServer, str, type]:
    handler = type("H", (_OneShot,), {"result": {}})
    srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    return srv, f"http://127.0.0.1:{port}{path}", handler


def _wait_code(srv, handler, timeout=300) -> dict:
    srv.timeout = 1
    end = time.time() + timeout
    try:
        while time.time() < end and not handler.result:
            srv.handle_request()
    finally:
        srv.server_close()
    if not handler.result:
        raise SocialError("Sign-in timed out.")
    if "error" in handler.result:
        raise SocialError(handler.result.get("error_description") or handler.result["error"])
    return handler.result


def connect_status(state: str) -> dict:
    return _pending.get(state, {"status": "unknown"})


def start_connect(platform: str) -> dict:
    s = config.load_settings()
    state = secrets.token_urlsafe(16)
    if platform == "youtube":
        cid, csec = s.get("google_client_id"), config.get_secret("google_client_secret")
        if not cid or not csec:
            raise SocialError("Add your Google OAuth client ID and secret in Settings > Posting apps first.")
        srv, redirect, h = _loopback("/")
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
            "client_id": cid, "redirect_uri": redirect, "response_type": "code", "state": state,
            "scope": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly",
            "access_type": "offline", "prompt": "consent", "code_challenge": challenge,
            "code_challenge_method": "S256"})
        finish = lambda code: _yt_finish(cid, csec, code, redirect, verifier)  # noqa
    elif platform == "tiktok":
        ck, cs = s.get("tiktok_client_key"), config.get_secret("tiktok_client_secret")
        if not ck or not cs:
            raise SocialError("Add your TikTok client key and secret in Settings > Posting apps first.")
        srv, redirect, h = _loopback("/callback/")
        verifier = secrets.token_urlsafe(48)[:64]
        challenge = hashlib.sha256(verifier.encode()).hexdigest()  # TikTok desktop wants hex SHA256
        url = "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode({
            "client_key": ck, "scope": "user.info.basic,video.publish", "response_type": "code",
            "redirect_uri": redirect, "state": state, "code_challenge": challenge,
            "code_challenge_method": "S256"})
        finish = lambda code: _tt_finish(ck, cs, code, redirect, verifier)  # noqa
    else:
        raise SocialError("Instagram and Facebook connect through the Meta sign-in window.")
    _pending[state] = {"status": "waiting", "platform": platform}

    def run():
        try:
            res = _wait_code(srv, h)
            if res.get("state") != state:
                raise SocialError("Sign-in state mismatch, try again.")
            acct = finish(res["code"])
            _pending[state] = {"status": "done", "platform": platform, "account_id": acct}
        except Exception as e:  # noqa
            _pending[state] = {"status": "error", "platform": platform, "error": str(e)}

    threading.Thread(target=run, daemon=True).start()
    return {"state": state, "auth_url": url}


# --------------------------------------------------------------- YouTube
def _yt_finish(cid, csec, code, redirect, verifier) -> str:
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "client_id": cid, "client_secret": csec, "code": code, "code_verifier": verifier,
        "grant_type": "authorization_code", "redirect_uri": redirect}, timeout=30)
    if r.status_code != 200:
        raise SocialError(f"Google token exchange failed: {r.text[:300]}")
    t = r.json()
    tok = {"access_token": t["access_token"], "refresh_token": t.get("refresh_token"),
           "expires_at": time.time() + t.get("expires_in", 3600) - 60}
    ch = httpx.get("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                   headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30).json()
    items = ch.get("items") or []
    if not items:
        raise SocialError("This Google account has no YouTube channel.")
    it = items[0]
    sn = it["snippet"]
    return _upsert_account("youtube", it["id"], sn.get("title", "YouTube"),
                           sn.get("thumbnails", {}).get("default", {}).get("url", ""), {}, tok)


def _yt_token(acct_id: str) -> str:
    tok = load_tokens(acct_id)
    if time.time() < tok.get("expires_at", 0):
        return tok["access_token"]
    s = config.load_settings()
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "client_id": s["google_client_id"], "client_secret": config.get_secret("google_client_secret"),
        "refresh_token": tok.get("refresh_token"), "grant_type": "refresh_token"}, timeout=30)
    if r.status_code != 200:
        db.update("social_accounts", acct_id, {"status": "expired"})
        raise SocialError("YouTube sign-in expired. Reconnect the account.")
    t = r.json()
    tok.update(access_token=t["access_token"], expires_at=time.time() + t.get("expires_in", 3600) - 60)
    save_tokens(acct_id, tok)
    return tok["access_token"]


def _yt_upload(acct, post, path: Path, progress) -> str:
    token = _yt_token(acct["id"])
    desc = (post["description"] or "").strip()
    if "#shorts" not in desc.lower():
        desc = (desc + "\n\n#Shorts").strip()
    privacy = post["privacy"] if post["privacy"] in ("public", "private", "unlisted") else "public"
    meta = {"snippet": {"title": (post["title"] or "New short")[:100], "description": desc[:4900],
                        "categoryId": "22"},
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    size = path.stat().st_size
    r = httpx.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                   headers={"Authorization": f"Bearer {token}", "X-Upload-Content-Length": str(size),
                            "X-Upload-Content-Type": "video/mp4", "Content-Type": "application/json"},
                   json=meta, timeout=60)
    if r.status_code != 200:
        raise SocialError(f"YouTube refused the upload: {r.text[:400]}")
    loc = r.headers["Location"]
    chunk = 16 * 256 * 1024 * 4  # 16 MiB, a multiple of 256 KiB
    sent = 0
    with open(path, "rb") as fh, httpx.Client(timeout=300) as cli:
        while sent < size:
            data = fh.read(chunk)
            end = sent + len(data) - 1
            for attempt in range(5):
                try:
                    rr = cli.put(loc, content=data, headers={"Authorization": f"Bearer {token}",
                                                             "Content-Range": f"bytes {sent}-{end}/{size}"})
                    break
                except httpx.TransportError:
                    time.sleep(3 * (attempt + 1))
            else:
                raise SocialError("Network kept dropping during YouTube upload.")
            if rr.status_code in (200, 201):
                vid = rr.json()["id"]
                return f"https://youtube.com/shorts/{vid}"
            if rr.status_code != 308:
                raise SocialError(f"YouTube upload failed: {rr.status_code} {rr.text[:300]}")
            rng = rr.headers.get("Range")
            sent = int(rng.split("-")[1]) + 1 if rng else sent + len(data)
            fh.seek(sent)
            progress(sent / size)
    raise SocialError("YouTube upload ended without a video id.")


# ---------------------------------------------------------------- TikTok
TT = "https://open.tiktokapis.com"


def _tt_finish(ck, cs, code, redirect, verifier) -> str:
    r = httpx.post(f"{TT}/v2/oauth/token/", data={
        "client_key": ck, "client_secret": cs, "code": code, "grant_type": "authorization_code",
        "redirect_uri": redirect, "code_verifier": verifier}, timeout=30)
    t = r.json()
    if "access_token" not in t:
        raise SocialError(f"TikTok token exchange failed: {r.text[:300]}")
    tok = {"access_token": t["access_token"], "refresh_token": t.get("refresh_token"),
           "expires_at": time.time() + t.get("expires_in", 86400) - 120, "open_id": t.get("open_id")}
    u = httpx.get(f"{TT}/v2/user/info/?fields=open_id,display_name,avatar_url",
                  headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30).json()
    user = (u.get("data") or {}).get("user") or {}
    return _upsert_account("tiktok", user.get("open_id") or tok.get("open_id") or "tiktok",
                           user.get("display_name", "TikTok"), user.get("avatar_url", ""), {}, tok)


def _tt_token(acct_id: str) -> str:
    tok = load_tokens(acct_id)
    if time.time() < tok.get("expires_at", 0):
        return tok["access_token"]
    s = config.load_settings()
    r = httpx.post(f"{TT}/v2/oauth/token/", data={
        "client_key": s["tiktok_client_key"], "client_secret": config.get_secret("tiktok_client_secret"),
        "grant_type": "refresh_token", "refresh_token": tok.get("refresh_token")}, timeout=30)
    t = r.json()
    if "access_token" not in t:
        db.update("social_accounts", acct_id, {"status": "expired"})
        raise SocialError("TikTok sign-in expired. Reconnect the account.")
    tok.update(access_token=t["access_token"], refresh_token=t.get("refresh_token", tok.get("refresh_token")),
               expires_at=time.time() + t.get("expires_in", 86400) - 120)
    save_tokens(acct_id, tok)
    return tok["access_token"]


def _tt_upload(acct, post, path: Path, progress) -> str:
    token = _tt_token(acct["id"])
    h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    ci = httpx.post(f"{TT}/v2/post/publish/creator_info/query/", headers=h, timeout=30).json()
    opts = ((ci.get("data") or {}).get("privacy_level_options")) or ["SELF_ONLY"]
    want = {"public": "PUBLIC_TO_EVERYONE", "private": "SELF_ONLY", "unlisted": "FOLLOWER_OF_CREATOR"}.get(
        post["privacy"], "PUBLIC_TO_EVERYONE")
    privacy = want if want in opts else ("SELF_ONLY" if "SELF_ONLY" in opts else opts[0])
    size = path.stat().st_size
    if size <= 64 * 1024 * 1024:
        chunk, count = size, 1
    else:
        chunk = 10 * 1024 * 1024
        count = size // chunk  # last chunk absorbs the remainder (allowed up to 128 MB)
    caption = ((post["title"] or "") + "\n" + (post["description"] or "")).strip()[:2200]
    r = httpx.post(f"{TT}/v2/post/publish/video/init/", headers=h, timeout=60, json={
        "post_info": {"title": caption, "privacy_level": privacy, "disable_duet": False,
                      "disable_comment": False, "disable_stitch": False, "video_cover_timestamp_ms": 1000},
        "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk,
                        "total_chunk_count": count}})
    js = r.json()
    if (js.get("error") or {}).get("code", "ok") != "ok":
        raise SocialError(f"TikTok refused the post: {js['error'].get('code')} {js['error'].get('message', '')}")
    upload_url, publish_id = js["data"]["upload_url"], js["data"]["publish_id"]
    with open(path, "rb") as fh, httpx.Client(timeout=600) as cli:
        for i in range(count):
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1
            fh.seek(start)
            data = fh.read(end - start + 1)
            rr = cli.put(upload_url, content=data, headers={
                "Content-Type": "video/mp4", "Content-Length": str(len(data)),
                "Content-Range": f"bytes {start}-{end}/{size}"})
            if rr.status_code not in (200, 201, 206):
                raise SocialError(f"TikTok chunk upload failed: {rr.status_code} {rr.text[:200]}")
            progress((i + 1) / count)
    for _ in range(60):  # wait for TikTok to process
        st = httpx.post(f"{TT}/v2/post/publish/status/fetch/", headers=h, json={"publish_id": publish_id},
                        timeout=30).json()
        s = (st.get("data") or {}).get("status")
        if s == "PUBLISH_COMPLETE":
            return "https://www.tiktok.com/@me" + (" (private)" if privacy == "SELF_ONLY" else "")
        if s == "FAILED":
            raise SocialError(f"TikTok processing failed: {(st.get('data') or {}).get('fail_reason')}")
        time.sleep(5)
    return "https://www.tiktok.com/ (still processing on TikTok)"


# ------------------------------------------------------------------ Meta
def _graph(ver: str) -> str:
    return f"https://graph.facebook.com/{ver}"


def connect_meta(user_token: str) -> list[str]:
    """Called by the Electron Meta sign-in window with the short-lived user token."""
    s = config.load_settings()
    ver = s.get("meta_graph_version", "v23.0")
    app_id, app_secret = s.get("meta_app_id"), config.get_secret("meta_app_secret")
    if app_id and app_secret:  # swap for a long-lived token so page tokens never expire
        r = httpx.get(f"{_graph(ver)}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": app_secret,
            "fb_exchange_token": user_token}, timeout=30)
        if r.status_code == 200:
            user_token = r.json().get("access_token", user_token)
    r = httpx.get(f"{_graph(ver)}/me/accounts", params={
        "access_token": user_token, "limit": 100,
        "fields": "id,name,access_token,picture{url},instagram_business_account{id,username,profile_picture_url}"},
        timeout=30)
    if r.status_code != 200:
        raise SocialError(f"Couldn't list your Facebook Pages: {r.text[:300]}")
    created = []
    for pg in r.json().get("data", []):
        ptok = {"access_token": pg["access_token"]}
        created.append(_upsert_account("facebook", pg["id"], pg["name"],
                                       ((pg.get("picture") or {}).get("data") or {}).get("url", ""), {}, ptok))
        ig = pg.get("instagram_business_account")
        if ig:
            created.append(_upsert_account("instagram", ig["id"], "@" + ig.get("username", "instagram"),
                                           ig.get("profile_picture_url", ""), {"page_id": pg["id"]}, ptok))
    if not created:
        raise SocialError("No Facebook Pages found. Instagram posting needs a Professional IG account linked to a Page.")
    return created


def _rupload(url: str, token: str, path: Path, progress) -> httpx.Response:
    size = path.stat().st_size

    def gen():
        sent = 0
        with open(path, "rb") as fh:
            while True:
                b = fh.read(4 * 1024 * 1024)
                if not b:
                    break
                sent += len(b)
                progress(sent / size)
                yield b

    return httpx.post(url, content=gen(), timeout=httpx.Timeout(60, read=900, write=900), headers={
        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size),
        "Content-Type": "application/octet-stream"})


def _ig_upload(acct, post, path: Path, progress) -> str:
    ver = config.load_settings().get("meta_graph_version", "v23.0")
    token = load_tokens(acct["id"])["access_token"]
    caption = ((post["title"] or "") + "\n\n" + (post["description"] or "")).strip()[:2200]
    r = httpx.post(f"{_graph(ver)}/{acct['ext_id']}/media", timeout=60, data={
        "media_type": "REELS", "upload_type": "resumable", "caption": caption, "share_to_feed": "true",
        "access_token": token})
    if r.status_code != 200:
        raise SocialError(f"Instagram refused the reel: {r.text[:400]}")
    cont = r.json()
    up = _rupload(cont.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{ver}/{cont['id']}",
                  token, path, progress)
    if up.status_code != 200:
        raise SocialError(f"Instagram upload failed: {up.text[:300]}")
    for _ in range(90):
        st = httpx.get(f"{_graph(ver)}/{cont['id']}", params={"fields": "status_code,status",
                                                               "access_token": token}, timeout=30).json()
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise SocialError(f"Instagram couldn't process the video: {st.get('status')}")
        time.sleep(5)
    pub = httpx.post(f"{_graph(ver)}/{acct['ext_id']}/media_publish", timeout=60,
                     data={"creation_id": cont["id"], "access_token": token})
    if pub.status_code != 200:
        raise SocialError(f"Instagram publish failed: {pub.text[:300]}")
    mid = pub.json().get("id")
    link = httpx.get(f"{_graph(ver)}/{mid}", params={"fields": "permalink", "access_token": token}, timeout=30)
    return link.json().get("permalink", "https://instagram.com") if link.status_code == 200 else "https://instagram.com"


def _fb_upload(acct, post, path: Path, progress) -> str:
    ver = config.load_settings().get("meta_graph_version", "v23.0")
    token = load_tokens(acct["id"])["access_token"]
    r = httpx.post(f"{_graph(ver)}/{acct['ext_id']}/video_reels", timeout=60,
                   data={"upload_phase": "start", "access_token": token})
    if r.status_code != 200:
        raise SocialError(f"Facebook refused the reel: {r.text[:400]}")
    js = r.json()
    vid = js["video_id"]
    up = _rupload(js.get("upload_url") or f"https://rupload.facebook.com/video-upload/{ver}/{vid}", token, path, progress)
    if up.status_code != 200:
        raise SocialError(f"Facebook upload failed: {up.text[:300]}")
    desc = ((post["title"] or "") + "\n\n" + (post["description"] or "")).strip()
    fin = httpx.post(f"{_graph(ver)}/{acct['ext_id']}/video_reels", timeout=60, data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": desc,
        "access_token": token})
    if fin.status_code != 200 or not fin.json().get("success", True):
        raise SocialError(f"Facebook publish failed: {fin.text[:300]}")
    return f"https://www.facebook.com/reel/{vid}"


UPLOADERS = {"youtube": _yt_upload, "tiktok": _tt_upload, "instagram": _ig_upload, "facebook": _fb_upload}
DEFAULT_QUALITY = {"youtube": "uhd", "tiktok": "uhd", "instagram": "1080", "facebook": "1080"}


# --------------------------------------------------------------- posting
def run_post(post_id: str, job_id: str, cancel) -> dict:
    post = db.one("SELECT * FROM posts WHERE id=?", [post_id])
    acct = db.one("SELECT * FROM social_accounts WHERE id=?", [post["account_id"]])
    if not acct:
        db.update("posts", post_id, {"status": "failed", "error": "Account was removed"})
        raise SocialError("Account was removed")
    db.update("posts", post_id, {"status": "publishing", "attempts": (post["attempts"] or 0) + 1,
                                 "updated_at": db.now()})
    try:
        quality = post.get("quality") or DEFAULT_QUALITY[acct["platform"]]
        jobs.progress(job_id, 0.02, "Rendering full-quality video")
        path = pipeline.render_for_post(post["clip_id"], quality, cancel)
        jobs.progress(job_id, 0.4, f"Uploading to {acct['platform']}")
        url = UPLOADERS[acct["platform"]](acct, post, path,
                                          lambda f: jobs.progress(job_id, 0.4 + 0.55 * f))
        db.update("posts", post_id, {"status": "published", "ext_url": url, "error": None, "updated_at": db.now()})
        return {"url": url}
    except Exception as e:
        db.update("posts", post_id, {"status": "failed", "error": str(e)[:1000], "updated_at": db.now()})
        raise


class Scheduler:
    """Publishes due posts while the app (or its tray icon) is running."""

    def __init__(self):
        self.t = threading.Thread(target=self._loop, name="scheduler", daemon=True)

    def start(self):
        self.t.start()

    def _loop(self):
        while True:
            try:
                due = db.q("SELECT id FROM posts WHERE status='scheduled' AND publish_at<=? ORDER BY publish_at",
                           [db.now()])
                for d in due:
                    db.update("posts", d["id"], {"status": "queued"})
                    pid = d["id"]
                    jobs.submit("post", pid, lambda jid, ev, pid=pid: run_post(pid, jid, ev), "post")
            except Exception as e:  # noqa
                print("scheduler error", e, flush=True)
            time.sleep(15)

"""HTTP API the Electron UI talks to. Bound to 127.0.0.1 and protected by a per-launch token."""
from __future__ import annotations

import mimetypes
import os
import shutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel

from . import config, db, ffmpeg, jobs, llm, obs, pipeline, seeds, social

TOKEN = os.environ.get("CLICKMAKER_TOKEN", "")
app = FastAPI(title="ClickMaker engine")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def auth(request: Request, call_next):
    if request.method == "OPTIONS" or request.url.path == "/health":
        return await call_next(request)
    tok = request.headers.get("x-cm-token") or request.query_params.get("t")
    if TOKEN and tok != TOKEN:
        return JSONResponse({"detail": "bad token"}, status_code=401)
    return await call_next(request)


@app.exception_handler(Exception)
async def errors(_req, exc):
    if isinstance(exc, HTTPException):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    return JSONResponse({"detail": str(exc)}, status_code=400)


def _404(v, what="Not found"):
    if not v:
        raise HTTPException(404, what)
    return v


# ---------------------------------------------------------------- system
@app.get("/health")
def health():
    return {"ok": True}


@app.get("/system")
def system():
    try:
        enc = ffmpeg.available_encoders()
        ver = ffmpeg.version()
    except Exception as e:  # noqa
        enc, ver = {}, f"missing: {e}"
    fam, encoder = ("cpu", "libx264")
    try:
        s = config.load_settings()
        fam, encoder = ffmpeg.pick_encoder(s.get("encoder", "auto"), s.get("codec", "h264"), 2160, 3840)
    except Exception:
        pass
    return {"ffmpeg": ver, "encoders": enc, "uhd_encoder": encoder, "data_dir": str(config.DATA_DIR),
            "cpu_count": os.cpu_count()}


@app.get("/settings")
def get_settings():
    return config.public_settings()


@app.put("/settings")
def put_settings(body: dict[str, Any]):
    ffmpeg.pick_encoder.cache_clear() if hasattr(ffmpeg.pick_encoder, "cache_clear") else None
    before = {k: v for k, v in config.load_settings().items() if k.startswith("obs_")}
    out = config.save_settings(body)
    after = {k: v for k, v in config.load_settings().items() if k.startswith("obs_")}
    if before != after or "obs_password" in body:
        obs.start().reconnect()  # new address, password or on/off: reconnect now
    return out


@app.post("/settings/test-ai")
def test_ai():
    try:
        return {"result": llm.test(config.load_settings())}
    except Exception as e:  # noqa
        return {"result": f"Failed: {e}"}


# --------------------------------------------------------------- projects
class ProbeIn(BaseModel):
    path: str


@app.post("/probe")
def probe(b: ProbeIn):
    m = ffmpeg.probe(b.path)
    warn = []
    if m["duration_ms"] > 10 * 3600 * 1000:
        warn.append("Longer than 10 hours: processing will take a long time.")
    if m["vfr"]:
        warn.append("Variable frame rate detected: ClickMaker normalises it during render.")
    if not m["has_audio"]:
        warn.append("No audio track: clips will be picked from visuals and timing only.")
    m["warnings"] = warn
    return m


class ProjectIn(BaseModel):
    path: str
    title: str | None = None
    language: str = "auto"
    recipe_id: str | None = None
    brand_kit_id: str | None = None
    curation: dict = {}
    render: dict = {}
    srt_path: str | None = None


def _project_out(p: dict) -> dict:
    p = dict(p)
    p["curation"] = db.jload(p.pop("curation_json", None), {})
    p["render"] = db.jload(p.pop("render_json", None), {})
    c = db.one("SELECT COUNT(*) n FROM clips WHERE project_id=?", [p["id"]])
    p["clip_count"] = c["n"] if c else 0
    p["source_exists"] = Path(p["source_path"] or "").exists()
    return p


def _start_process(pid: str, reprompt=False) -> str:
    return pipeline.start_process(pid, reprompt)


@app.post("/projects")
def create_project(b: ProjectIn):
    pid = pipeline.create_project(b.path, b.title, b.language, b.recipe_id, b.brand_kit_id, b.curation, b.render,
                                  b.srt_path)
    return _project_out(db.one("SELECT * FROM projects WHERE id=?", [pid]))


@app.get("/projects")
def list_projects():
    return [_project_out(p) for p in db.q("SELECT * FROM projects ORDER BY created_at DESC")]


@app.get("/projects/{pid}")
def get_project(pid: str):
    p = _project_out(_404(db.one("SELECT * FROM projects WHERE id=?", [pid])))
    j = db.one("SELECT * FROM jobs WHERE ref_id=? ORDER BY created_at DESC LIMIT 1", [pid])
    if j and j["status"] == "failed" and p["stage"] not in ("complete",):
        p["stage"], p["error"] = "failed", j["error"]
    if j and j["status"] == "cancelled" and p["stage"] not in ("complete",):
        p["stage"], p["error"] = "cancelled", "Cancelled"
    return p


@app.delete("/projects/{pid}")
def delete_project(pid: str):
    jobs.cancel_ref(pid)
    for c in db.q("SELECT id FROM clips WHERE project_id=?", [pid]):
        db.x("DELETE FROM reframe WHERE clip_id=?", [c["id"]])
        db.x("DELETE FROM collection_items WHERE clip_id=?", [c["id"]])
        db.x("DELETE FROM posts WHERE clip_id=? AND status IN ('scheduled','failed')", [c["id"]])
    db.x("DELETE FROM clips WHERE project_id=?", [pid])
    db.x("DELETE FROM words WHERE project_id=?", [pid])
    db.x("DELETE FROM projects WHERE id=?", [pid])
    shutil.rmtree(config.DATA_DIR / "projects" / pid, ignore_errors=True)
    return {"ok": True}


@app.post("/projects/{pid}/cancel")
def cancel_project(pid: str):
    n = jobs.cancel_ref(pid)
    db.update("projects", pid, {"stage": "cancelled", "error": "Cancelled", "updated_at": db.now()})
    return {"cancelled": n}


@app.post("/projects/{pid}/retry")
def retry_project(pid: str):
    _404(db.one("SELECT id FROM projects WHERE id=?", [pid]))
    db.update("projects", pid, {"stage": "queued", "error": None, "stage_detail": "Waiting in queue"})
    return {"job_id": _start_process(pid)}


class RepromptIn(BaseModel):
    prompt: str = ""
    clip_length: str | None = None
    genre: str | None = None
    range: list[float] | None = None
    topic_keywords: list[str] | None = None


@app.post("/projects/{pid}/reprompt")
def reprompt(pid: str, b: RepromptIn):
    p = _404(db.one("SELECT * FROM projects WHERE id=?", [pid]))
    cur = db.jload(p["curation_json"], {})
    cur["prompt"] = b.prompt
    for k in ("clip_length", "genre", "range", "topic_keywords"):
        v = getattr(b, k)
        if v is not None:
            cur[k] = v
    db.update("projects", pid, {"prompt": b.prompt, "curation_json": db.jdump(cur), "stage": "queued",
                                "error": None})
    return {"job_id": _start_process(pid, reprompt=True)}


@app.get("/projects/{pid}/transcript")
def transcript(pid: str):
    return {"words": pipeline.load_words(pid)}


def _clip_out(c: dict) -> dict:
    c = dict(c)
    c["hashtags"] = db.jload(c.pop("hashtags_json", None), [])
    c["ranges"] = db.jload(c.pop("ranges_json", None), [])
    c["edit"] = db.jload(c.pop("edit_json", None), {}) or {}
    r = db.one("SELECT layout FROM reframe WHERE clip_id=?", [c["id"]])
    c["layout"] = c["edit"].get("layout") or (r["layout"] if r else "auto")
    return c


@app.get("/projects/{pid}/clips")
def list_clips(pid: str, sort: str = "score"):
    order = "score DESC" if sort == "score" else "json_extract(ranges_json,'$[0][0]') ASC"
    return [_clip_out(c) for c in db.q(f"SELECT * FROM clips WHERE project_id=? ORDER BY {order}", [pid])]


@app.get("/clips/{cid}")
def get_clip(cid: str):
    return _clip_out(_404(db.one("SELECT * FROM clips WHERE id=?", [cid])))


class ClipPatch(BaseModel):
    title: str | None = None
    description: str | None = None
    hashtags: list[str] | None = None
    hook_text: str | None = None
    reaction: str | None = None
    ranges: list[list[int]] | None = None
    edit: dict | None = None


@app.patch("/clips/{cid}")
def patch_clip(cid: str, b: ClipPatch):
    c = _404(db.one("SELECT * FROM clips WHERE id=?", [cid]))
    p = pipeline.project(c["project_id"])
    patch: dict[str, Any] = {}
    if b.title is not None:
        patch["title"] = b.title[:200]
    if b.description is not None:
        patch["description"] = b.description[:5000]
    if b.hashtags is not None:
        patch["hashtags_json"] = db.jdump(b.hashtags)
    if b.hook_text is not None:
        patch["hook_text"] = b.hook_text[:120]
    if b.reaction in ("none", "liked", "disliked"):
        patch["reaction"] = b.reaction
    visual = False
    if b.ranges is not None:
        rngs = sorted([[max(0, int(s)), min(p["duration_ms"], int(e))] for s, e in b.ranges if int(e) - int(s) > 100])
        if not rngs:
            raise HTTPException(400, "Clip needs at least one range")
        patch["ranges_json"] = db.jdump(rngs)
        patch["duration_ms"] = sum(e - s for s, e in rngs)
        visual = True
    if b.edit is not None:
        ed = db.jload(c["edit_json"], {}) or {}
        ed.update(b.edit)
        patch["edit_json"] = db.jdump(ed)
        visual = True
    if b.hook_text is not None:
        visual = True
    if visual:
        patch["preview_status"] = "stale"
    patch["updated_at"] = db.now()
    db.update("clips", cid, patch)
    return _clip_out(db.one("SELECT * FROM clips WHERE id=?", [cid]))


@app.post("/clips/{cid}/preview")
def preview_clip(cid: str):
    _404(db.one("SELECT id FROM clips WHERE id=?", [cid]))
    db.update("clips", cid, {"preview_status": "queued"})
    return {"job_id": jobs.submit("preview", cid, lambda jid, ev: pipeline.render_preview(
        cid, ev, lambda f: jobs.progress(jid, f)), "render")}


@app.post("/clips/{cid}/duplicate")
def duplicate_clip(cid: str):
    c = dict(_404(db.one("SELECT * FROM clips WHERE id=?", [cid])))
    new = db.new_id("clp_")
    c.update(id=new, title=(c["title"] or "") + " (copy)", preview_status="stale", preview_path=None,
             created_at=db.now(), updated_at=db.now())
    db.insert("clips", c)
    return _clip_out(c)


class ExportIn(BaseModel):
    clip_ids: list[str]
    quality: str = "1080"
    out_dir: str | None = None
    srt: bool = False
    xml: bool = False


@app.post("/exports")
def export(b: ExportIn):
    if not b.clip_ids:
        raise HTTPException(400, "No clips selected")
    q = b.quality if b.quality in ("1080", "uhd", "native") else "1080"
    # Own lane: saving a clip never waits behind editor re-renders or an OBS service saving all its clips
    jid = jobs.submit("export", ",".join(b.clip_ids)[:200], lambda jid, ev: pipeline.export_clips(
        jid, ev, b.clip_ids, q, b.out_dir or "", b.srt, b.xml), "export")
    if jobs.ahead("export", jid):
        jobs.progress(jid, 0.0, "Waiting for the clips you saved before to finish")
    return {"job_id": jid}


@app.get("/jobs/{jid}")
def get_job(jid: str):
    j = dict(_404(db.one("SELECT * FROM jobs WHERE id=?", [jid])))
    j["result"] = db.jload(j.pop("result_json", None), None)
    return j


@app.get("/jobs")
def list_jobs(active: int = 1):
    sql = "SELECT * FROM jobs " + ("WHERE status IN ('queued','running') " if active else "") + \
          "ORDER BY created_at DESC LIMIT 50"
    out = []
    for j in db.q(sql):
        j["result"] = db.jload(j.pop("result_json", None), None)
        out.append(j)
    return out


@app.post("/jobs/{jid}/cancel")
def cancel_job(jid: str):
    return {"ok": jobs.cancel(jid)}


# ------------------------------------------------------------------ media
def _allowed(p: Path) -> bool:
    rp = p.resolve()
    if str(rp).startswith(str(config.DATA_DIR.resolve())):
        return True
    srcs = {str(Path(r["source_path"]).resolve()) for r in db.q("SELECT source_path FROM projects")}
    s = config.load_settings()
    if str(rp) in srcs:
        return True
    return str(rp).startswith(str(Path(s.get("export_dir", "")).resolve()))


@app.get("/media")
def media(path: str, request: Request):
    p = Path(path)
    if not p.exists() or not _allowed(p):
        raise HTTPException(404, "Not found")
    size = p.stat().st_size
    ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
    rng = request.headers.get("range")
    start, end = 0, size - 1
    status = 200
    if rng and rng.startswith("bytes="):
        a, _, bpart = rng[6:].partition("-")
        start = int(a) if a else max(0, size - int(bpart))
        end = int(bpart) if (a and bpart) else size - 1
        end = min(end, size - 1)
        status = 206

    def it():
        with open(p, "rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                b = fh.read(min(1024 * 1024, left))
                if not b:
                    break
                left -= len(b)
                yield b

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start + 1), "Cache-Control": "no-cache"}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(it(), status_code=status, media_type=ctype, headers=headers)


# ------------------------------------------------------- brand kits / recipes
@app.get("/brand-kits")
def brand_kits():
    return [{**b, "json": None, "kit": seeds.merged_brand(db.jload(b["json"], {}))}
            for b in db.q("SELECT * FROM brand_kits ORDER BY is_default DESC, created_at")]


class KitIn(BaseModel):
    name: str
    kit: dict
    is_default: bool = False


@app.post("/brand-kits")
def create_kit(b: KitIn):
    kid = db.new_id("bk_")
    if b.is_default:
        db.x("UPDATE brand_kits SET is_default=0")
    db.insert("brand_kits", {"id": kid, "name": b.name, "is_default": int(b.is_default),
                             "json": db.jdump(seeds.merged_brand(b.kit)), "created_at": db.now()})
    return {"id": kid}


@app.put("/brand-kits/{kid}")
def update_kit(kid: str, b: KitIn):
    _404(db.one("SELECT id FROM brand_kits WHERE id=?", [kid]))
    if b.is_default:
        db.x("UPDATE brand_kits SET is_default=0")
    db.update("brand_kits", kid, {"name": b.name, "is_default": int(b.is_default),
                                  "json": db.jdump(seeds.merged_brand(b.kit))})
    return {"ok": True}


@app.delete("/brand-kits/{kid}")
def delete_kit(kid: str):
    if db.one("SELECT COUNT(*) n FROM brand_kits")["n"] <= 1:
        raise HTTPException(400, "Keep at least one brand kit")
    was_default = db.one("SELECT is_default FROM brand_kits WHERE id=?", [kid])
    db.x("DELETE FROM brand_kits WHERE id=?", [kid])
    if was_default and was_default["is_default"]:
        db.x("UPDATE brand_kits SET is_default=1 WHERE id=(SELECT id FROM brand_kits ORDER BY created_at LIMIT 1)")
    return {"ok": True}


class AssetIn(BaseModel):
    path: str
    kind: str  # logo | font | music


@app.post("/assets")
def import_asset(b: AssetIn):
    """Copy a user-picked logo/font/music file into the data folder so projects stay portable."""
    src = Path(b.path)
    if not src.exists():
        raise HTTPException(404, "File not found")
    sub = {"font": "fonts", "logo": "brand", "music": "brand"}.get(b.kind, "brand")
    dst = config.DATA_DIR / sub / src.name
    shutil.copy2(src, dst)
    return {"path": str(dst)}


@app.get("/fonts")
def fonts():
    return [f.name for f in (config.DATA_DIR / "fonts").glob("*") if f.suffix.lower() in (".ttf", ".otf")]


@app.get("/recipes")
def recipes():
    return [{**r, "json": None, "recipe": db.jload(r["json"], {})}
            for r in db.q("SELECT * FROM recipes ORDER BY is_default DESC, is_builtin DESC, created_at")]


class RecipeIn(BaseModel):
    name: str
    recipe: dict
    is_default: bool = False


@app.post("/recipes")
def create_recipe(b: RecipeIn):
    rid = db.new_id("rcp_")
    if b.is_default:
        db.x("UPDATE recipes SET is_default=0")
    db.insert("recipes", {"id": rid, "name": b.name, "is_builtin": 0, "is_default": int(b.is_default),
                          "json": db.jdump(b.recipe), "created_at": db.now()})
    return {"id": rid}


@app.put("/recipes/{rid}")
def update_recipe(rid: str, b: RecipeIn):
    r = _404(db.one("SELECT * FROM recipes WHERE id=?", [rid]))
    if b.is_default:
        db.x("UPDATE recipes SET is_default=0")
    patch = {"is_default": int(b.is_default)}
    if not r["is_builtin"]:
        patch.update(name=b.name, json=db.jdump(b.recipe))
    db.update("recipes", rid, patch)
    return {"ok": True}


@app.delete("/recipes/{rid}")
def delete_recipe(rid: str):
    r = _404(db.one("SELECT * FROM recipes WHERE id=?", [rid]))
    if r["is_builtin"]:
        raise HTTPException(400, "Built-in recipes can't be deleted")
    db.x("DELETE FROM recipes WHERE id=?", [rid])
    return {"ok": True}


# ------------------------------------------------------------ collections
@app.get("/collections")
def collections():
    return db.q("SELECT c.*, (SELECT COUNT(*) FROM collection_items i WHERE i.collection_id=c.id) n "
                "FROM collections c ORDER BY created_at DESC")


class NameIn(BaseModel):
    name: str


@app.post("/collections")
def create_collection(b: NameIn):
    cid = db.new_id("col_")
    db.insert("collections", {"id": cid, "name": b.name, "created_at": db.now()})
    return {"id": cid}


@app.delete("/collections/{cid}")
def delete_collection(cid: str):
    db.x("DELETE FROM collection_items WHERE collection_id=?", [cid])
    db.x("DELETE FROM collections WHERE id=?", [cid])
    return {"ok": True}


@app.get("/collections/{cid}/items")
def collection_items(cid: str):
    return [_clip_out(c) for c in db.q("SELECT c.* FROM clips c JOIN collection_items i ON i.clip_id=c.id "
                                        "WHERE i.collection_id=? ORDER BY c.score DESC", [cid])]


class ItemIn(BaseModel):
    clip_id: str


@app.post("/collections/{cid}/items")
def add_item(cid: str, b: ItemIn):
    db.x("INSERT OR IGNORE INTO collection_items(collection_id, clip_id) VALUES(?,?)", [cid, b.clip_id])
    return {"ok": True}


@app.delete("/collections/{cid}/items/{clip_id}")
def remove_item(cid: str, clip_id: str):
    db.x("DELETE FROM collection_items WHERE collection_id=? AND clip_id=?", [cid, clip_id])
    return {"ok": True}


# ----------------------------------------------------------------- social
@app.get("/social/accounts")
def accounts():
    out = []
    for a in db.q("SELECT * FROM social_accounts ORDER BY platform, name"):
        a["meta"] = db.jload(a.pop("meta_json", None), {})
        out.append(a)
    return out


@app.post("/social/connect/{platform}")
def connect(platform: str):
    return social.start_connect(platform)


@app.get("/social/connect-status/{state}")
def connect_status(state: str):
    return social.connect_status(state)


class MetaIn(BaseModel):
    user_token: str


@app.post("/social/meta")
def connect_meta(b: MetaIn):
    return {"accounts": social.connect_meta(b.user_token)}


@app.delete("/social/accounts/{aid}")
def disconnect(aid: str):
    social.disconnect(aid)
    return {"ok": True}


class PostIn(BaseModel):
    clip_id: str
    account_ids: list[str]
    title: str = ""
    description: str = ""
    privacy: str = "public"
    publish_at: float | None = None  # unix seconds; None = now
    quality: str | None = None


@app.post("/posts")
def create_posts(b: PostIn):
    _404(db.one("SELECT id FROM clips WHERE id=?", [b.clip_id]), "Clip not found")
    if not b.account_ids:
        raise HTTPException(400, "Pick at least one account")
    when = b.publish_at or db.now()
    ids = []
    for aid in b.account_ids:
        _404(db.one("SELECT id FROM social_accounts WHERE id=?", [aid]), "Account not found")
        pid = db.new_id("pst_")
        db.insert("posts", {"id": pid, "clip_id": b.clip_id, "account_id": aid, "title": b.title,
                            "description": b.description, "privacy": b.privacy, "publish_at": when,
                            "status": "scheduled", "ext_url": None, "error": None, "attempts": 0,
                            "quality": b.quality, "created_at": db.now(), "updated_at": db.now()})
        ids.append(pid)
        if when <= db.now() + 5:
            db.update("posts", pid, {"status": "queued"})
            jobs.submit("post", pid, lambda jid, ev, pid=pid: social.run_post(pid, jid, ev), "post")
    return {"post_ids": ids}


@app.get("/posts")
def list_posts(frm: float = 0, to: float = 4102444800, clip_id: str | None = None):
    sql = ("SELECT p.*, a.platform, a.name account_name, c.title clip_title, c.thumb_path FROM posts p "
           "LEFT JOIN social_accounts a ON a.id=p.account_id LEFT JOIN clips c ON c.id=p.clip_id "
           "WHERE p.publish_at BETWEEN ? AND ?")
    args: list[Any] = [frm, to]
    if clip_id:
        sql += " AND p.clip_id=?"
        args.append(clip_id)
    return db.q(sql + " ORDER BY p.publish_at", args)


class PostPatch(BaseModel):
    publish_at: float | None = None
    title: str | None = None
    description: str | None = None


@app.patch("/posts/{pid}")
def patch_post(pid: str, b: PostPatch):
    p = _404(db.one("SELECT * FROM posts WHERE id=?", [pid]))
    if p["status"] not in ("scheduled", "failed"):
        raise HTTPException(400, "Only scheduled or failed posts can be edited")
    db.update("posts", pid, {k: v for k, v in b.model_dump().items() if v is not None} | {"updated_at": db.now()})
    return {"ok": True}


@app.delete("/posts/{pid}")
def delete_post(pid: str):
    p = _404(db.one("SELECT * FROM posts WHERE id=?", [pid]))
    if p["status"] in ("publishing", "queued"):
        jobs.cancel_ref(pid)
    db.x("DELETE FROM posts WHERE id=?", [pid])
    return {"ok": True}


@app.post("/posts/{pid}/retry")
def retry_post(pid: str):
    _404(db.one("SELECT id FROM posts WHERE id=?", [pid]))
    db.update("posts", pid, {"status": "queued", "error": None})
    return {"job_id": jobs.submit("post", pid, lambda jid, ev: social.run_post(pid, jid, ev), "post")}


# -------------------------------------------------------------------- OBS
@app.get("/obs/status")
def obs_status():
    return obs.start().status()


@app.post("/obs/reconnect")
def obs_reconnect():
    obs.start().reconnect()
    return {"ok": True}


class MarkIn(BaseModel):
    kind: str  # start | end


@app.post("/obs/mark")
def obs_mark(b: MarkIn):
    if b.kind not in ("start", "end"):
        raise HTTPException(400, "kind must be start or end")
    try:
        return obs.start().mark(b.kind)
    except ValueError as e:
        raise HTTPException(409, str(e))

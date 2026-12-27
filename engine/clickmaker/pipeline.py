"""Project processing (import -> transcribe -> curate -> refine -> previews) and clip render/export."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from . import captions, config, curate, db, exporters, ffmpeg, jobs, llm, reframe, render, seeds, transcribe

STAGES = ["queued", "import", "transcribe", "curate", "refine", "render", "complete"]
STAGE_WEIGHT = {"import": 0.08, "transcribe": 0.42, "curate": 0.15, "refine": 0.1, "render": 0.25}


# ------------------------------------------------------------- helpers
class _Throttle:
    def __init__(self, fn, every=0.5):
        self.fn, self.every, self.last = fn, every, 0.0

    def __call__(self, *a, force=False):
        t = time.monotonic()
        if force or t - self.last >= self.every:
            self.last = t
            self.fn(*a)


def _set_stage(pid: str, stage: str, frac: float = 0.0, detail: str = ""):
    done = sum(STAGE_WEIGHT[s] for s in STAGE_WEIGHT if STAGES.index(s) < STAGES.index(stage)) if stage in STAGES else 0
    overall = 1.0 if stage == "complete" else done + STAGE_WEIGHT.get(stage, 0) * max(0.0, min(1.0, frac))
    db.update("projects", pid, {"stage": stage, "progress": round(overall, 4), "stage_detail": detail,
                                "updated_at": db.now(), "error": None})


def subtitles_for(p: dict, settings: dict) -> str:
    """'en' = English subtitles (Whisper translates other languages), 'spoken' = same as the speech."""
    cur = db.jload(p.get("curation_json"), {}) or {}
    v = cur.get("subtitles") or settings.get("subtitle_language") or "spoken"
    return "en" if v == "en" else "spoken"


def project(pid: str) -> dict:
    p = db.one("SELECT * FROM projects WHERE id=?", [pid])
    if not p:
        raise KeyError("Project not found")
    return p


def load_words(pid: str) -> list[tuple[int, int, str]]:
    return [(r["start_ms"], r["end_ms"], r["text"]) for r in
            db.q("SELECT start_ms,end_ms,text FROM words WHERE project_id=? ORDER BY idx", [pid])]


def brand_for(p: dict, clip: dict | None = None) -> dict:
    kit = db.one("SELECT json FROM brand_kits WHERE id=?", [p.get("brand_kit_id") or ""]) \
        or db.one("SELECT json FROM brand_kits WHERE is_default=1") or {"json": "{}"}
    b = seeds.merged_brand(db.jload(kit["json"], {}))
    if clip:
        ed = db.jload(clip.get("edit_json"), {}) or {}
        if ed.get("caption"):
            b["caption"] = {**b["caption"], **ed["caption"]}
        if ed.get("hook"):
            b["hook"] = {**b["hook"], **ed["hook"]}
    return b


def render_opts(p: dict, clip: dict | None = None) -> dict:
    r = db.jload(p.get("render_json"), {}) or {}
    toggles = {**seeds.DEFAULT_TOGGLES, **(r.get("toggles") or {})}
    out = {"aspect": r.get("aspect", "9:16"), "layout": r.get("layout", "auto"), "toggles": toggles}
    if clip:
        ed = db.jload(clip.get("edit_json"), {}) or {}
        if ed.get("layout"):
            out["layout"] = ed["layout"]
        if ed.get("aspect"):
            out["aspect"] = ed["aspect"]
        out["toggles"] = {**toggles, **(ed.get("toggles") or {})}
        out["crop"] = ed.get("crop")
    return out


def create_project(path: str, title: str | None, language: str, recipe_id: str | None, brand_kit_id: str | None,
                   curation_in: dict, render_in: dict, srt_path: str | None, meta: dict | None = None,
                   start: bool = True) -> str:
    """Insert a project (recipe settings under the given ones) and, unless start=False, queue processing."""
    m = meta or ffmpeg.probe(path)
    pid = db.new_id("prj_")
    rec = db.one("SELECT json FROM recipes WHERE id=?", [recipe_id or ""])
    rj = db.jload(rec["json"], {}) if rec else {}
    curation = {**(rj.get("clipping") or {}), **curation_in}
    rnd = {"aspect": rj.get("aspect", "9:16"), "toggles": {**seeds.DEFAULT_TOGGLES, **(rj.get("toggles") or {})}}
    rnd.update({k: v for k, v in render_in.items() if k != "toggles"})
    rnd["toggles"].update(render_in.get("toggles") or {})
    db.insert("projects", {
        "id": pid, "title": title or Path(path).stem, "source_path": str(Path(path)),
        "duration_ms": m["duration_ms"], "width": m["width"], "height": m["height"], "fps": m["fps"],
        "has_audio": int(m["has_audio"]), "language": language, "stage": "queued", "progress": 0,
        "stage_detail": "Waiting in queue", "error": None, "model": curation.get("model", "smart"),
        "prompt": curation.get("prompt", ""), "recipe_id": recipe_id, "brand_kit_id": brand_kit_id,
        "curation_json": db.jdump(curation), "render_json": db.jdump(rnd), "srt_path": srt_path,
        "thumb_path": None, "created_at": db.now(), "updated_at": db.now()})
    if start:
        start_process(pid)
    return pid


def start_process(pid: str, reprompt: bool = False, lane: str = "process") -> str:
    """Queue processing. Videos you add run in the "process" lane; OBS service recordings run in their own
    "obs" lane, so a long service being clipped never holds up a video you upload (and the other way round)."""
    jid = jobs.submit("process", pid, lambda jid, ev: process(pid, jid, ev, reprompt), lane)
    ahead = [j for j in jobs.ahead(lane, jid) if j.get("ref_id") != pid]
    if ahead:
        names = []
        for j in ahead:
            other = db.one("SELECT title FROM projects WHERE id=?", [j.get("ref_id") or ""])
            names.append(f"“{other['title']}”" if other and other.get("title") else "another video")
        more = f" and {len(names) - 1} more" if len(names) > 1 else ""
        db.update("projects", pid, {"stage_detail": f"Waiting for {names[0]}{more} to finish first",
                                    "updated_at": db.now()})
    return jid


# ------------------------------------------------------------- process
def process(pid: str, job_id: str, cancel, reprompt: bool = False) -> dict:
    settings = config.load_settings()
    p = project(pid)
    pdir = config.project_dir(pid)
    cur = db.jload(p["curation_json"], {}) or {}

    # 1. import ------------------------------------------------------
    start_stage = "curate" if reprompt else "import"
    if start_stage == "import":
        _set_stage(pid, "import", 0, "Reading video")
        meta = ffmpeg.probe(p["source_path"])
        db.update("projects", pid, {"duration_ms": meta["duration_ms"], "width": meta["width"],
                                    "height": meta["height"], "fps": meta["fps"], "has_audio": int(meta["has_audio"])})
        p = project(pid)
        thumb = pdir / "thumb.jpg"
        if not thumb.exists():
            ffmpeg.thumbnail(p["source_path"], min(5.0, p["duration_ms"] / 2000), thumb)
            db.update("projects", pid, {"thumb_path": str(thumb)})
        audio = pdir / "audio.flac"
        if p["has_audio"] and not audio.exists():
            tick = _Throttle(lambda f: _set_stage(pid, "import", f, "Extracting audio"))
            tmp = pdir / "audio.part.flac"
            ffmpeg.extract_audio(p["source_path"], tmp, p["duration_ms"], tick, cancel)
            tmp.replace(audio)
        energy_f = pdir / "energy.json"
        if p["has_audio"] and not energy_f.exists():
            _set_stage(pid, "import", 0.9, "Measuring loudness")
            energy_f.write_text(json.dumps(ffmpeg.audio_energy(audio, p["duration_ms"])))

        # 2. transcribe ---------------------------------------------
        have_words = db.one("SELECT COUNT(*) n FROM words WHERE project_id=?", [pid])["n"] > 0
        if not have_words:
            words: list = []
            lang = p["language"] or "auto"
            spoken = lang
            subs = subtitles_for(p, settings)
            if p.get("srt_path"):
                _set_stage(pid, "transcribe", 0.5, "Reading your SRT")
                words = transcribe.parse_srt(p["srt_path"])
            elif p["has_audio"]:
                tick = _Throttle(lambda f, d: _set_stage(pid, "transcribe", f, d))
                words, lang, spoken = transcribe.transcribe(audio, p["duration_ms"], settings, lang,
                                                            lambda f, d: tick(f, d), cancel, subs)
            db.x("DELETE FROM words WHERE project_id=?", [pid])
            db.many("INSERT INTO words(project_id,idx,start_ms,end_ms,text) VALUES(?,?,?,?,?)",
                    [(pid, i, s, e, t) for i, (s, e, t) in enumerate(words)])
            cur = {**cur, "spoken_language": spoken, "translated": bool(words) and lang != spoken}
            db.update("projects", pid, {"language": lang, "curation_json": db.jdump(cur)})
            (pdir / "transcript.srt").write_text(captions.build_srt(words), "utf-8")

    p = project(pid)
    words = load_words(pid)
    energy_f = pdir / "energy.json"
    energy = json.loads(energy_f.read_text()) if energy_f.exists() else []

    # 3. curate ----------------------------------------------------------
    if cancel.is_set():
        raise ffmpeg.Cancelled()
    _set_stage(pid, "curate", 0, "Finding the best moments")
    prefs = {"genre": cur.get("genre", "Auto"), "clip_length": cur.get("clip_length", "auto"),
             "prompt": p.get("prompt") or cur.get("prompt", ""), "topic_keywords": cur.get("topic_keywords", []),
             "range": cur.get("range"), "max_clips": int(cur.get("max_clips") or settings.get("max_clips") or 0)}
    note = ""
    ready, why = llm.provider_ready(settings)
    use_ai = ready and (cur.get("model", "smart") == "smart")
    tick = _Throttle(lambda f, d: _set_stage(pid, "curate", f, d))
    if use_ai and words:
        try:
            found = curate.ai(words, p["duration_ms"], energy, prefs, settings, p["language"] or "en",
                              lambda f, d: tick(f, d), cancel)
        except llm.LLMError as e:
            note = f"AI unavailable ({str(e)[:140]}). Used offline picker."
            found = curate.heuristic(words, p["duration_ms"], energy, prefs)
    else:
        if not ready and why != "offline":
            note = why + ": used offline picker."
        found = curate.heuristic(words, p["duration_ms"], energy, prefs)

    ropts = render_opts(p)
    tg = ropts["toggles"]
    if cur.get("translated") and (tg.get("filler_removal") or tg.get("silence_removal")):
        # translated words don't line up with the speech word for word, so cutting on them would cut
        # the preacher mid-sentence
        tg = {**tg, "filler_removal": False, "silence_removal": False}
        note = (note + " " if note else "") + "Filler and pause removal skipped: subtitles are translated."
    run_id = db.new_id("run_")
    keep = db.q("SELECT id FROM clips WHERE project_id=? AND (reaction='liked' OR edit_json IS NOT NULL)", [pid])
    keep_ids = {k["id"] for k in keep}
    for old in db.q("SELECT id FROM clips WHERE project_id=?", [pid]):
        if old["id"] not in keep_ids:
            db.x("DELETE FROM clips WHERE id=?", [old["id"]])
            db.x("DELETE FROM reframe WHERE clip_id=?", [old["id"]])
            shutil.rmtree(pdir / "clips" / old["id"], ignore_errors=True)
    new_ids = []
    for rank, c in enumerate(found):
        rngs = curate.snap(c["ranges"], words, p["duration_ms"])
        rngs = curate.tighten(rngs, words, tg.get("filler_removal", False), tg.get("silence_removal", False))
        if not rngs:
            continue
        cid = db.new_id("clp_")
        new_ids.append(cid)
        sc = c["scores"]
        db.insert("clips", {
            "id": cid, "project_id": pid, "run_id": run_id, "rank": rank, "title": c["title"],
            "description": c.get("description", ""), "hashtags_json": db.jdump(c.get("hashtags", [])),
            "hook_text": c.get("hook_text", ""), "ranges_json": db.jdump(rngs),
            "duration_ms": sum(e - s for s, e in rngs), "score": c["score"], "score_hook": sc["hook"],
            "score_flow": sc["flow"], "score_value": sc["value"], "score_trend": sc["trend"],
            "score_relevance": sc.get("relevance", 0), "reason": c.get("reason", ""), "reaction": "none",
            "edit_json": None, "preview_path": None, "thumb_path": None, "preview_status": "pending",
            "created_at": db.now(), "updated_at": db.now()})

    # 4. refine: subject tracking per clip, then 5. previews. Each clip is its own FFmpeg/OpenCV job,
    # so a few run side by side: one job alone leaves most cores idle while it waits on decode or encode.
    workers = parallel_jobs(settings, len(new_ids))
    _set_stage(pid, "refine", 0, f"Tracking speakers in {len(new_ids)} clips")

    def track(cid):
        ensure_track(p, db.one("SELECT * FROM clips WHERE id=?", [cid]), cancel)

    _each(new_ids, workers, track, cancel,
          lambda k: _set_stage(pid, "refine", k / max(1, len(new_ids)), f"Tracked speakers in {k}/{len(new_ids)} clips"))

    _set_stage(pid, "render", 0, f"Rendering {len(new_ids)} previews")
    done = {"n": 0}

    def preview(cid):
        try:
            render_preview(cid, cancel)
        except ffmpeg.Cancelled:
            raise
        except Exception as e:  # one bad clip shouldn't sink the project
            db.update("clips", cid, {"preview_status": "failed", "reason": f"Preview failed: {str(e)[:300]}"})

    _each(new_ids, workers, preview, cancel,
          lambda k: _set_stage(pid, "render", k / max(1, len(new_ids)), f"Rendered {k}/{len(new_ids)} previews"))
    _set_stage(pid, "complete", 1.0, note or f"{len(new_ids)} clips ready")
    return {"clips": len(new_ids), "note": note}


def parallel_jobs(settings: dict, n: int) -> int:
    """How many clips to track/render at once: 2 on 4-7 threads, 3 on 8+, or the user's setting."""
    import os
    want = int(settings.get("parallel_clips", 0) or 0)
    if want <= 0:
        cpus = os.cpu_count() or 2
        want = 3 if cpus >= 8 else 2 if cpus >= 4 else 1
    return max(1, min(want, n or 1))


def _each(ids: list[str], workers: int, fn, cancel, on_done) -> None:
    """Run fn(id) for every id on `workers` threads; on_done(count) after each one. Re-raises the first
    error (Cancelled included) once running jobs stop, and doesn't start new ones after it."""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    if not ids:
        return
    if workers <= 1:
        for k, cid in enumerate(ids, 1):
            if cancel.is_set():
                raise ffmpeg.Cancelled()
            fn(cid)
            on_done(k)
        return
    with ThreadPoolExecutor(max_workers=workers) as ex:
        def guarded(cid):
            if cancel.is_set():
                raise ffmpeg.Cancelled()
            return fn(cid)
        futs = [ex.submit(guarded, cid) for cid in ids]
        k = 0
        try:
            for f in as_completed(futs):
                f.result()
                k += 1
                on_done(k)
        except BaseException:
            for f in futs:
                f.cancel()
            raise


def ensure_track(p: dict, clip: dict, cancel=None) -> dict:
    rngs = db.jload(clip["ranges_json"], [])
    key = json.dumps(rngs)
    row = db.one("SELECT * FROM reframe WHERE clip_id=?", [clip["id"]])
    if row:
        tj = db.jload(row["track_json"], {})
        if tj.get("key") == key:
            return tj
    samples = reframe.analyse(p["source_path"], rngs, p["width"], p["height"], cancel)
    tj = {"key": key, "samples": samples}
    db.x("INSERT OR REPLACE INTO reframe(clip_id,track_json,layout) VALUES(?,?,?)",
         [clip["id"], db.jdump(tj), reframe.choose_layout(samples, "auto", render_opts(p)["aspect"])])
    return tj


# The clip file made while processing is a full HD (1080x1920) render, not a small preview, so what you
# watch in the app is what you get. A 1080p export or post of an unchanged clip copies that file.
HD = "1080"


def render_key(cid: str, quality: str, settings: dict | None = None) -> str:
    """Everything a render depends on; two renders with the same key give the same file."""
    import hashlib
    clip = db.one("SELECT * FROM clips WHERE id=?", [cid])
    p = project(clip["project_id"])
    settings = settings or config.load_settings()
    track = db.one("SELECT track_json FROM reframe WHERE clip_id=?", [cid])
    src = Path(p["source_path"])
    st = src.stat() if src.exists() else None
    ed = db.jload(clip.get("edit_json"), {}) or {}
    blob = json.dumps({
        "v": 1, "q": quality, "src": str(src), "size": st.st_size if st else 0, "mtime": int(st.st_mtime) if st else 0,
        "ranges": db.jload(clip["ranges_json"], []), "edit": ed, "hook": ed.get("hook_text", clip.get("hook_text") or ""),
        "brand": brand_for(p, clip), "opts": render_opts(p, clip), "track": track["track_json"] if track else "",
        "enc": [settings.get("encoder"), settings.get("codec"), settings.get("loudnorm", True)],
    }, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()


def reuse_hd(cid: str, quality: str, out: Path, settings: dict | None = None) -> bool:
    """Copy the HD clip from processing to `out` when it matches what a fresh render would make."""
    if quality != HD:
        return False
    clip = db.one("SELECT * FROM clips WHERE id=?", [cid])
    pv = Path(clip.get("preview_path") or "") if clip else None
    if not clip or clip.get("preview_status") != "done" or not pv or not pv.is_file():
        return False
    keyf = pv.with_suffix(".key")
    try:
        if keyf.read_text("utf-8").strip() != render_key(cid, quality, settings):
            return False
    except OSError:
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + ".part" + out.suffix)
    shutil.copyfile(pv, tmp)
    tmp.replace(out)
    return True


def _render_clip(cid: str, quality: str, out_path: Path, cancel, on_progress, settings=None) -> dict:
    clip = db.one("SELECT * FROM clips WHERE id=?", [cid])
    if not clip:
        raise KeyError("Clip not found")
    p = project(clip["project_id"])
    settings = settings or config.load_settings()
    track = ensure_track(p, clip, cancel)
    opts = render_opts(p, clip)
    ed = db.jload(clip.get("edit_json"), {}) or {}
    hook_text = ed.get("hook_text", clip.get("hook_text") or "")
    return render.render(
        src=p["source_path"], src_w=p["width"], src_h=p["height"], src_fps=p["fps"] or 30,
        has_audio=bool(p["has_audio"]), ranges=db.jload(clip["ranges_json"], []), words=load_words(p["id"]),
        samples=track.get("samples", []), layout_req=opts["layout"], aspect=opts["aspect"],
        brand=brand_for(p, clip), toggles=opts["toggles"], hook_text=hook_text, quality=quality,
        out_path=out_path, work_dir=config.project_dir(p["id"]) / "clips" / cid, settings=settings,
        cancel=cancel, on_progress=on_progress, crop_override=opts.get("crop"))


def render_preview(cid: str, cancel, on_progress=None) -> dict:
    clip = db.one("SELECT * FROM clips WHERE id=?", [cid])
    d = config.project_dir(clip["project_id"]) / "clips" / cid
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"hd_{int(time.time() * 1000)}.mp4"
    db.update("clips", cid, {"preview_status": "rendering"})
    settings = config.load_settings()
    try:
        info = _render_clip(cid, HD, out, cancel, on_progress, settings)
        out.with_suffix(".key").write_text(render_key(cid, HD, settings), "utf-8")
    except Exception:
        db.update("clips", cid, {"preview_status": "failed"})
        raise
    thumb = d / "thumb.jpg"
    ffmpeg.thumbnail(str(out), min(1.0, info["duration_ms"] / 2000), thumb, width=360)
    old = clip.get("preview_path")
    db.update("clips", cid, {"preview_path": str(out), "thumb_path": str(thumb), "preview_status": "done"})
    if old and old != str(out):
        try:
            Path(old).unlink(missing_ok=True)
            Path(old).with_suffix(".key").unlink(missing_ok=True)
        except Exception:
            pass
    row = db.one("SELECT track_json FROM reframe WHERE clip_id=?", [cid])
    if row:
        db.x("UPDATE reframe SET layout=? WHERE clip_id=?", [info["layout"], cid])
    return info


def export_clips(job_id: str, cancel, clip_ids: list[str], quality: str, out_dir: str,
                 srt: bool, xml: bool) -> dict:
    settings = config.load_settings()
    od = Path(out_dir or settings["export_dir"])
    od.mkdir(parents=True, exist_ok=True)
    files = []
    for i, cid in enumerate(clip_ids):
        if cancel.is_set():
            raise ffmpeg.Cancelled()
        clip = db.one("SELECT * FROM clips WHERE id=?", [cid])
        if not clip:
            continue
        p = project(clip["project_id"])
        name = f"{exporters.safe_name(clip['title'] or 'clip')} {cid[-5:]}"
        out = od / f"{name}.mp4"
        tick = _Throttle(lambda f, i=i: jobs.progress(job_id, (i + f) / len(clip_ids),
                                                      f"Exporting {i + 1}/{len(clip_ids)}"))
        if reuse_hd(cid, quality, out, settings):
            info = {"width": 1080, "height": 1920, "encoder": "made while processing"}
            r = render_opts(p, clip)
            if r["aspect"] in render.ASPECTS:
                info["width"], info["height"] = render.ASPECTS[r["aspect"]]
        else:
            info = _render_clip(cid, quality, out, cancel, tick, settings)
        files.append(str(out))
        rngs = db.jload(clip["ranges_json"], [])
        if srt:
            (od / f"{name}.srt").write_text(captions.build_srt(captions.map_words(load_words(p["id"]), rngs)), "utf-8")
            files.append(str(od / f"{name}.srt"))
        if xml:
            (od / f"{name}.xml").write_text(exporters.fcp7_xml(name, p["source_path"], p["width"], p["height"],
                                                               p["fps"] or 30, rngs, p["duration_ms"]), "utf-8")
            files.append(str(od / f"{name}.xml"))
        jobs.progress(job_id, (i + 1) / len(clip_ids), f"Exported {i + 1}/{len(clip_ids)} ({info['width']}x{info['height']}, {info['encoder']})")
    return {"files": files, "dir": str(od)}


def render_for_post(cid: str, quality: str, cancel=None) -> Path:
    """Posting uses a cached full-quality render, re-made only if the clip changed."""
    clip = db.one("SELECT * FROM clips WHERE id=?", [cid])
    d = config.project_dir(clip["project_id"]) / "clips" / cid
    d.mkdir(parents=True, exist_ok=True)
    stamp = int(clip["updated_at"] or 0)
    out = d / f"post_{quality}_{stamp}.mp4"
    if not out.exists():
        for old in d.glob(f"post_{quality}_*.mp4"):
            old.unlink(missing_ok=True)
        if not reuse_hd(cid, quality, out):
            _render_clip(cid, quality, out, cancel, None)
    return out

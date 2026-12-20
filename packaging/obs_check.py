"""End-to-end check of the OBS live link against a stand-in obs-websocket v5 server (runs in CI).

    python packaging/obs_check.py [engine_dir] [--source video.mp4] [--stub-whisper]

The stand-in OBS goes live (StreamStateChanged) without recording. ClipMaker must ask it to StartRecord;
the stand-in then writes a growing MKV in real time from a ~3 minute spoken test video. The check takes
sermon marks, ends the stream, and expects ClipMaker to StopRecord, transcribe live, make a project, save
clips and schedule posts. Needs espeak-ng (unless --source), the Python package `websockets` (only for the
stand-in server) and internet for the Whisper tiny model (unless --stub-whisper, for machines without it)."""
import asyncio, json, os, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
SOURCE = sys.argv[sys.argv.index("--source") + 1] if "--source" in sys.argv else None
if SOURCE in ARGS:
    ARGS.remove(SOURCE)
ENGINE = Path(ARGS[0] if ARGS else Path(__file__).resolve().parent.parent / "engine").resolve()
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
REC_S = 180
import websockets
from clickmaker import config
data = tempfile.mkdtemp()
config.set_data_dir(data)
from clickmaker import db, obs, ffmpeg, transcribe
from whisper_check import FR_LONG, EN_LONG, tts, concat
db.init()
if "--stub-whisper" in sys.argv:
    transcribe._load_model = lambda name, device: object()
    transcribe.detect_spoken = lambda model, pcm, windows=8: ("fr", ["fr"])
    def _fake(model, pcm, settings, *, language, task, multilingual, offset_ms=0, on_segment=None):
        n = int(len(pcm) / 16000 / 0.5)
        class I: language = "fr"
        return [(offset_ms + i * 500, offset_ms + i * 500 + 400, "faith" + ("." if i % 9 == 8 else "")) for i in range(n)], I()
    transcribe.whisper_words = _fake
recdir = tempfile.mkdtemp()
PASSWORD = "hunter2"
obs.LIVE_CHUNK_MS = 30_000

# ---- a spoken test video, longer than the recording
ff = ffmpeg.ffmpeg_bin()
if SOURCE:
    SRC = SOURCE
else:
    work = Path(tempfile.mkdtemp())
    parts = [tts(t, v, work / f"p{i}.wav") for i, (t, v) in enumerate(zip(FR_LONG + EN_LONG, ["fr"] * 3 + ["en"] * 3))]
    speech = concat(ff, parts, work / "speech.flac", repeat=3)
    SRC = str(work / "service.mp4")
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={REC_S + 30}",
                    "-i", str(speech), "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-g", "60", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", SRC], check=True)
# ---- fake OBS
state = {"active": False, "start": 0.0, "path": None, "proc": None, "streaming": False, "requests": []}
path = os.path.join(recdir, "2026-12-20 10-00-00.mkv")


def start_record():
    state["proc"] = subprocess.Popen([ff, "-v", "error", "-y", "-re", "-i", SRC, "-c", "copy", path], stdin=subprocess.PIPE)
    state.update(active=True, start=time.time(), path=path)
    return {"outputActive": True, "outputState": "OBS_WEBSOCKET_OUTPUT_STARTED", "outputPath": None}


def stop_record():
    state["proc"].communicate(b"q", timeout=60)  # ffmpeg finishes the file cleanly, like OBS
    state["active"] = False
    return {"outputActive": False, "outputState": "OBS_WEBSOCKET_OUTPUT_STOPPED", "outputPath": path}
clients = set()
async def handler(ws):
    salt, challenge = "s4lt", "ch4ll"
    await ws.send(json.dumps({"op": 0, "d": {"obsWebSocketVersion": "5.5.0", "rpcVersion": 1,
                                            "authentication": {"salt": salt, "challenge": challenge}}}))
    ident = json.loads(await ws.recv())
    assert ident["op"] == 1, ident
    want = obs.auth_string(PASSWORD, salt, challenge)
    if ident["d"].get("authentication") != want:
        await ws.close(4009, "auth failed"); return
    await ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
    clients.add(ws)
    try:
        async for raw in ws:
            m = json.loads(raw)
            d = m["d"]; rt = d["requestType"]
            resp = {}
            if rt == "GetVersion": resp = {"obsVersion": "31.0.0", "obsWebSocketVersion": "5.5.0"}
            elif rt == "GetRecordStatus":
                resp = {"outputActive": state["active"], "outputDuration": int((time.time() - state["start"]) * 1000) if state["active"] else 0}
            elif rt == "GetRecordDirectory": resp = {"recordDirectory": recdir}
            elif rt == "GetStreamStatus": resp = {"outputActive": state["streaming"]}
            ev = None
            if rt in ("StartRecord", "StopRecord"):
                state["requests"].append(rt)
                ev = start_record() if rt == "StartRecord" else stop_record()
            await ws.send(json.dumps({"op": 7, "d": {"requestType": rt, "requestId": d["requestId"],
                                                     "requestStatus": {"result": True, "code": 100}, "responseData": resp}}))
            if ev:
                await event(ev)
    finally:
        clients.discard(ws)

async def event(data, kind="RecordStateChanged"):
    for c in list(clients):
        await c.send(json.dumps({"op": 5, "d": {"eventType": kind, "eventIntent": 64, "eventData": data}}))

loop = asyncio.new_event_loop()
async def serve():
    async with websockets.serve(handler, "127.0.0.1", 4466, subprotocols=["obswebsocket.json"]):
        await asyncio.Future()
threading.Thread(target=lambda: loop.run_until_complete(serve()), daemon=True).start()
time.sleep(1)

# ---- account for posting
db.insert("social_accounts", {"id": "acc1", "platform": "youtube", "ext_id": "x", "name": "Church", "avatar": "",
                              "meta_json": "{}", "status": "ok", "created_at": db.now()})
config.save_settings({"obs_enabled": True, "obs_port": 4466, "obs_password": PASSWORD, "ai_provider": "offline",
                      "encoder": "cpu", "whisper_model": "tiny", "whisper_device": "cpu", "obs_save_quality": "1080", "obs_export_count": 2, "obs_post": True,
                      "obs_post_accounts": ["acc1", "missing"], "obs_post_count": 2, "obs_post_delay_min": 30,
                      "obs_post_gap_min": 120, "export_dir": os.path.join(data, "exports")})
link = obs.start()
for _ in range(30):
    if link.state == "connected": break
    time.sleep(0.5)
print("link:", link.status()["state"], link.obs_version, link.error)
assert link.state == "connected"

# go live: no recording; ClipMaker has to start one
state["streaming"] = True
asyncio.run_coroutine_threadsafe(event({"outputActive": True, "outputState": "OBS_WEBSOCKET_OUTPUT_STARTED"}, "StreamStateChanged"), loop)
time.sleep(5)
print("requests after going live:", state["requests"])
print("session:", link.status()["session"])
time.sleep(5); print("mark start", link.mark("start"))
time.sleep(REC_S - 20); print("mark end", link.mark("end"))
time.sleep(10)
print("live before stop:", json.dumps({k: v for k, v in link.status()["session"].items() if k in ("live", "transcribed_ms", "words", "message")}))
state["streaming"] = False
asyncio.run_coroutine_threadsafe(event({"outputActive": False, "outputState": "OBS_WEBSOCKET_OUTPUT_STOPPED"}, "StreamStateChanged"), loop)
last = None
deadline = time.time() + 600
while time.time() < deadline:
    st = link.status()
    s = st["session"] or (st["history"][0] if st["history"] else None)
    line = s and f'{s["state"]}: {s["message"]}'
    if line != last: print("  ", line); last = line
    if s and s["state"] in ("done", "failed"): break
    time.sleep(1)
print("final:", json.dumps(s, indent=1))
p = db.one("SELECT * FROM projects WHERE id=?", [s["project_id"]])
print("project:", p["title"], p["language"], p["stage"], p["curation_json"])
print("words:", db.one("SELECT COUNT(*) n, MIN(start_ms) a, MAX(end_ms) b FROM words WHERE project_id=?", [p["id"]]))
print("clips:", db.q("SELECT title, ranges_json, score FROM clips WHERE project_id=?", [p["id"]]))
print("files:", os.listdir(s["export_dir"]) if s.get("export_dir") else None)
print("posts:", [(x["account_id"], round((x["publish_at"] - time.time()) / 60), x["title"]) for x in db.q("SELECT * FROM posts")])

problems = []
if state["requests"] != ["StartRecord", "StopRecord"]: problems.append(f"expected StartRecord then StopRecord, got {state['requests']}")
if s["state"] != "done": problems.append(f"session ended {s['state']}: {s['message']}")
if s["live"] != "running": problems.append(f"live transcription didn't run ({s['live']})")
if not p or p["stage"] != "complete": problems.append("project didn't complete")
if not s.get("export_dir") or not os.listdir(s["export_dir"]): problems.append("no clips saved")
if not db.q("SELECT id FROM posts"): problems.append("no posts scheduled")
if problems:
    print("FAILED:\n- " + "\n- ".join(problems), file=sys.stderr); sys.exit(1)
print("OBS check passed")

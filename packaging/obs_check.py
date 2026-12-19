"""End-to-end check of the OBS live link against a stand-in obs-websocket v5 server (runs in CI).

    python packaging/obs_check.py [engine_dir]

Makes a ~3 minute spoken test video, "records" it into a growing MKV in real time while the stand-in OBS
reports recording, checks that ClipMaker connects with the password, transcribes while recording, takes
sermon marks, and after the stop makes a project, saves clips and schedules posts. Needs espeak-ng,
the Python package `websockets` (only for the stand-in server) and internet for the Whisper tiny model."""
import asyncio, json, os, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
ENGINE = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "engine").resolve()
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
REC_S = 180
import websockets
from clickmaker import config
data = tempfile.mkdtemp()
config.set_data_dir(data)
from clickmaker import db, obs, ffmpeg
from whisper_check import FR_LONG, EN_LONG, tts, concat
db.init()
recdir = tempfile.mkdtemp()
PASSWORD = "hunter2"
obs.LIVE_CHUNK_MS = 30_000

# ---- a spoken test video, longer than the recording
work = Path(tempfile.mkdtemp())
ff = ffmpeg.ffmpeg_bin()
parts = [tts(t, v, work / f"p{i}.wav") for i, (t, v) in enumerate(zip(FR_LONG + EN_LONG, ["fr"] * 3 + ["en"] * 3))]
speech = concat(ff, parts, work / "speech.flac", repeat=3)
SRC = str(work / "service.mp4")
subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=30:duration={REC_S + 30}",
                "-i", str(speech), "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-g", "60", "-pix_fmt", "yuv420p",
                "-c:a", "aac", SRC], check=True)
# ---- fake OBS
state = {"active": False, "start": 0.0, "path": None, "proc": None}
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
            await ws.send(json.dumps({"op": 7, "d": {"requestType": rt, "requestId": d["requestId"],
                                                     "requestStatus": {"result": True, "code": 100}, "responseData": resp}}))
    finally:
        clients.discard(ws)

async def event(data):
    for c in list(clients):
        await c.send(json.dumps({"op": 5, "d": {"eventType": "RecordStateChanged", "eventIntent": 64, "eventData": data}}))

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

# start recording: ffmpeg writes a growing file in real time
path = os.path.join(recdir, "2026-12-20 10-00-00.mkv")
args = [ff, "-v", "error", "-y", "-re", "-i", SRC, "-t", str(REC_S), "-c", "copy"]
state["proc"] = subprocess.Popen(args + [path])
state.update(active=True, start=time.time(), path=path)
asyncio.run_coroutine_threadsafe(event({"outputActive": True, "outputState": "OBS_WEBSOCKET_OUTPUT_STARTED", "outputPath": None}), loop)
time.sleep(4)
print("session:", link.status()["session"])
time.sleep(6); print("mark start", link.mark("start"))
time.sleep(REC_S - 20); print("mark end", link.mark("end"))
state["proc"].wait()
print("live before stop:", json.dumps({k: v for k, v in link.status()["session"].items() if k in ("live", "transcribed_ms", "words", "message")}))
state["active"] = False
asyncio.run_coroutine_threadsafe(event({"outputActive": False, "outputState": "OBS_WEBSOCKET_OUTPUT_STOPPED", "outputPath": path}), loop)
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
if s["state"] != "done": problems.append(f"session ended {s['state']}: {s['message']}")
if s["live"] != "running": problems.append(f"live transcription didn't run ({s['live']})")
if not p or p["stage"] != "complete": problems.append("project didn't complete")
if not s.get("export_dir") or not os.listdir(s["export_dir"]): problems.append("no clips saved")
if not db.q("SELECT id FROM posts"): problems.append("no posts scheduled")
if problems:
    print("FAILED:\n- " + "\n- ".join(problems), file=sys.stderr); sys.exit(1)
print("OBS check passed")

"""Live link to OBS Studio through obs-websocket (built into OBS 28 and later).

When the live stream starts, ClipMaker asks OBS to record alongside it (setting obs_follow_stream) and
stops that recording when the stream ends; a recording you start yourself is followed too. While OBS records, ClipMaker transcribes the recording as it grows (when the file format allows it),
so when the recording stops only the last minute or two is left to transcribe. Then it makes a project
from the recording, clips it with the chosen recipe, saves the clips to a folder and, if turned on,
schedules the best ones to post after the service with the normal posting queue.

"Sermon start" / "Sermon end" marks (buttons in the app, or Ctrl+Alt+S / Ctrl+Alt+E) limit clipping to
the preaching. Nothing here changes OBS's settings: ClipMaker listens, asks for the recording and stream
status, and starts/stops a recording only to follow the live stream."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import sys
import threading
import time
import uuid
from pathlib import Path

from . import captions, config, db, ffmpeg, jobs, pipeline, transcribe

VIDEO_EXT = {".mkv", ".mp4", ".mov", ".flv", ".ts", ".m3u8", ".fmp4"}
LIVE_CHUNK_MS = 90_000      # transcribe the recording in pieces of about this length
LIVE_SAFETY_MS = 8_000      # stay this far behind the recording's end (OBS buffers before writing)
TAIL_DROP_MS = 3_000        # words this close to a piece's end may be cut off: redo them with the next piece


class WSError(RuntimeError):
    pass


# ------------------------------------------------------------------ websocket
class WS:
    """Just enough of a WebSocket client (RFC 6455) for obs-websocket on this PC: text frames, ping/pong."""

    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET / HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
               f"Sec-WebSocket-Protocol: obswebsocket.json\r\n\r\n")
        self.sock.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WSError("OBS closed the connection during the handshake")
            head += chunk
        head, _, self.buf = head.partition(b"\r\n\r\n")
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status + b" ":
            raise WSError(f"OBS refused the WebSocket connection ({status.decode(errors='replace')})")
        want = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if want not in head:
            raise WSError("Unexpected WebSocket handshake reply")
        self.lock = threading.Lock()

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise WSError("OBS closed the connection")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send(self, opcode: int, payload: bytes) -> None:
        head = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self.lock:
            self.sock.sendall(head + mask + body)

    def send_json(self, obj: dict) -> None:
        self._send(0x1, json.dumps(obj).encode())

    def recv_json(self, timeout: float | None) -> dict | None:
        """Next JSON message, or None if nothing arrived within timeout."""
        self.sock.settimeout(timeout)
        message = b""
        try:
            while True:
                if not self.buf:
                    try:
                        self.buf = self.sock.recv(65536)
                    except socket.timeout:
                        if message:
                            continue
                        return None
                    if not self.buf:
                        raise WSError("OBS closed the connection")
                self.sock.settimeout(10)  # a frame has started: read the rest of it
                b0, b1 = self._read(2)
                opcode, n = b0 & 0x0F, b1 & 0x7F
                if n == 126:
                    n = struct.unpack("!H", self._read(2))[0]
                elif n == 127:
                    n = struct.unpack("!Q", self._read(8))[0]
                mask = self._read(4) if b1 & 0x80 else b""
                data = self._read(n)
                if mask:
                    data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                if opcode == 0x8:
                    raise WSError("OBS closed the connection")
                if opcode == 0x9:
                    self._send(0xA, data)
                    continue
                if opcode in (0x1, 0x0, 0x2):
                    message += data
                    if b0 & 0x80:
                        return json.loads(message.decode("utf-8"))
        finally:
            self.sock.settimeout(None)

    def close(self) -> None:
        try:
            self._send(0x8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


def auth_string(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


# ------------------------------------------------------------------ session
def _sessions_dir() -> Path:
    d = config.DATA_DIR / "obs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _below_normal(on: bool) -> None:
    """Keep the engine (and the FFmpeg it starts) below OBS in CPU priority during a live service."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.SetPriorityClass(k.GetCurrentProcess(), 0x4000 if on else 0x20)  # BELOW_NORMAL / NORMAL
    except Exception:
        pass


class Session:
    """One OBS recording: live transcript, sermon marks, then project -> saved clips -> scheduled posts."""

    def __init__(self, link: "Link", path: str | None, elapsed_ms: int):
        self.link = link
        self.id = time.strftime("%Y%m%d-%H%M%S")
        self.paths: list[str] = [path] if path else []
        self.started_at = time.time() - elapsed_ms / 1000
        self.marks: list[dict] = []
        self.words: list[tuple[int, int, str]] = []
        self.cursor_ms = 0
        self.heard: list[str] = []
        self.task = ""
        self.live = "waiting"     # waiting | running | off | unreadable | split
        self.state = "recording"  # recording | finishing | processing | saving | done | failed
        self.message = "Recording"
        self.project_id: str | None = None
        self.export_dir: str | None = None
        self.posts = 0
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._live_loop, name="obs-live", daemon=True)
        self.thread.start()
        self.save()

    # ------------------------------------------------------------ info
    def elapsed_ms(self) -> int:
        return int((time.time() - self.started_at) * 1000)

    def info(self) -> dict:
        return {"id": self.id, "path": self.paths[-1] if self.paths else None, "files": len(self.paths),
                "started_at": self.started_at, "elapsed_ms": self.elapsed_ms() if self.state == "recording" else None,
                "marks": self.marks, "transcribed_ms": self.cursor_ms, "words": len(self.words), "live": self.live,
                "state": self.state, "message": self.message, "project_id": self.project_id,
                "export_dir": self.export_dir, "posts": self.posts, "translating": self.task == "translate"}

    def save(self) -> None:
        try:
            (_sessions_dir() / f"{self.id}.json").write_text(json.dumps(self.info()), "utf-8")
        except Exception:
            pass

    def mark(self, kind: str) -> dict:
        t = self.elapsed_ms()
        self.marks.append({"kind": kind, "t_ms": t})
        self.save()
        return {"kind": kind, "t_ms": t}

    def sermon_range(self, duration_ms: int) -> list[float] | None:
        starts = [m["t_ms"] for m in self.marks if m["kind"] == "start"]
        ends = [m["t_ms"] for m in self.marks if m["kind"] == "end"]
        if not starts and not ends:
            return None
        a = min(starts) if starts else 0
        later_ends = [e for e in ends if e > a]
        b = max(later_ends) if later_ends else duration_ms
        b = min(b, duration_ms)
        if b - a < 30_000:
            return None  # marks too close together to clip from: use the whole recording
        return [a / 1000, b / 1000]

    # ------------------------------------------------------------ live transcription
    def _plan(self, model, pcm, settings) -> tuple[str | None, str, bool]:
        subs = "en" if settings.get("subtitle_language", "en") == "en" else "spoken"
        chosen = settings.get("obs_language") or "auto"
        chosen = None if chosen == "auto" else chosen
        if subs == "en" and not chosen:
            _, langs = transcribe.detect_spoken(model, pcm, windows=3)
            for lang in langs:
                if lang not in self.heard:
                    self.heard.append(lang)
        task, multi = transcribe.plan_task(subs, chosen, self.heard if not chosen else [chosen])
        lang = chosen or (self.heard[0] if self.heard and not multi else None)
        if task == "transcribe" and subs != "en" and not chosen:
            lang = None
        return lang, task, multi

    def _transcribe_piece(self, path: str, end_ms: int, final: bool) -> bool:
        """Transcribe [cursor, end_ms). Returns False if the file couldn't be read that far yet."""
        settings = config.load_settings()
        start = self.cursor_ms
        if end_ms - start < 1_000:
            return True
        pcm = transcribe._pcm16k(Path(path), start / 1000, (end_ms - start) / 1000)
        got_ms = int(len(pcm) / 16)
        if not final and got_ms < (end_ms - start) * 0.8:
            return False
        name = settings.get("whisper_model", "small")
        model = transcribe._load_model(name, settings.get("whisper_device", "auto"))
        lang, task, multi = self._plan(model, pcm, settings)
        if task == "translate" and name.startswith("distil"):
            model = transcribe._load_model("small", settings.get("whisper_device", "auto"))
        words, _ = transcribe.whisper_words(model, pcm, settings, language=lang, task=task, multilingual=multi,
                                            offset_ms=start)
        real_end = start + got_ms
        if not final:
            keep_until = real_end - TAIL_DROP_MS
            words = [w for w in words if w[0] < keep_until]
            new_cursor = max(start + 1, words[-1][1] if words else keep_until)
        else:
            new_cursor = real_end
        with self.lock:
            self.words.extend(words)
            self.cursor_ms = new_cursor
            self.task = self.task if self.task == "translate" else task
        self.save()
        return True

    def _live_loop(self) -> None:
        settings = config.load_settings()
        if not settings.get("obs_live", True):
            self.live = "off"
            return
        _below_normal(True)
        try:
            while not self.stop.wait(5):
                if len(self.paths) != 1:
                    if len(self.paths) > 1:
                        self.live = "split"  # OBS split the recording into several files: transcribe at the end
                        return
                    continue
                end = self.elapsed_ms() - LIVE_SAFETY_MS
                if end - self.cursor_ms < LIVE_CHUNK_MS:
                    continue
                try:
                    ok = self._transcribe_piece(self.paths[0], end, final=False)
                except transcribe.TranscribeError:
                    ok = False
                except Exception as e:  # noqa
                    print("obs live transcription error", e, flush=True)
                    ok = False
                if ok:
                    self.live = "running"
                    self.message = f"Recording · transcribed up to {self.cursor_ms // 60000} min"
                elif self.cursor_ms == 0 and self.elapsed_ms() > 4 * 60_000:
                    # plain MP4 can't be read until OBS finishes it
                    self.live = "unreadable"
                    self.message = "Recording · live transcription needs MKV or Hybrid MP4 in OBS"
                    return
        except Exception as e:  # noqa
            print("obs live loop stopped", e, flush=True)

    # ------------------------------------------------------------ after the recording
    def finish(self, final_path: str | None) -> None:
        threading.Thread(target=self._finish, args=(final_path,), name="obs-finish", daemon=True).start()

    def _set(self, state: str, message: str) -> None:
        self.state, self.message = state, message
        self.save()

    def _finish(self, final_path: str | None) -> None:
        try:
            self.stop.set()
            self.thread.join(timeout=600)
            if final_path and final_path not in self.paths:
                self.paths.append(final_path)
            self.paths = [p for p in self.paths if p and Path(p).exists()]
            if not self.paths:
                self._set("failed", "Couldn't find the OBS recording file")
                return
            self._set("finishing", "Recording stopped · preparing")
            source = self.paths[0]
            if len(self.paths) > 1:
                source = self._join_files()
            meta = ffmpeg.probe(source)
            settings = config.load_settings()
            have_live = len(self.paths) == 1 and self.live == "running"
            if have_live and meta["has_audio"]:
                self._set("finishing", "Transcribing the last minutes")
                self._transcribe_piece(source, meta["duration_ms"], final=True)
            self._make_project(source, meta, settings, use_words=have_live)
            self._after_processing(settings)
        except Exception as e:  # noqa
            import traceback
            traceback.print_exc()
            self._set("failed", f"Failed: {str(e)[:300]}")
        finally:
            _below_normal(False)
            self.link.session_done(self)

    def _join_files(self) -> str:
        out = Path(self.paths[0]).with_name(Path(self.paths[0]).stem + " (joined).mkv")
        lst = _sessions_dir() / f"{self.id}-files.txt"
        lst.write_text("".join("file '" + p.replace("'", "'\\''") + "'\n" for p in self.paths), "utf-8")
        self._set("finishing", f"Joining {len(self.paths)} recording files")
        r = ffmpeg.run([ffmpeg.ffmpeg_bin(), "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c", "copy", str(out)], timeout=3600)
        if r.returncode != 0:
            raise RuntimeError("Couldn't join OBS's split recording files")
        return str(out)

    def _make_project(self, source: str, meta: dict, settings: dict, use_words: bool) -> None:
        rec = db.one("SELECT json FROM recipes WHERE id=?", [settings.get("obs_recipe_id") or ""]) \
            or db.one("SELECT json FROM recipes WHERE is_default=1")
        rj = db.jload(rec["json"], {}) if rec else {}
        curation = dict(rj.get("clipping") or {})
        if not settings.get("obs_recipe_id") or curation.get("genre") in (None, "", "Auto"):
            curation["genre"] = "Church"
        curation["subtitles"] = "en" if settings.get("subtitle_language", "en") == "en" else "spoken"
        if int(settings.get("obs_max_clips") or 0):
            curation["max_clips"] = int(settings["obs_max_clips"])
        rng = self.sermon_range(meta["duration_ms"])
        if rng:
            curation["range"] = rng
        render = {"aspect": rj.get("aspect", "9:16"), "toggles": rj.get("toggles") or {}}
        title = "Service " + time.strftime("%d %b %Y %H:%M", time.localtime(self.started_at))
        pid = pipeline.create_project(source, title, settings.get("obs_language") or "auto",
                                      settings.get("obs_recipe_id") or None, settings.get("obs_brand_kit_id") or None,
                                      curation, render, None, meta=meta, start=False)
        if use_words and self.words:
            spoken = next((h for h in self.heard), "") or (settings.get("obs_language") or "")
            lang = "en" if self.task == "translate" else (spoken or "en")
            words = sorted(self.words)
            db.many("INSERT INTO words(project_id,idx,start_ms,end_ms,text) VALUES(?,?,?,?,?)",
                    [(pid, i, s, e, t) for i, (s, e, t) in enumerate(words)])
            cur = {**curation, "spoken_language": spoken or lang, "translated": self.task == "translate"}
            db.update("projects", pid, {"language": lang, "curation_json": db.jdump(cur)})
            (config.project_dir(pid) / "transcript.srt").write_text(captions.build_srt(words), "utf-8")
        self.project_id = pid
        self._set("processing", "Finding the best moments")
        pipeline.start_process(pid, lane="obs")

    def _after_processing(self, settings: dict) -> None:
        pid = self.project_id
        while True:
            time.sleep(3)
            p = db.one("SELECT stage, stage_detail FROM projects WHERE id=?", [pid])
            j = db.one("SELECT status, error FROM jobs WHERE ref_id=? ORDER BY created_at DESC LIMIT 1", [pid])
            if not p:
                self._set("failed", "The project was deleted")
                return
            if p["stage"] == "complete":
                break
            if (j and j["status"] in ("failed", "cancelled")) or p["stage"] in ("failed", "cancelled"):
                self._set("failed", f"Processing stopped: {(j or {}).get('error') or p['stage']}")
                return
            self.message = f"Processing · {p['stage_detail'] or p['stage']}"
        clips = db.q("SELECT id FROM clips WHERE project_id=? AND preview_status='done' ORDER BY score DESC", [pid])
        if not clips:
            self._set("done", "No clips found in this recording")
            return
        ids = [c["id"] for c in clips]
        n_export = int(settings.get("obs_export_count") or 0)
        if settings.get("obs_save", True):
            ids_out = ids[:n_export] if n_export else ids
            base = settings.get("obs_save_dir") or str(Path(settings.get("export_dir") or ".") / "OBS")
            out_dir = str(Path(base) / time.strftime("%Y-%m-%d %H%M", time.localtime(self.started_at)))
            q = settings.get("obs_save_quality") or "1080"
            self._set("saving", f"Saving {len(ids_out)} clips")
            jid = jobs.submit("export", pid, lambda jid, ev: pipeline.export_clips(jid, ev, ids_out, q, out_dir,
                                                                                    False, False), "obs-save")
            while True:
                time.sleep(3)
                j = db.one("SELECT status, error, detail FROM jobs WHERE id=?", [jid])
                if j["status"] in ("done", "failed", "cancelled"):
                    break
                self.message = f"Saving · {j.get('detail') or ''}".strip()
            if j["status"] != "done":
                self._set("failed", f"Saving the clips failed: {j.get('error') or j['status']}")
                return
            self.export_dir = out_dir
        self.posts = schedule_posts(ids, settings)
        msg = f"{len(ids)} clips ready"
        if self.export_dir:
            msg += " and saved"
        if self.posts:
            msg += f" · {self.posts} posts scheduled"
        self._set("done", msg)


def schedule_posts(clip_ids: list[str], settings: dict, now: float | None = None) -> int:
    """Queue the top clips on the chosen accounts, first one `obs_post_delay_min` after now, then one every
    `obs_post_gap_min`. They are ordinary scheduled posts: visible in Calendar, editable or deletable there
    until they go out."""
    if not settings.get("obs_post"):
        return 0
    accounts = [a for a in (settings.get("obs_post_accounts") or [])
                if db.one("SELECT id FROM social_accounts WHERE id=?", [a])]
    count = int(settings.get("obs_post_count") or 0)
    if not accounts or count <= 0:
        return 0
    now = now or db.now()
    first = now + max(0, int(settings.get("obs_post_delay_min") or 0)) * 60
    gap = max(0, int(settings.get("obs_post_gap_min") or 0)) * 60
    privacy = settings.get("default_privacy", "public")
    n = 0
    for i, cid in enumerate(clip_ids[:count]):
        c = db.one("SELECT title, description, hashtags_json FROM clips WHERE id=?", [cid])
        if not c:
            continue
        tags = " ".join(db.jload(c["hashtags_json"], []) or [])
        desc = ((c["description"] or "") + ("\n\n" + tags if tags else "")).strip()
        for aid in accounts:
            db.insert("posts", {"id": db.new_id("pst_"), "clip_id": cid, "account_id": aid,
                                "title": c["title"] or "", "description": desc, "privacy": privacy,
                                "publish_at": first + i * gap, "status": "scheduled", "ext_url": None,
                                "error": None, "attempts": 0, "quality": None, "created_at": db.now(),
                                "updated_at": db.now()})
            n += 1
    return n


# ------------------------------------------------------------------ link
class Link:
    """Background connection to OBS. Reconnects by itself; idle while the link is turned off."""

    def __init__(self):
        self.state = "off"          # off | connecting | connected | error
        self.error = ""
        self.obs_version = ""
        self.recording = False
        self.streaming = False
        self.we_record = False      # ClipMaker asked OBS to record because the live stream started
        self.session: Session | None = None
        self.history: list[dict] = []
        self.ws: WS | None = None
        self.pending: dict[str, dict] = {}
        self.kick = threading.Event()
        self.t = threading.Thread(target=self._loop, name="obs-link", daemon=True)

    def start(self) -> "Link":
        self.t.start()
        return self

    def status(self) -> dict:
        s = config.load_settings()
        return {"enabled": bool(s.get("obs_enabled")), "state": self.state, "error": self.error,
                "obs_version": self.obs_version, "recording": self.recording, "streaming": self.streaming,
                "auto_recording": self.we_record,
                "session": self.session.info() if self.session else None,
                "history": self.history[:5]}

    def reconnect(self) -> None:
        if self.ws:
            self.ws.close()
        self.kick.set()

    def mark(self, kind: str) -> dict:
        if not self.session or self.session.state != "recording":
            raise ValueError("ClipMaker isn't following a service right now (OBS isn't live or recording)")
        return self.session.mark(kind)

    def session_done(self, s: Session) -> None:
        self.history.insert(0, s.info())
        self.history = self.history[:10]
        if self.session is s:
            self.session = None

    # ------------------------------------------------------------ protocol
    def _request(self, kind: str, data: dict | None = None, timeout: float = 5.0) -> dict:
        rid = uuid.uuid4().hex
        self.ws.send_json({"op": 6, "d": {"requestType": kind, "requestId": rid, "requestData": data or {}}})
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = self.ws.recv_json(max(0.1, deadline - time.time()))
            if msg is None:
                continue
            if msg.get("op") == 7 and msg["d"].get("requestId") == rid:
                st = msg["d"].get("requestStatus", {})
                if not st.get("result"):
                    raise WSError(f"OBS said no to {kind}: {st.get('comment') or st.get('code')}")
                return msg["d"].get("responseData") or {}
            self._handle(msg)
        raise WSError(f"OBS didn't answer {kind}")

    def _connect(self, s: dict) -> None:
        self.state, self.error = "connecting", ""
        self.ws = WS(s.get("obs_host") or "127.0.0.1", int(s.get("obs_port") or 4455))
        hello = self.ws.recv_json(5)
        if not hello or hello.get("op") != 0:
            raise WSError("This doesn't look like obs-websocket (OBS 28 or later)")
        d = hello["d"]
        ident = {"rpcVersion": 1, "eventSubscriptions": 1 << 6}  # Outputs events (stream + recording)
        if d.get("authentication"):
            pw = config.get_secret("obs_password") or ""
            if not pw:
                raise WSError("OBS asks for a password: enter the WebSocket server password")
            ident["authentication"] = auth_string(pw, d["authentication"]["salt"], d["authentication"]["challenge"])
        self.ws.send_json({"op": 1, "d": ident})
        try:
            msg = self.ws.recv_json(5)
        except WSError:
            msg = None  # OBS hangs up on a wrong password
        if not msg or msg.get("op") != 2:
            raise WSError("OBS didn't accept the connection (wrong password?)")
        self.obs_version = ""
        try:
            v = self._request("GetVersion")
            self.obs_version = f"OBS {v.get('obsVersion', '?')}, WebSocket {v.get('obsWebSocketVersion', '?')}"
        except WSError:
            pass
        self.state = "connected"

    def _record_dir(self) -> str | None:
        try:
            return self._request("GetRecordDirectory").get("recordDirectory")
        except WSError:
            return None

    def _newest_recording(self, since: float) -> str | None:
        d = self._record_dir()
        if not d or not Path(d).is_dir():
            return None
        files = [p for p in Path(d).iterdir() if p.suffix.lower() in VIDEO_EXT and p.stat().st_mtime >= since - 5]
        return str(max(files, key=lambda p: p.stat().st_mtime)) if files else None

    def _handle(self, msg: dict) -> None:
        if msg.get("op") != 5:
            return
        ev = msg["d"].get("eventType")
        data = msg["d"].get("eventData") or {}
        if ev == "RecordStateChanged":
            state = data.get("outputState")
            if state == "OBS_WEBSOCKET_OUTPUT_STARTED":
                self._started(data.get("outputPath"), 0)
            elif state == "OBS_WEBSOCKET_OUTPUT_STOPPED":
                self._stopped(data.get("outputPath"))
        elif ev == "StreamStateChanged":
            state = data.get("outputState")
            if state == "OBS_WEBSOCKET_OUTPUT_STARTED":
                self._stream_started()
            elif state == "OBS_WEBSOCKET_OUTPUT_STOPPED":
                self._stream_stopped()
        elif ev == "RecordFileChanged" and self.session:
            p = data.get("newOutputPath")
            if p and p not in self.session.paths:
                self.session.paths.append(p)

    def _started(self, path: str | None, elapsed_ms: int) -> None:
        self.recording = True
        s = config.load_settings()
        if not s.get("obs_auto", True) or (self.session and self.session.state == "recording"):
            return
        if not path:
            time.sleep(1.5)  # let OBS create the file
            path = self._newest_recording(time.time() - elapsed_ms / 1000)
        self.session = Session(self, path, elapsed_ms)

    # ------------------------------------------------------------ follow the live stream
    def _stream_started(self) -> None:
        """Going live: ask OBS to record alongside the stream so there is a file to clip. Only when
        'Follow the live stream' is on and OBS isn't already recording."""
        self.streaming = True
        s = config.load_settings()
        if not s.get("obs_follow_stream", True) or self.recording:
            return
        try:
            self._request("StartRecord")
            self.we_record = True
        except WSError as e:
            self.error = f"Couldn't start recording in OBS: {str(e)[:200]}"

    def _stream_stopped(self) -> None:
        """Stream ended: stop the recording ClipMaker started (never one you started yourself)."""
        self.streaming = False
        if self.we_record and self.recording:
            try:
                self._request("StopRecord")
            except WSError as e:
                self.error = f"Couldn't stop the recording in OBS: {str(e)[:200]}"
        self.we_record = False

    def _stopped(self, path: str | None) -> None:
        self.recording = False
        if self.session and self.session.state == "recording":
            self.session.finish(path)

    def _loop(self) -> None:
        last_poll = 0.0
        while True:
            s = config.load_settings()
            if not s.get("obs_enabled"):
                self.state, self.error = "off", ""
                self.kick.wait(3)
                self.kick.clear()
                continue
            try:
                self._connect(s)
                st = self._request("GetRecordStatus")
                if st.get("outputActive"):
                    self._started(None, int(st.get("outputDuration") or 0))
                    if self.session:
                        self.session.started_at = time.time() - int(st.get("outputDuration") or 0) / 1000
                elif not self.recording:
                    self.we_record = False
                if self._request("GetStreamStatus").get("outputActive"):
                    if not st.get("outputActive"):
                        self._stream_started()  # ClipMaker (re)started while already live
                    else:
                        self.streaming = True
                elif self.streaming:
                    self._stream_stopped()  # the stream ended while we were disconnected
                while True:
                    if self.kick.is_set() or not config.load_settings().get("obs_enabled"):
                        self.kick.clear()
                        break
                    msg = self.ws.recv_json(1.0)
                    if msg:
                        self._handle(msg)
                    if time.time() - last_poll > 3:
                        last_poll = time.time()
                        st = self._request("GetRecordStatus")
                        active = bool(st.get("outputActive"))
                        if active and self.session and self.session.state == "recording":
                            # keep the clock in step with OBS (pauses, drift)
                            self.session.started_at = time.time() - int(st.get("outputDuration") or 0) / 1000
                        if active and not self.recording:
                            self._started(None, int(st.get("outputDuration") or 0))
                        elif not active and self.recording:
                            self._stopped(None)  # missed the event: the file path comes from the session
                        live = bool(self._request("GetStreamStatus").get("outputActive"))
                        if live and not self.streaming:
                            self._stream_started()
                        elif not live and self.streaming:
                            self._stream_stopped()
            except (OSError, WSError, ValueError) as e:
                self.state = "error"
                self.error = _friendly(e)
            finally:
                if self.ws:
                    self.ws.close()
                    self.ws = None
            if self.state != "error":
                self.state = "connecting"
            self.kick.wait(5)
            self.kick.clear()


def _friendly(e: Exception) -> str:
    if isinstance(e, ConnectionRefusedError):
        return "OBS isn't answering. Open OBS, then Tools → WebSocket Server Settings → Enable WebSocket server."
    if isinstance(e, socket.timeout):
        return "OBS didn't answer in time. Check the port in Tools → WebSocket Server Settings."
    return str(e)[:300]


link: Link | None = None


def start() -> Link:
    global link
    if link is None:
        link = Link().start()
    return link

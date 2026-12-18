"""Checks that a bundled engine starts and can see FFmpeg, the same way the desktop app starts it.

    <python> packaging/smoke_test.py [engine_dir] [--require-bundled] [--skip-process]

--require-bundled also fails if FFmpeg is found anywhere other than engine/bin (used for the installer).
--skip-process skips the sample-video run (it downloads the ~75 MB Whisper "tiny" model).

Exits non-zero (and prints why) if the engine doesn't come up, /health fails, FFmpeg is missing,
the heavy libraries don't import, faster-whisper can't decode audio, or processing a short sample
video (import -> transcribe -> curate -> previews) doesn't finish."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    require_bundled = "--require-bundled" in sys.argv
    skip_process = "--skip-process" in sys.argv
    engine = Path(args[0] if args else Path(__file__).resolve().parent.parent / "engine").resolve()
    py = sys.executable
    token = "smoketest"

    # Same imports the pipeline needs; a missing wheel shows up here, not on a user's PC.
    subprocess.run([py, "-c", "import cv2, numpy, faster_whisper, ctranslate2, keyring, fastapi, uvicorn, httpx; print('imports ok')"],
                   cwd=engine, check=True)
    ff = subprocess.run([py, "-c", "from clickmaker import ffmpeg; print(ffmpeg.ffmpeg_bin())"],
                        cwd=engine, check=True, capture_output=True, text=True).stdout.strip()
    print("ffmpeg:", ff)
    det = subprocess.run([py, "-c", "import tempfile; from clickmaker import config, reframe; "
                          "config.set_data_dir(tempfile.mkdtemp()); print(reframe._detector(640, 360)[0])"],
                         cwd=engine, check=True, capture_output=True, text=True).stdout.strip()
    print("face detector:", det)
    if require_bundled and not Path(ff).resolve().is_relative_to(engine / "bin"):
        print("FFmpeg is not the bundled copy in engine/bin", file=sys.stderr)
        return 1

    work = Path(tempfile.mkdtemp(prefix="cm-smoke-"))
    sample, spoken = make_sample(ff, work)
    # faster-whisper decodes audio with PyAV, not our FFmpeg. A PyAV release that breaks it
    # (v1.0.0 shipped PyAV 19, which rejects faster-whisper's av.open arguments) fails here in seconds.
    dec = subprocess.run([py, "-c", "import sys; from faster_whisper.audio import decode_audio; "
                          "print(len(decode_audio(sys.argv[1])))", str(sample)],
                         cwd=engine, capture_output=True, text=True)
    if dec.returncode != 0 or not dec.stdout.strip().isdigit() or int(dec.stdout.strip()) == 0:
        print("faster-whisper could not decode audio:\n" + (dec.stderr or dec.stdout)[-1500:], file=sys.stderr)
        return 1
    print("faster-whisper decode ok:", dec.stdout.strip(), "samples")

    with tempfile.TemporaryDirectory() as data:
        proc = subprocess.Popen(
            [py, "-u", "-m", "clickmaker.main", "--port", "0", "--data-dir", data],
            cwd=engine, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            env={**os.environ, "CLICKMAKER_TOKEN": token, "PYTHONIOENCODING": "utf-8"},
        )
        try:
            port = None
            deadline = time.time() + 90
            while time.time() < deadline:
                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    continue
                print("engine:", line.rstrip())
                m = re.search(r"CLICKMAKER_READY port=(\d+)", line)
                if m:
                    port = int(m.group(1))
                    break
            if not port:
                print("Engine did not print CLICKMAKER_READY", file=sys.stderr)
                return 1

            base = f"http://127.0.0.1:{port}"
            for _ in range(30):
                try:
                    with urllib.request.urlopen(base + "/health", timeout=5) as r:
                        assert json.load(r).get("ok") is True
                    break
                except Exception:
                    time.sleep(1)
            else:
                print("/health never answered", file=sys.stderr)
                return 1

            req = urllib.request.Request(base + "/system", headers={"x-cm-token": token})
            with urllib.request.urlopen(req, timeout=60) as r:
                info = json.load(r)
            print("system:", json.dumps(info)[:600])
            blob = json.dumps(info)
            if "missing:" in blob or not info.get("encoders", {}).get("cpu"):
                print("FFmpeg not usable by the engine", file=sys.stderr)
                return 1
            if not skip_process and not process_sample(base, token, sample, spoken):
                return 1
            print("Smoke test passed")
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except Exception:
                proc.kill()


def make_sample(ff: str, work: Path) -> tuple[Path, bool]:
    """A ~12 s 720p video. Spoken English when the OS has a text-to-speech voice (Windows SAPI on the
    build runner, espeak elsewhere), so Whisper has real words to find; a plain tone otherwise."""
    text = ("Here is the one thing nobody tells you about building apps. Start small, ship it today, "
            "and listen to the people who use it. That is how you get better every single week.")
    wav = work / "speech.wav"
    spoken = False
    try:
        if sys.platform == "win32":
            ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                  f"$s.SetOutputToWaveFile('{wav}'); $s.Speak('{text}'); $s.Dispose()")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, timeout=120)
        else:
            tts = next((t for t in ("espeak-ng", "espeak") if shutil.which(t)), None)
            if tts:
                subprocess.run([tts, "-w", str(wav), text], check=True, timeout=120)
        spoken = wav.exists() and wav.stat().st_size > 10_000
    except Exception as e:
        print("text-to-speech unavailable, using a tone:", e)
    audio = ["-i", str(wav)] if spoken else ["-f", "lavfi", "-i", "sine=frequency=440:duration=12"]
    out = work / "sample.mp4"
    subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=12", *audio,
                    "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(out)],
                   check=True, timeout=300)
    print("sample video:", out, "(speech)" if spoken else "(tone)")
    return out, spoken


def process_sample(base: str, token: str, sample: Path, spoken: bool) -> bool:
    """Runs the sample through the same pipeline the app uses: import, local Whisper, curate, previews."""
    def call(method: str, path: str, body: dict | None = None):
        req = urllib.request.Request(base + path, method=method, headers={"x-cm-token": token,
                                     "content-type": "application/json"},
                                     data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)

    call("PUT", "/settings", {"transcriber": "local", "whisper_model": "tiny", "whisper_device": "cpu",
                              "ai_provider": "offline"})
    p = call("POST", "/projects", {"path": str(sample), "language": "en" if spoken else "auto"})
    pid, last = p["id"], None
    deadline = time.time() + 900
    while time.time() < deadline:
        p = call("GET", f"/projects/{pid}")
        line = f"{p['stage']} {p.get('progress', 0):.0%} {p.get('stage_detail') or ''}"
        if line != last:
            print("process:", line)
            last = line
        if p["stage"] in ("complete", "failed", "cancelled"):
            break
        time.sleep(2)
    if p["stage"] != "complete":
        print(f"Processing the sample did not finish: {p['stage']}: {p.get('error')}", file=sys.stderr)
        return False
    words = call("GET", f"/projects/{pid}/transcript")["words"]
    clips = call("GET", f"/projects/{pid}/clips")
    print(f"process: {len(words)} words, {len(clips)} clips:", " ".join(w[2] for w in words)[:200])
    if spoken and not words:
        print("Whisper found no words in the spoken sample", file=sys.stderr)
        return False
    return True


if __name__ == "__main__":
    sys.exit(main())

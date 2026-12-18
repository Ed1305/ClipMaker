"""Checks that a bundled engine starts and can see FFmpeg, the same way the desktop app starts it.

    <python> packaging/smoke_test.py [engine_dir] [--require-bundled]

--require-bundled also fails if FFmpeg is found anywhere other than engine/bin (used for the installer).

Exits non-zero (and prints why) if the engine doesn't come up, /health fails, FFmpeg is missing,
or the heavy libraries don't import."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    require_bundled = "--require-bundled" in sys.argv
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
            print("Smoke test passed")
            return 0
        finally:
            proc.terminate()
            try:
                proc.wait(10)
            except Exception:
                proc.kill()


if __name__ == "__main__":
    sys.exit(main())

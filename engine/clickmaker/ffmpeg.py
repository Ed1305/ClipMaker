"""FFmpeg discovery, probing, encoder detection and progress-aware execution."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from functools import lru_cache
from pathlib import Path
from typing import Callable

from . import config

ENGINE_ROOT = Path(__file__).resolve().parent.parent
CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


class Cancelled(Exception):
    pass


class FFmpegError(RuntimeError):
    pass


def _find(name: str) -> str:
    exe = name + (".exe" if sys.platform == "win32" else "")
    for cand in (ENGINE_ROOT / "bin" / exe, ENGINE_ROOT / "bin" / "ffmpeg" / "bin" / exe):
        if cand.exists():
            return str(cand)
    env = os.environ.get("CLICKMAKER_" + name.upper())
    if env and Path(env).exists():
        return env
    w = shutil.which(name)
    if w:
        return w
    raise FFmpegError(f"{name} not found. Run setup.ps1 or put {exe} in engine\\bin.")


@lru_cache(None)
def ffmpeg_bin() -> str:
    return _find("ffmpeg")


@lru_cache(None)
def ffprobe_bin() -> str:
    return _find("ffprobe")


def run(args: list[str], cwd: str | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout,
                          creationflags=CREATE_NO_WINDOW)


def version() -> str:
    try:
        out = run([ffmpeg_bin(), "-version"], timeout=20).stdout.decode("utf-8", "replace")
        return out.splitlines()[0]
    except Exception as e:  # noqa
        return f"unavailable: {e}"


# ------------------------------------------------------------------ probe
def _rate(s: str | None) -> float:
    if not s or s in ("0/0",):
        return 0.0
    if "/" in s:
        a, b = s.split("/")
        return float(a) / float(b) if float(b) else 0.0
    return float(s)


def probe(path: str) -> dict:
    p = Path(path)
    if not p.exists():
        raise FFmpegError(f"File not found: {path}")
    r = run([ffprobe_bin(), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(p)],
            timeout=120)
    if r.returncode != 0:
        raise FFmpegError("Can't read this file: " + r.stderr.decode("utf-8", "replace")[-400:])
    info = json.loads(r.stdout or b"{}")
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"
              and not s.get("disposition", {}).get("attached_pic")), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v:
        raise FFmpegError("No video stream in this file.")
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = int(v.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) in (90, 270):
        w, h = h, w
    dur = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
    avg = _rate(v.get("avg_frame_rate"))
    real = _rate(v.get("r_frame_rate"))
    fps = avg or real
    return {
        "path": str(p), "size_bytes": p.stat().st_size, "duration_ms": int(dur * 1000),
        "width": w, "height": h, "fps": round(fps, 3),
        "vfr": bool(avg and real and abs(avg - real) > 0.01),
        "vcodec": v.get("codec_name"), "pix_fmt": v.get("pix_fmt"),
        "has_audio": a is not None, "acodec": a.get("codec_name") if a else None,
        "bit_rate": int(info.get("format", {}).get("bit_rate") or 0),
        "is_uhd": max(w, h) >= 3840 or min(w, h) >= 2160,
    }


# ------------------------------------------------------------- encoders
ENCODERS = {
    "amf":   {"h264": "h264_amf", "hevc": "hevc_amf"},
    "nvenc": {"h264": "h264_nvenc", "hevc": "hevc_nvenc"},
    "qsv":   {"h264": "h264_qsv", "hevc": "hevc_qsv"},
    "cpu":   {"h264": "libx264", "hevc": "libx265"},
}


@lru_cache(None)
def _encoder_works(enc: str, size: str = "1280x720") -> bool:
    args = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
            f"color=c=black:s={size}:d=0.2", "-frames:v", "3", "-c:v", enc, "-f", "null", "-"]
    try:
        return run(args, timeout=30).returncode == 0
    except Exception:
        return False


@lru_cache(None)
def available_encoders() -> dict[str, bool]:
    return {fam: _encoder_works(ENCODERS[fam]["h264"]) for fam in ("amf", "nvenc", "qsv", "cpu")}


def pick_encoder(pref: str, codec: str, width: int = 1080, height: int = 1920) -> tuple[str, str]:
    """Best working encoder for this output size. Some GPUs can't do H.264 at 2160x3840
    (AMD VCN H.264 often tops out at 4096x2176), so for big frames we test the real size
    and fall back to HEVC on the same GPU, then to the CPU."""
    av = available_encoders()
    big = max(width, height) > 2304 or min(width, height) > 2176
    size = f"{width}x{height}"
    order = [pref] if pref in ENCODERS and pref != "cpu" else []
    order += ["amf", "nvenc", "qsv", "cpu"] if pref == "auto" else []
    order.append("cpu")
    for fam in order:
        if not av.get(fam):
            continue
        if fam == "cpu":
            return fam, ENCODERS["cpu"][codec]
        for c in ([codec, "hevc"] if codec == "h264" else [codec]):
            enc = ENCODERS[fam][c]
            if _encoder_works(enc, size if big else "1280x720"):
                return fam, enc
    return "cpu", ENCODERS["cpu"].get(codec, "libx264")


def video_codec_args(family: str, enc: str, height: int, fast: bool = False) -> list[str]:
    """Quality-oriented settings per encoder. Bitrates sized for social uploads."""
    uhd = height >= 2000
    hevc = "hevc" in enc or "265" in enc
    if fast:
        br, maxr = ("4M", "6M")
    elif uhd:
        br, maxr = ("30M", "40M") if hevc else ("45M", "60M")
    else:
        br, maxr = ("10M", "14M") if hevc else ("14M", "20M")
    bufsize = maxr
    if family == "cpu":
        if hevc:
            return ["-c:v", enc, "-preset", "ultrafast" if fast else "medium",
                    "-crf", "30" if fast else "20", "-tag:v", "hvc1", "-pix_fmt", "yuv420p"]
        a = ["-c:v", enc, "-preset", "ultrafast" if fast else "medium", "-crf", "28" if fast else "18",
             "-pix_fmt", "yuv420p", "-profile:v", "high"]
        if uhd:
            a += ["-level:v", "5.2"]
        return a
    if family == "amf":
        a = ["-c:v", enc, "-quality", "speed" if fast else "quality", "-rc", "vbr_peak",
             "-b:v", br, "-maxrate", maxr, "-bufsize", bufsize, "-pix_fmt", "yuv420p"]
    elif family == "nvenc":
        a = ["-c:v", enc, "-preset", "p2" if fast else "p6", "-rc", "vbr", "-b:v", br,
             "-maxrate", maxr, "-bufsize", bufsize, "-pix_fmt", "yuv420p"]
    else:  # qsv
        a = ["-c:v", enc, "-preset", "veryfast" if fast else "slow", "-b:v", br,
             "-maxrate", maxr, "-bufsize", bufsize, "-pix_fmt", "nv12"]
    if hevc:
        a += ["-tag:v", "hvc1"]
    elif uhd:
        a += ["-profile:v", "high"]
    return a


# ------------------------------------------------------------- execution
_TIME_RE = re.compile(r"out_time_us=(\d+)")


def run_with_progress(args: list[str], total_ms: int, on_progress: Callable[[float], None] | None = None,
                      cancel: threading.Event | None = None, cwd: str | None = None) -> None:
    """Run ffmpeg with -progress pipe:1 and report 0..1. Kills the process on cancel."""
    full = [args[0], "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", *args[1:]]
    proc = subprocess.Popen(full, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=CREATE_NO_WINDOW)
    err_tail: list[str] = []

    def _drain():
        for line in proc.stderr:  # type: ignore
            err_tail.append(line.decode("utf-8", "replace"))
            if len(err_tail) > 60:
                del err_tail[:20]

    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    try:
        for raw in proc.stdout:  # type: ignore
            if cancel is not None and cancel.is_set():
                proc.kill()
                raise Cancelled()
            m = _TIME_RE.search(raw.decode("ascii", "ignore"))
            if m and on_progress and total_ms > 0:
                on_progress(min(1.0, int(m.group(1)) / 1000.0 / total_ms))
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
    t.join(timeout=2)
    if cancel is not None and cancel.is_set():
        raise Cancelled()
    if proc.returncode != 0:
        raise FFmpegError("FFmpeg failed:\n" + "".join(err_tail)[-1500:])


def extract_audio(src: str, dst: Path, duration_ms: int, on_progress=None, cancel=None) -> Path:
    """16 kHz mono FLAC: small enough for 10 h sources, lossless for ASR."""
    run_with_progress([ffmpeg_bin(), "-i", src, "-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                       "-c:a", "flac", str(dst)], duration_ms, on_progress, cancel)
    return dst


def audio_energy(audio: Path, duration_ms: int, hop_s: float = 0.5) -> list[float]:
    """RMS loudness per hop, used for silence cuts and excitement scoring. Streams PCM, low memory."""
    import numpy as np
    sr = 8000
    hop = int(sr * hop_s)
    proc = subprocess.Popen([ffmpeg_bin(), "-v", "error", "-i", str(audio), "-f", "s16le", "-ac", "1",
                             "-ar", str(sr), "-"], stdout=subprocess.PIPE, creationflags=CREATE_NO_WINDOW)
    out: list[float] = []
    buf = b""
    while True:
        chunk = proc.stdout.read(hop * 2 * 200)  # type: ignore
        if not chunk:
            break
        buf += chunk
        n = len(buf) // (hop * 2)
        if n:
            arr = np.frombuffer(buf[: n * hop * 2], dtype=np.int16).astype(np.float32).reshape(n, hop)
            rms = np.sqrt((arr ** 2).mean(axis=1)) / 32768.0
            out.extend(rms.tolist())
            buf = buf[n * hop * 2:]
    proc.wait()
    return out


def thumbnail(src: str, at_s: float, dst: Path, width: int = 480) -> Path:
    run([ffmpeg_bin(), "-y", "-ss", f"{max(0, at_s):.3f}", "-i", src, "-frames:v", "1",
         "-vf", f"scale={width}:-2", "-q:v", "4", str(dst)], timeout=120)
    return dst

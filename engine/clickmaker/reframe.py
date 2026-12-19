"""Subject tracking for auto-reframe. Faces are found on small frames (cheap even for 4K/10 h
sources), then turned into a smooth camera path or a two-speaker split."""
from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import numpy as np

from . import config, ffmpeg

SAMPLE_FPS = 3
ANALYSIS_W = 640

_tls = threading.local()  # OpenCV detectors aren't safe to share: clips are tracked on several threads


def _detector(w: int, h: int):
    import cv2
    _detectors = _tls.__dict__.setdefault("detectors", {})
    yunet = config.DATA_DIR / "models" / "face_detection_yunet_2023mar.onnx"
    if not yunet.exists():  # the installer ships a copy next to the engine
        yunet = Path(__file__).resolve().parent.parent / "models" / yunet.name
    if yunet.exists() and hasattr(cv2, "FaceDetectorYN"):
        key = ("yunet", w, h)
        if key not in _detectors:
            _detectors[key] = cv2.FaceDetectorYN.create(str(yunet), "", (w, h), 0.7, 0.3, 50)
        return "yunet", _detectors[key]
    if "haar" not in _detectors:
        base = Path(getattr(getattr(cv2, "data", None), "haarcascades", "") or ".")
        front = cv2.CascadeClassifier(str(base / "haarcascade_frontalface_default.xml"))
        prof = cv2.CascadeClassifier(str(base / "haarcascade_profileface.xml"))
        _detectors["haar"] = None if front.empty() else (front, prof)
    if _detectors["haar"] is None:
        return "none", None
    return "haar", _detectors["haar"]


def _faces(frame_bgr: np.ndarray) -> list[tuple[float, float, float, float]]:
    import cv2
    h, w = frame_bgr.shape[:2]
    kind, det = _detector(w, h)
    boxes = []
    if kind == "none":
        return []
    if kind == "yunet":
        _, res = det.detect(frame_bgr)
        if res is not None:
            for r in res:
                boxes.append((float(r[0]), float(r[1]), float(r[2]), float(r[3])))
    else:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        gray = cv2.equalizeHist(gray)
        front, prof = det
        ms = max(18, h // 22)
        for (x, y, bw, bh) in front.detectMultiScale(gray, 1.1, 4, minSize=(ms, ms)):
            boxes.append((x, y, bw, bh))
        if not boxes and not prof.empty():
            for (x, y, bw, bh) in prof.detectMultiScale(gray, 1.15, 5, minSize=(ms, ms)):
                boxes.append((x, y, bw, bh))
            flipped = cv2.flip(gray, 1)
            for (x, y, bw, bh) in prof.detectMultiScale(flipped, 1.15, 5, minSize=(ms, ms)):
                boxes.append((w - x - bw, y, bw, bh))
    # normalised centre + size, drop tiny/duplicate boxes
    out = []
    for x, y, bw, bh in sorted(boxes, key=lambda b: -b[2] * b[3]):
        c = ((x + bw / 2) / w, (y + bh / 2) / h, bw / w, bh / h)
        if all(abs(c[0] - o[0]) > 0.06 or abs(c[1] - o[1]) > 0.06 for o in out):
            out.append(c)
    return out[:4]


def analyse(src: str, ranges: list[list[int]], src_w: int, src_h: int, cancel=None) -> list[dict]:
    """Return samples [{t: clip-time ms, faces:[(cx,cy,w,h)...]}] along the clip timeline."""
    aw = ANALYSIS_W if src_w >= src_h else int(ANALYSIS_W * src_w / src_h) // 2 * 2
    ah = int(round(aw * src_h / src_w / 2)) * 2
    frame_bytes = aw * ah * 3
    samples: list[dict] = []
    offset = 0
    for s, e in ranges:
        dur = (e - s) / 1000
        args = [ffmpeg.ffmpeg_bin(), "-v", "error", "-ss", f"{s / 1000:.3f}", "-i", src, "-t", f"{dur:.3f}",
                "-vf", f"fps={SAMPLE_FPS},scale={aw}:{ah}:flags=fast_bilinear", "-an", "-sn",
                "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
        proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=ffmpeg.CREATE_NO_WINDOW)
        k = 0
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise ffmpeg.Cancelled()
                buf = proc.stdout.read(frame_bytes)  # type: ignore
                if len(buf) < frame_bytes:
                    break
                frame = np.frombuffer(buf, np.uint8).reshape(ah, aw, 3)
                samples.append({"t": int(offset + k * 1000 / SAMPLE_FPS), "faces": _faces(frame)})
                k += 1
        finally:
            proc.kill()
        offset += e - s
    return samples


def choose_layout(samples: list[dict], requested: str, aspect: str) -> str:
    if requested in ("fill", "fit", "split"):
        return "fit" if (requested == "split" and aspect == "16:9") else requested
    if not samples:
        return "fit"
    none = sum(1 for s in samples if not s["faces"]) / len(samples)
    two = sum(1 for s in samples if len(s["faces"]) >= 2 and
              abs(s["faces"][0][0] - s["faces"][1][0]) > 0.28) / len(samples)
    if aspect == "9:16" and two > 0.45:
        return "split"
    if none > 0.65:
        return "fit"
    return "fill"


def camera_path(samples: list[dict], duration_ms: int, step_ms: int = 100) -> list[tuple[int, float, float]]:
    """Smoothed (t, cx, cy) for the fill crop. Sticks to one subject, ignores jitter, eases moves."""
    if not samples:
        return [(0, 0.5, 0.45)]
    xs, ys, ts = [], [], []
    cur = None
    challenger_since = None
    for s in samples:
        faces = s["faces"]
        if not faces:
            xs.append(np.nan); ys.append(np.nan); ts.append(s["t"])
            continue
        best = faces[0]
        if cur is None:
            cur = best
        else:
            near = min(faces, key=lambda f: abs(f[0] - cur[0]) + abs(f[1] - cur[1]))
            if abs(near[0] - cur[0]) < 0.12:
                if best is not near and best[2] > near[2] * 1.4:
                    challenger_since = challenger_since if challenger_since is not None else s["t"]
                    if s["t"] - challenger_since > 1500:
                        near, challenger_since = best, None
                else:
                    challenger_since = None
                cur = near
            else:
                cur = best
        xs.append(cur[0]); ys.append(cur[1] - cur[3] * 0.15); ts.append(s["t"])
    x = np.array(xs, float); y = np.array(ys, float); t = np.array(ts, float)
    ok = ~np.isnan(x)
    if not ok.any():
        return [(0, 0.5, 0.45)]
    x = np.interp(t, t[ok], x[ok]); y = np.interp(t, t[ok], y[ok])
    grid = np.arange(0, max(duration_ms, step_ms), step_ms, dtype=float)
    gx = np.interp(grid, t, x); gy = np.interp(grid, t, y)
    # dead-zone + critically damped follow: still when the subject sways, smooth when they move
    px, py = gx[0], gy[0]
    vx = vy = 0.0
    out = []
    dt = step_ms / 1000
    for i, tt in enumerate(grid):
        tx, ty = gx[i], gy[i]
        if abs(tx - px) < 0.04:
            tx = px
        if abs(ty - py) < 0.05:
            ty = py
        k = 6.0
        ax = k * k * (tx - px) - 2 * k * vx
        ay = k * k * (ty - py) - 2 * k * vy
        vx += ax * dt; vy += ay * dt
        px += vx * dt; py += vy * dt
        out.append((int(tt), float(px), float(py)))
    return out


def split_positions(samples: list[dict]) -> tuple[tuple[float, float], tuple[float, float]]:
    pts = [f for s in samples for f in s["faces"][:2]]
    if len(pts) < 2:
        return (0.3, 0.45), (0.7, 0.45)
    xs = np.array([p[0] for p in pts]); ysa = np.array([p[1] for p in pts])
    c1, c2 = np.percentile(xs, 20), np.percentile(xs, 80)
    for _ in range(10):  # 1-D k-means with k=2
        m = np.abs(xs - c1) < np.abs(xs - c2)
        if m.all() or (~m).all():
            break
        c1, c2 = xs[m].mean(), xs[~m].mean()
    m = np.abs(xs - c1) < np.abs(xs - c2)
    y1 = float(np.median(ysa[m])) if m.any() else 0.45
    y2 = float(np.median(ysa[~m])) if (~m).any() else 0.45
    a, b = (float(c1), y1), (float(c2), y2)
    return (a, b) if a[0] <= b[0] else (b, a)

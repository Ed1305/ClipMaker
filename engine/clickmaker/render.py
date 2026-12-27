"""Turns a clip (source ranges + layout + captions + brand) into an MP4 with one FFmpeg run."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from . import captions, config, ffmpeg, reframe

ASPECTS = {"9:16": (1080, 1920), "1:1": (1080, 1080), "16:9": (1920, 1080)}


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def output_size(aspect: str, quality: str, src_w: int, src_h: int, layout: str) -> tuple[int, int]:
    bw, bh = ASPECTS.get(aspect, ASPECTS["9:16"])
    if quality == "preview":
        return _even(bw / 2), _even(bh / 2)
    if quality == "uhd":
        return bw * 2, bh * 2
    if quality == "native":
        ta = bw / bh
        if layout == "fit":
            w = min(src_w, src_h * ta) if src_w / src_h < ta else src_w
            w = max(bw, min(w, bw * 2))
            return _even(w), _even(w / ta)
        cw = src_h * ta if src_w / src_h > ta else src_w
        cw = max(bw, min(cw, bw * 2))
        return _even(cw), _even(cw / ta)
    return bw, bh


def _sharpen(upscale: float, fast: bool) -> str:
    """A light unsharp mask after enlarging a crop (a 16:9 1080p video cropped vertical is ~608 px wide,
    so it's enlarged about 1.8x to fill 1080x1920): takes the soft, smeared look off without halos."""
    if fast or upscale < 1.15:
        return ""
    amt = 0.45 if upscale < 2.2 else 0.6
    return f",unsharp=5:5:{amt}:5:5:0"


def _rel(p: Path) -> str:
    """Path relative to DATA_DIR with forward slashes: no drive colon to escape in filter args."""
    return os.path.relpath(p, config.DATA_DIR).replace("\\", "/")


def render(*, src: str, src_w: int, src_h: int, src_fps: float, has_audio: bool,
           ranges: list[list[int]], words: list, samples: list[dict], layout_req: str, aspect: str,
           brand: dict, toggles: dict, hook_text: str, quality: str, out_path: Path, work_dir: Path,
           settings: dict, cancel: threading.Event | None = None, on_progress=None,
           crop_override: dict | None = None) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    total_ms = sum(e - s for s, e in ranges)
    if total_ms <= 0:
        raise ValueError("Clip has no duration")
    layout = reframe.choose_layout(samples, layout_req, aspect) if toggles.get("reframe", True) else "fit"
    if layout_req in ("fill", "fit", "split"):
        layout = reframe.choose_layout(samples, layout_req, aspect)
    tw, th = output_size(aspect, quality, src_w, src_h, layout)
    fps = min(60.0, round(src_fps)) if src_fps and src_fps > 1 else 30.0
    fast = quality == "preview"

    # Open the source once, covering first cut to last, and trim the cuts out of that one
    # decode. One input per cut made FFmpeg hold a decoder and frame pool per cut, which
    # ran to several GB of RAM on 4K clips with many filler/silence cuts.
    n = len(ranges)
    win_s = min(s for s, _ in ranges)
    win_e = max(e for _, e in ranges)
    args: list[str] = [ffmpeg.ffmpeg_bin(), "-ss", f"{win_s / 1000:.3f}", "-t", f"{(win_e - win_s) / 1000:.3f}", "-i", src]
    idx = 1
    logo_idx = music_idx = None
    logo = brand.get("logo") or {}
    if logo.get("path") and Path(logo["path"]).exists():
        args += ["-i", logo["path"]]
        logo_idx, idx = idx, idx + 1
    music = brand.get("music") or {}
    if toggles.get("music") and music.get("path") and Path(music["path"]).exists():
        args += ["-stream_loop", "-1", "-i", music["path"]]
        music_idx, idx = idx, idx + 1

    fg: list[str] = []
    fg.append(f"[0:v]setpts=PTS-STARTPTS,fps={fps:g},format=yuv420p,setsar=1,split={n}"
              + "".join(f"[sv{i}]" for i in range(n)))
    if has_audio:
        fg.append("[0:a]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,asplit="
                  f"{n}" + "".join(f"[sa{i}]" for i in range(n)))
    for i, (s, e) in enumerate(ranges):
        a, b = (s - win_s) / 1000, (e - win_s) / 1000
        fg.append(f"[sv{i}]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[v{i}]")
        if has_audio:
            fg.append(f"[sa{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS[a{i}]")
        else:
            fg.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{(e - s) / 1000:.3f}[a{i}]")
    fg.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac]")

    ta = tw / th
    if layout == "fill":
        if src_w / src_h > ta:
            cw, ch = _even(src_h * ta), _even(src_h)
        else:
            cw, ch = _even(src_w), _even(src_w / ta)
        cw, ch = min(cw, src_w - src_w % 2), min(ch, src_h - src_h % 2)
        path = reframe.camera_path(samples, total_ms) if toggles.get("reframe", True) else [(0, 0.5, 0.45)]
        if crop_override and crop_override.get("cx") is not None:
            path = [(0, float(crop_override["cx"]), float(crop_override.get("cy", 0.45)))]

        def xy(cx, cy):
            x = min(max(0, cx * src_w - cw / 2), src_w - cw)
            y = min(max(0, cy * src_h - ch * 0.38), src_h - ch)
            return int(x) // 2 * 2, int(y) // 2 * 2

        x0, y0 = xy(path[0][1], path[0][2])
        lines, last = [], None
        for t, cx, cy in path:
            p = xy(cx, cy)
            if p != last:
                lines.append(f"{t / 1000:.2f} crop@cm x {p[0]}, crop@cm y {p[1]};")
                last = p
        cmd_file = work_dir / f"crop_{quality}.cmd"
        cmd_file.write_text("\n".join(lines) + "\n", "utf-8")
        fg.append(f"[vc]sendcmd=f='{_rel(cmd_file)}',crop@cm=w={cw}:h={ch}:x={x0}:y={y0},"
                  f"scale={tw}:{th}:flags=lanczos{_sharpen(tw / cw, fast)},setsar=1[vl]")
    elif layout == "split":
        (ax, ay), (bx, by) = reframe.split_positions(samples)
        hh = _even(th / 2)
        ar = tw / hh
        ch = _even(min(src_h * 0.8, src_w / ar))
        cw = _even(ch * ar)

        def box(cx, cy):
            x = min(max(0, cx * src_w - cw / 2), src_w - cw)
            y = min(max(0, cy * src_h - ch * 0.4), src_h - ch)
            return int(x) // 2 * 2, int(y) // 2 * 2

        (x1, y1), (x2, y2) = box(ax, ay), box(bx, by)
        sh = _sharpen(tw / cw, fast)
        fg.append(f"[vc]split[st][sb];[st]crop={cw}:{ch}:{x1}:{y1},scale={tw}:{hh}:flags=lanczos{sh}[tt];"
                  f"[sb]crop={cw}:{ch}:{x2}:{y2},scale={tw}:{th - hh}:flags=lanczos{sh}[bb];"
                  f"[tt][bb]vstack,setsar=1[vl]")
    else:  # fit: sharp video centred on a blurred fill of itself (blur done at quarter size)
        qw, qh = _even(tw / 4), _even(th / 4)
        fg.append(f"[vc]split[fb][ff];[fb]scale={qw}:{qh}:force_original_aspect_ratio=increase,"
                  f"crop={qw}:{qh},boxblur=12:2,eq=brightness=-0.06,scale={tw}:{th}[bg];"
                  f"[ff]scale={tw}:{th}:force_original_aspect_ratio=decrease:flags=lanczos[fgv];"
                  f"[bg][fgv]overlay=(W-w)/2:(H-h)/2,setsar=1[vl]")

    vlast = "vl"
    # No subtitles are burned into clips (v1.0.5): the words are still used to pick the moments and for the
    # optional .srt file next to an export, never drawn on the video. The hook banner is a title, not subtitles.
    word_list: list = []
    cap_on = False
    hook_on = toggles.get("hook", True) and brand["hook"].get("enabled", True)
    if hook_on and hook_text:
        ass = work_dir / f"captions_{quality}.ass"
        ass.write_text(captions.build_ass(word_list, total_ms, tw, th, brand, hook_text, cap_on, hook_on), "utf-8")
        fonts = config.DATA_DIR / "fonts"
        fg.append(f"[{vlast}]ass=filename='{_rel(ass)}':fontsdir='{_rel(fonts)}'[vs]")
        vlast = "vs"
    if logo_idx is not None:
        lw = _even(tw * float(logo.get("scale", 0.16)))
        m = int(tw * 0.04)
        pos = {"top-left": (f"{m}", f"{m}"), "top-right": (f"W-w-{m}", f"{m}"),
               "bottom-left": (f"{m}", f"H-h-{m}"), "bottom-right": (f"W-w-{m}", f"H-h-{m}")}
        px, py = pos.get(logo.get("position", "top-right"), pos["top-right"])
        fg.append(f"[{logo_idx}:v]scale={lw}:-1,format=rgba,colorchannelmixer=aa={float(logo.get('opacity', 0.9)):.2f}[lg];"
                  f"[{vlast}][lg]overlay={px}:{py}:format=auto[vo]")
        vlast = "vo"
    fg.append(f"[{vlast}]format=yuv420p[vout]")

    alast = "ac"
    if music_idx is not None:
        fg.append(f"[{music_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={float(music.get('volume', 0.12)):.3f}[mu];"
                  f"[ac][mu]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[am]")
        alast = "am"
    if settings.get("loudnorm", True) and not fast:
        fg.append(f"[{alast}]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    else:
        fg.append(f"[{alast}]anull[aout]")

    codec = settings.get("codec", "h264")
    fam, enc = ffmpeg.pick_encoder(settings.get("encoder", "auto"), codec, tw, th)
    tail = ["-filter_complex", ";".join(fg), "-map", "[vout]", "-map", "[aout]",
            "-c:a", "aac", "-b:a", "128k" if fast else "192k", "-ar", "48000",
            "-movflags", "+faststart", "-t", f"{total_ms / 1000:.3f}"]
    tmp_out = out_path.with_name(out_path.stem + ".part" + out_path.suffix)

    def attempt(family, encoder):
        a = args + tail + ffmpeg.video_codec_args(family, encoder, th if th > tw else tw, fast) + [str(tmp_out)]
        ffmpeg.run_with_progress(a, total_ms, on_progress, cancel, cwd=str(config.DATA_DIR))

    used = enc
    try:
        attempt(fam, enc)
    except ffmpeg.FFmpegError:
        if fam == "cpu":
            raise
        used = "libx265" if "hevc" in enc else "libx264"
        attempt("cpu", used)  # GPU encoder refused this job: software encode instead
    os.replace(tmp_out, out_path)
    return {"layout": layout, "width": tw, "height": th, "encoder": used, "duration_ms": total_ms}

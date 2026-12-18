"""Animated word-by-word captions and the hook banner as ASS subtitles (burned in by libass)."""
from __future__ import annotations

import re

Word = tuple[int, int, str]


def ass_color(hex_: str, alpha: int = 0) -> str:
    h = (hex_ or "#FFFFFF").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _t(ms: int) -> str:
    ms = max(0, int(ms))
    cs = ms // 10
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _esc(s: str) -> str:
    return s.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def map_words(words: list[Word], ranges: list[list[int]]) -> list[Word]:
    """Source-time words -> clip-time words, dropping anything cut out."""
    out = []
    off = 0
    for s, e in ranges:
        for ws, we, t in words:
            if ws >= s - 30 and we <= e + 60:
                out.append((off + max(0, ws - s), off + min(e - s, we - s), t))
        off += e - s
    return out


def wrap_hook(text: str, max_chars: int) -> str:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > max_chars and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return "\\N".join(lines[:3])


def build_ass(clip_words: list[Word], total_ms: int, w: int, h: int, brand: dict,
              hook_text: str = "", captions_on: bool = True, hook_on: bool = True) -> str:
    cap = brand["caption"]
    hk = brand["hook"]
    scale = w / 1080
    size = int(cap.get("size", 78) * scale)
    outline = max(0, cap.get("outline", 6)) * scale
    shadow = max(0, cap.get("shadow", 2)) * scale
    font = cap.get("font", "Arial Black")
    styles = [
        f"Style: Cap,{font},{size},{ass_color(cap.get('color'))},{ass_color(cap.get('highlight'))},"
        f"{ass_color(cap.get('outline_color'))},&H64000000,-1,0,0,0,100,100,0,0,1,{outline:.1f},{shadow:.1f},5,40,40,40,1",
        f"Style: Hook,{hk.get('font', font)},{int(hk.get('size', 64) * scale)},{ass_color(hk.get('text_color'))},"
        f"{ass_color(hk.get('text_color'))},{ass_color(hk.get('bg'))},{ass_color(hk.get('bg'))},-1,0,0,0,100,100,0,0,3,"
        f"{int(18 * scale)},0,8,60,60,{int(h * 0.12)},1",
    ]
    ev: list[str] = []
    y = int(h * float(cap.get("position", 0.7)))
    x = w // 2
    hi = ass_color(cap.get("highlight"))
    base = ass_color(cap.get("color"))
    upper = cap.get("uppercase", True)
    per = max(1, int(cap.get("words_per_line", 3)))
    mode = cap.get("highlight_mode", "word")

    if captions_on and clip_words:
        groups: list[list[Word]] = []
        cur: list[Word] = []
        for wd in clip_words:
            if cur and (len(cur) >= per or wd[0] - cur[-1][1] > 450 or cur[-1][2][-1:] in ".?!,"):
                groups.append(cur)
                cur = []
            cur.append(wd)
        if cur:
            groups.append(cur)
        for gi, g in enumerate(groups):
            g_end = g[-1][1] + 120
            if gi + 1 < len(groups):
                g_end = min(groups[gi + 1][0][0], g[-1][1] + 600)
            toks = [re.sub(r"\s+", " ", t[2]) for t in g]
            if upper:
                toks = [t.upper() for t in toks]
            if mode != "word":
                ev.append(f"Dialogue: 0,{_t(g[0][0])},{_t(g_end)},Cap,,0,0,0,,{{\\pos({x},{y})}}"
                          + _esc(" ".join(toks)))
                continue
            for k, wd in enumerate(g):
                st = wd[0] if k else g[0][0]
                en = g[k + 1][0] if k + 1 < len(g) else g_end
                if en <= st:
                    continue
                parts = []
                for j, tok in enumerate(toks):
                    if j == k:
                        parts.append(f"{{\\c{hi}\\fscx108\\fscy108}}{_esc(tok)}{{\\c{base}\\fscx100\\fscy100}}")
                    else:
                        parts.append(_esc(tok))
                pop = "\\t(0,80,\\fscx104\\fscy104)\\t(80,160,\\fscx100\\fscy100)" if k == 0 else ""
                ev.append(f"Dialogue: 0,{_t(st)},{_t(en)},Cap,,0,0,0,,{{\\pos({x},{y}){pop}}}" + " ".join(parts))

    if hook_on and hook_text.strip():
        secs = float(hk.get("seconds", 3.0))
        txt = wrap_hook(_esc(hook_text.strip()), 20 if w < h else 34)
        ev.append(f"Dialogue: 1,{_t(0)},{_t(min(total_ms, secs * 1000))},Hook,,0,0,0,,"
                  f"{{\\fad(120,180)}}{txt}")

    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        *styles, "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *ev, ""])


def build_srt(clip_words: list[Word], per_line: int = 7) -> str:
    out, cur, n = [], [], 1

    def flush():
        nonlocal n
        if cur:
            out.append(f"{n}\n{_srt_t(cur[0][0])} --> {_srt_t(cur[-1][1])}\n{' '.join(c[2] for c in cur)}\n")
            n += 1

    for wd in clip_words:
        if cur and (len(cur) >= per_line or wd[0] - cur[-1][1] > 700 or cur[-1][2][-1:] in ".?!"):
            flush()
            cur = []
        cur.append(wd)
    flush()
    return "\n".join(out)


def _srt_t(ms: int) -> str:
    ms = max(0, int(ms))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

"""Premiere Pro / DaVinci Resolve hand-off (FCP 7 XML referencing the original file)."""
from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape


def _url(p: str) -> str:
    p = str(Path(p).resolve()).replace("\\", "/")
    if not p.startswith("/"):
        p = "/" + p
    return "file://localhost" + p.replace(" ", "%20")


def fcp7_xml(name: str, src: str, src_w: int, src_h: int, fps: float, ranges: list[list[int]],
             duration_ms: int) -> str:
    tb = int(round(fps)) if fps else 30
    ntsc = "TRUE" if fps and abs(fps - round(fps)) > 0.01 else "FALSE"
    f = lambda ms: int(round(ms / 1000 * (fps or tb)))  # noqa
    total = sum(f(e) - f(s) for s, e in ranges)
    src_frames = f(duration_ms)
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    file_def = (f'<file id="src1"><name>{escape(Path(src).name)}</name><pathurl>{escape(_url(src))}</pathurl>'
                f"{rate}<duration>{src_frames}</duration><media><video><samplecharacteristics>"
                f"<width>{src_w}</width><height>{src_h}</height></samplecharacteristics></video>"
                f"<audio><channelcount>2</channelcount></audio></media></file>")
    v_items, a_items, pos = [], [], 0
    for i, (s, e) in enumerate(ranges):
        fi, fo = f(s), f(e)
        ln = fo - fi
        fref = file_def if i == 0 else '<file id="src1"/>'
        common = (f"<name>{escape(Path(src).name)}</name><duration>{src_frames}</duration>{rate}"
                  f"<start>{pos}</start><end>{pos + ln}</end><in>{fi}</in><out>{fo}</out>")
        v_items.append(f'<clipitem id="v{i}">{common}{fref}</clipitem>')
        a_items.append(f'<clipitem id="a{i}">{common}<file id="src1"/><sourcetrack><mediatype>audio</mediatype>'
                       f"<trackindex>1</trackindex></sourcetrack></clipitem>")
        pos += ln
    return (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5"><sequence id="seq1">'
            f"<name>{escape(name)}</name><duration>{total}</duration>{rate}<media>"
            f"<video><format><samplecharacteristics>{rate}<width>1080</width><height>1920</height>"
            f"</samplecharacteristics></format><track>{''.join(v_items)}</track></video>"
            f"<audio><track>{''.join(a_items)}</track></audio></media></sequence></xmeml>\n")


def safe_name(s: str, maxlen: int = 60) -> str:
    keep = "".join(c if c.isalnum() or c in " -_." else " " for c in s)
    keep = " ".join(keep.split())[:maxlen].strip(" .")
    return keep or "clip"

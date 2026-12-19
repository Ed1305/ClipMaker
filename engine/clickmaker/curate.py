"""Finding the clips: AI (Claude/OpenAI/Ollama) over the transcript, with an offline heuristic
that always works. Both return the same clip dicts."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable

from . import llm

Word = tuple[int, int, str]

LENGTH_BOUNDS = {  # seconds (min, max, ideal)
    "auto": (18, 120, 50), "<30s": (12, 32, 24), "30-60s": (28, 62, 45),
    "60-90s": (55, 95, 75), "90s-3m": (85, 185, 120),
}

STOP = set("""a an the and or but if then so to of in on at by for with from as is are was were be been being
i me my we our you your he him his she her it its they them their this that these those there here what which who
whom whose do does did doing have has had having not no yes just very really also too can could would should will
shall may might must about into over under again further once all any both each few more most other some such only
own same than up down out off am um uh like yeah okay ok gonna wanna got get gets going go know think mean right well
oh because when where why how one two every single times thing things people something anything little lot kind sort maybe still even much many back make made said says say thats it's i'm don't""".split())
FILLERS = {"um", "uh", "erm", "uhm", "hmm", "mm", "ah", "eh"}
CONNECTORS = {"and", "but", "so", "or", "because", "which", "that", "then", "also"}
HOOK_OPENERS = ("you", "why", "how", "what", "if you", "the secret", "never", "stop", "here's", "here is",
                "this is", "nobody", "most people", "the truth", "i never", "listen", "imagine", "the reason",
                "the biggest", "don't", "do not", "let me tell")
EMOTION = set("""amazing incredible love hate crazy insane best worst never always secret truth powerful
important mistake fail failed failure success win lost money free shocking unbelievable faith god jesus pray
miracle healed blessed fear afraid happy sad angry beautiful dangerous terrible perfect massive huge""".split())


# --------------------------------------------------------------- helpers
def _clean(t: str) -> str:
    return re.sub(r"[^\w']", "", t.lower())


def sentences(words: list[Word]) -> list[dict]:
    out: list[dict] = []
    cur: list[int] = []
    for i, (s, e, t) in enumerate(words):
        if cur:
            gap = s - words[cur[-1]][1]
            prev = words[cur[-1]][2]
            if gap > 900 or (prev[-1:] in ".?!" and gap > 120) or len(cur) >= 45:
                out.append(_mk_sentence(words, cur))
                cur = []
        cur.append(i)
    if cur:
        out.append(_mk_sentence(words, cur))
    return out


def _mk_sentence(words, idxs):
    return {"w0": idxs[0], "w1": idxs[-1], "start": words[idxs[0]][0], "end": words[idxs[-1]][1],
            "text": " ".join(words[i][2] for i in idxs)}


def target_count(duration_ms: int, wanted: int = 0) -> int:
    if wanted:
        return max(1, wanted)
    mins = duration_ms / 60000
    return int(max(1, min(30, round(mins / 3.5) if mins > 7 else math.ceil(mins / 2.5))))


def _iou(a, b):
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    return inter / union if union else 0


def total_score(sc: dict, has_prompt: bool) -> int:
    base = 0.3 * sc["hook"] + 0.25 * sc["flow"] + 0.3 * sc["value"] + 0.15 * sc["trend"]
    if has_prompt:
        base = 0.6 * base + 0.4 * sc.get("relevance", 0)
    return int(max(0, min(99, round(base))))


def _fit_span(sents, i, j, lo, hi):
    """Grow/shrink sentence span [i..j] to land inside length bounds."""
    j = max(i, min(j, len(sents) - 1))
    while j + 1 < len(sents) and (sents[j]["end"] - sents[i]["start"]) / 1000 < lo:
        j += 1
    while j > i and (sents[j]["end"] - sents[i]["start"]) / 1000 > hi:
        j -= 1
    return i, j


def _keywords(text: str, global_freq: Counter, n: int = 3) -> list[str]:
    toks = [_clean(t) for t in text.split()]
    c = Counter(t for t in toks if len(t) > 3 and t not in STOP and not t.isdigit())
    scored = sorted(c, key=lambda t: c[t] / math.log(2 + global_freq.get(t, 0)), reverse=True)
    return scored[:n]


def _title_from(text: str) -> str:
    t = re.sub(r"\s+", " ", text).strip()
    t = re.split(r"(?<=[.?!])\s", t)[0]
    if len(t) > 70:
        t = t[:70].rsplit(" ", 1)[0] + "…"
    return t[:1].upper() + t[1:]


# ------------------------------------------------------------- heuristic
def heuristic(words: list[Word], duration_ms: int, energy: list[float], prefs: dict) -> list[dict]:
    lo, hi, ideal = LENGTH_BOUNDS.get(prefs.get("clip_length", "auto"), LENGTH_BOUNDS["auto"])
    n_target = target_count(duration_ms, prefs.get("max_clips", 0))
    prompt_terms = {_clean(t) for t in (prefs.get("prompt", "") + " " + " ".join(prefs.get("topic_keywords", []))).split()}
    prompt_terms = {t for t in prompt_terms if t and t not in STOP}
    rng = prefs.get("range") or None

    if len(words) < 20:  # music / gameplay / no speech: pick loudest moments
        return _energy_only(duration_ms, energy, lo, hi, ideal, n_target, rng)

    sents = sentences(words)
    gfreq = Counter(_clean(w[2]) for w in words)
    g_energy = (sum(energy) / len(energy)) if energy else 0.0
    cands = []
    for i, s in enumerate(sents):
        if rng and (s["start"] < rng[0] * 1000 or s["start"] > rng[1] * 1000):
            continue
        first = _clean(s["text"].split()[0]) if s["text"].split() else ""
        if first in CONNECTORS or first in FILLERS:
            continue
        # walk to ideal length
        j = i
        while j + 1 < len(sents) and (sents[j]["end"] - s["start"]) / 1000 < ideal:
            j += 1
        i2, j = _fit_span(sents, i, j, lo, hi)
        start, end = s["start"], sents[j]["end"]
        if rng and end > rng[1] * 1000:
            continue
        dur = (end - start) / 1000
        if dur < lo * 0.8:
            continue
        text = " ".join(x["text"] for x in sents[i:j + 1])
        toks = [_clean(t) for t in text.split()]
        content = [t for t in toks if t and t not in STOP]
        # hook
        st = s["text"].lower()
        hook = 40
        if "?" in s["text"]:
            hook += 20
        if st.startswith(HOOK_OPENERS):
            hook += 22
        if re.search(r"\d", s["text"]):
            hook += 8
        if len(s["text"].split()) <= 16:
            hook += 8
        hook += 8 * sum(1 for t in s["text"].lower().split() if _clean(t) in EMOTION)
        # value
        dens = len(content) / max(1, len(toks))
        value = 35 + 60 * dens + 4 * sum(1 for t in toks if t in EMOTION) + 3 * len(re.findall(r"\d", text))
        if any(k in text.lower() for k in ("the key", "the secret", "here's how", "step", "lesson", "the reason", "because")):
            value += 8
        # flow
        last = sents[j]["text"].strip()
        flow = 50
        if last[-1:] in ".!?":
            flow += 20
        if _clean(last.split()[-1]) not in CONNECTORS:
            flow += 10
        gap_after = (sents[j + 1]["start"] - end) if j + 1 < len(sents) else 1000
        flow += 10 if gap_after > 400 else 0
        flow -= 10 * max(0, sum(1 for t in toks if t in FILLERS) - 2)
        flow -= int(abs(dur - ideal) / max(1, ideal) * 20)
        # trend / energy
        e0, e1 = int(start / 500), int(end / 500)
        seg_e = energy[e0:e1] if energy else []
        ex = ((sum(seg_e) / len(seg_e)) / g_energy) if seg_e and g_energy else 1.0
        trend = 50 + 25 * (ex - 1) + (6 if "?" in text else 0)
        rel = 0
        if prompt_terms:
            hits = sum(1 for t in toks if t in prompt_terms)
            rel = min(100, 30 * hits)
            trend += min(20, 5 * hits)
        sc = {k: int(max(5, min(100, v))) for k, v in
              (("hook", hook), ("flow", flow), ("value", value), ("trend", trend), ("relevance", rel))}
        kws = _keywords(text, gfreq)
        cands.append({
            "ranges": [[start, end]], "title": _title_from(s["text"]),
            "hook_text": _title_from(s["text"]) if len(s["text"]) < 70 else " ".join(kws).title(),
            "description": _title_from(text[:220]),
            "hashtags": ["#" + k for k in kws] + ["#shorts"],
            "scores": sc, "reason": "Picked offline from transcript structure and audio energy.",
            "score": total_score(sc, bool(prompt_terms)),
        })
    if prompt_terms:
        rel = [c for c in cands if c["scores"]["relevance"] > 0]
        cands = rel or cands
    return _pick(cands, n_target)


def _energy_only(duration_ms, energy, lo, hi, ideal, n, rng):
    if not energy:
        energy = [0.0] * max(1, duration_ms // 500)
    win = int(ideal * 2)
    cands = []
    mean = sum(energy) / len(energy) or 1e-6
    for k in range(0, max(1, len(energy) - win), max(1, win // 4)):
        s_ms, e_ms = k * 500, min(duration_ms, (k + win) * 500)
        if rng and (s_ms < rng[0] * 1000 or e_ms > rng[1] * 1000):
            continue
        seg = energy[k:k + win]
        peak = max(seg) / mean if seg else 1
        avg = (sum(seg) / len(seg)) / mean if seg else 1
        v = int(max(5, min(95, 40 + 20 * (avg - 1) + 10 * (peak - 1))))
        sc = {"hook": v, "flow": 60, "value": v, "trend": v, "relevance": 0}
        cands.append({"ranges": [[s_ms, e_ms]], "title": "", "hook_text": "", "description": "",
                      "hashtags": ["#shorts"], "scores": sc, "reason": "Loudest / most energetic stretch.",
                      "score": total_score(sc, False)})
    out = _pick(cands, n)
    for i, c in enumerate(out):
        c["title"] = f"Highlight {i + 1}"
    return out


def _pick(cands: list[dict], n: int) -> list[dict]:
    cands.sort(key=lambda c: c["score"], reverse=True)
    chosen: list[dict] = []
    for c in cands:
        r = c["ranges"][0]
        if all(_iou(r, d["ranges"][0]) < 0.15 and not (r[0] < d["ranges"][0][1] and d["ranges"][0][0] < r[1]
               and min(r[1], d["ranges"][0][1]) - max(r[0], d["ranges"][0][0]) > 4000) for d in chosen):
            chosen.append(c)
        if len(chosen) >= n:
            break
    return chosen


# ------------------------------------------------------------------- AI
SYSTEM = """You are a senior short-form video editor who has cut thousands of viral TikToks, Reels and YouTube Shorts.
You pick moments from long videos that work as standalone shorts: a strong hook in the first 3 seconds,
one clear idea, a satisfying ending, no dangling references to earlier context.
Score each clip 0-100 on:
- hook: does the first sentence stop the scroll?
- flow: does it build and end cleanly as a standalone story?
- value: insight, emotion, humour or usefulness for a viewer who never saw the full video
- trend: fit with what performs on short-form platforms right now
- relevance: match to the user's prompt (100 if there is no prompt)
Be strict: average content should score 50-65. Reply with JSON only."""


def _fmt(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def ai(words: list[Word], duration_ms: int, energy: list[float], prefs: dict, settings: dict,
       language: str, on_progress: Callable[[float, str], None], cancel) -> list[dict]:
    lo, hi, ideal = LENGTH_BOUNDS.get(prefs.get("clip_length", "auto"), LENGTH_BOUNDS["auto"])
    n_target = target_count(duration_ms, prefs.get("max_clips", 0))
    sents = sentences(words)
    rng = prefs.get("range")
    if rng:
        sents = [s for s in sents if s["start"] >= rng[0] * 1000 and s["end"] <= rng[1] * 1000]
    if len(sents) < 3:
        return heuristic(words, duration_ms, energy, prefs)
    prompt = (prefs.get("prompt") or "").strip()
    kws = prefs.get("topic_keywords") or []

    # ~12 minute windows with 1 minute overlap keep each request well inside context limits
    win_ms, ov_ms = 12 * 60_000, 60_000
    windows: list[tuple[int, int]] = []
    i = 0
    while i < len(sents):
        j = i
        while j + 1 < len(sents) and sents[j + 1]["end"] - sents[i]["start"] <= win_ms:
            j += 1
        windows.append((i, j))
        if j >= len(sents) - 1:
            break
        back = j
        while back > i and sents[j]["end"] - sents[back]["start"] < ov_ms:
            back -= 1
        i = max(i + 1, back)
    span_total = sum(sents[b]["end"] - sents[a]["start"] for a, b in windows) or 1
    def read_window(a: int, b: int) -> list[dict]:
        if cancel.is_set():
            from .ffmpeg import Cancelled
            raise Cancelled()
        frac = (sents[b]["end"] - sents[a]["start"]) / span_total
        k = max(2, math.ceil(n_target * frac * 1.6))
        lines = "\n".join(f"S{x} [{_fmt(sents[x]['start'])}] {sents[x]['text']}" for x in range(a, b + 1))
        user = f"""Video genre: {prefs.get('genre') or 'Auto'}. Transcript language: {language}.
Clip length: between {lo} and {hi} seconds, ideally about {ideal}s.
{('User prompt (only pick moments matching this): ' + prompt) if prompt else 'No prompt: pick the most viral moments.'}
{('Topic keywords to favour: ' + ', '.join(kws)) if kws else ''}
Propose up to {k} clips from the transcript below. Each clip is a contiguous run of sentences S<start>..S<end>.
Start on a sentence that hooks on its own. End on a complete thought.
Write title, hook_text (max 8 words, shown on screen for the first 3s), description (1-2 sentences) and 3-5 hashtags
in the transcript language.
JSON shape:
{{"clips":[{{"start":12,"end":19,"title":"...","hook_text":"...","description":"...","hashtags":["#..."],
"scores":{{"hook":0,"flow":0,"value":0,"trend":0,"relevance":0}},"reason":"one sentence why"}}]}}

TRANSCRIPT:
{lines}"""
        out: list[dict] = []
        try:
            js = llm.complete_json(settings, SYSTEM, user)
        except llm.LLMError as e:
            raise llm.LLMError(f"AI clip selection failed: {e}")
        for c in (js.get("clips") or []) if isinstance(js, dict) else []:
            try:
                s0, s1 = int(c["start"]), int(c["end"])
            except Exception:
                continue
            if not (a <= s0 <= b):
                continue
            s1 = max(s0, min(s1, len(sents) - 1))
            s0, s1 = _fit_span(sents, s0, s1, lo, hi)
            sc = c.get("scores") or {}
            sc = {k2: int(max(0, min(100, float(sc.get(k2, 50) or 0)))) for k2 in
                  ("hook", "flow", "value", "trend", "relevance")}
            if not prompt:
                sc["relevance"] = 0
            tags = [("#" + t.lstrip("#").replace(" ", "")) for t in (c.get("hashtags") or []) if str(t).strip()][:6]
            out.append({
                "ranges": [[sents[s0]["start"], sents[s1]["end"]]],
                "title": str(c.get("title") or _title_from(sents[s0]["text"]))[:120],
                "hook_text": str(c.get("hook_text") or "")[:80],
                "description": str(c.get("description") or "")[:600],
                "hashtags": tags or ["#shorts"], "scores": sc, "reason": str(c.get("reason") or "")[:300],
                "score": total_score(sc, bool(prompt)),
            })
        return out

    # windows are independent requests: send a few at once (Ollama runs one at a time on this PC anyway)
    from concurrent.futures import ThreadPoolExecutor
    workers = 1 if settings.get("ai_provider") == "ollama" else min(3, len(windows))
    on_progress(0.0, f"AI reading {len(windows)} part{'s' if len(windows) != 1 else ''} of the transcript")
    cands: list[dict] = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(read_window, a, b) for a, b in windows]
        try:
            for wi, f in enumerate(futs):
                cands.extend(f.result())
                on_progress((wi + 1) / len(windows), f"AI read part {wi + 1} of {len(windows)}")
        except BaseException:
            for f in futs:
                f.cancel()  # don't send the parts that haven't started yet
            raise
    on_progress(1.0, "Ranking clips")
    if not cands:
        return heuristic(words, duration_ms, energy, prefs)
    return _pick(cands, n_target)


# ------------------------------------------------------------- refine
def snap(ranges: list[list[int]], words: list[Word], duration_ms: int) -> list[list[int]]:
    """Pad onto word edges so the first syllable and last breath aren't clipped."""
    out = []
    starts = [w[0] for w in words]
    import bisect
    for s, e in ranges:
        s2, e2 = max(0, s - 150), min(duration_ms, e + 300)
        if words:
            k = bisect.bisect_left(starts, e)
            if k < len(words) and words[k][0] < e2:  # don't bleed into the next word
                e2 = max(e, words[k][0] - 30)
            k0 = bisect.bisect_right([w[1] for w in words], s) - 1
            if k0 >= 0 and words[k0][1] > s2 and words[k0][1] <= s:
                s2 = min(s, words[k0][1] + 30)
        out.append([int(s2), int(e2)])
    return out


def tighten(ranges: list[list[int]], words: list[Word], fillers: bool, silences: bool,
            max_gap_ms: int = 600) -> list[list[int]]:
    """Split a clip's ranges to drop filler words and long pauses (jump cuts)."""
    if not (fillers or silences) or not words:
        return ranges
    out: list[list[int]] = []
    for s, e in ranges:
        inside = [w for w in words if w[0] >= s - 50 and w[1] <= e + 50]
        if not inside:
            out.append([s, e])
            continue
        keep = [w for w in inside if not (fillers and _clean(w[2]) in FILLERS)]
        if not keep:
            continue
        seg_s = s
        prev_end = keep[0][1]
        cur = [seg_s, prev_end]
        for w in keep[1:]:
            gap = w[0] - prev_end
            dropped_filler = fillers and any(prev_end <= f[0] < w[0] and _clean(f[2]) in FILLERS for f in inside)
            if (silences and gap > max_gap_ms) or dropped_filler:
                cur[1] = prev_end + 120
                out.append(cur)
                cur = [max(cur[1], w[0] - 80), w[1]]
            else:
                cur[1] = w[1]
            prev_end = w[1]
        cur[1] = e
        out.append(cur)
    return [r for r in out if r[1] - r[0] > 200]

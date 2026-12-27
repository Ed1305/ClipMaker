"""Speech to word-timed text: local faster-whisper, OpenAI whisper-1, or a user SRT."""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Callable

from . import config, ffmpeg

Word = tuple[int, int, str]  # start_ms, end_ms, text
_model_cache: dict[tuple, object] = {}
_model_lock = threading.Lock()


class TranscribeError(RuntimeError):
    pass


def transcribe(audio: Path, duration_ms: int, settings: dict, language: str | None,
               on_progress: Callable[[float, str], None], cancel: threading.Event,
               subtitles: str = "spoken") -> tuple[list[Word], str, str]:
    """Returns (words, language of the words, spoken language). With subtitles="en", speech that
    isn't English comes back translated to English by Whisper, so the words are English."""
    mode = settings.get("transcriber", "local")
    if mode == "openai":
        return _openai(audio, duration_ms, settings, language, on_progress, cancel, subtitles)
    return _local(audio, duration_ms, settings, language, on_progress, cancel, subtitles)


# ------------------------------------------------------------------ local
def _load_model(name: str, device: str):
    try:
        from faster_whisper import WhisperModel
    except ImportError as e:
        raise TranscribeError("faster-whisper is not installed. Run setup.ps1 again.") from e
    if device == "auto":
        try:
            import ctranslate2
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    key = (name, device)
    with _model_lock:
        if key not in _model_cache:
            import os
            threads = max(1, (os.cpu_count() or 4) - 1)
            _model_cache.clear()  # keep only one model in RAM
            kw = dict(device=device, compute_type="float16" if device == "cuda" else "int8",
                      cpu_threads=threads, download_root=str(config.DATA_DIR / "models"))
            try:
                # A model that's already on disk loads without asking Hugging Face first: that check could
                # hang processing on a slow or blocked connection even though nothing needs downloading.
                _model_cache[key] = WhisperModel(name, local_files_only=True, **kw)
            except Exception:
                _model_cache.pop(key, None)
            try:
                if key not in _model_cache:
                    _model_cache[key] = WhisperModel(name, **kw)
            except Exception as e:
                msg = str(e)
                if any(k in msg.lower() for k in ("403", "connection", "resolve", "timed out", "huggingface", "offline")):
                    raise TranscribeError(
                        f"Couldn't download the Whisper '{name}' model ({msg[:120]}). Check your internet connection "
                        "and click Retry, or switch Transcription to OpenAI in Settings.") from e
                raise TranscribeError(f"Whisper failed to load: {msg[:300]}") from e
        return _model_cache[key]


def _pcm16k(audio: Path, start_s: float = 0.0, dur_s: float | None = None):
    """16 kHz mono float32 samples, decoded by our FFmpeg. faster-whisper would otherwise decode the file
    itself with PyAV, and a PyAV release that drops an argument it passes (PyAV 19 dropped
    metadata_errors) breaks every transcription. Handing it samples keeps PyAV out of the path."""
    import subprocess
    import numpy as np
    cut = (["-ss", f"{start_s:.3f}"] if start_s > 0 else [])
    span = (["-t", f"{dur_s:.3f}"] if dur_s else [])
    proc = subprocess.run([ffmpeg.ffmpeg_bin(), "-nostdin", "-v", "error", *cut, "-i", str(audio), *span, "-vn",
                           "-f", "s16le", "-ac", "1", "-ar", "16000", "-"], capture_output=True,
                          creationflags=ffmpeg.CREATE_NO_WINDOW)
    if proc.returncode != 0 and not (dur_s and proc.stdout):  # a recording still being written may end mid-frame
        raise TranscribeError("Could not read the audio: " + proc.stderr.decode("utf-8", "replace")[-300:])
    data = proc.stdout[: len(proc.stdout) // 2 * 2]
    return np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0


def detect_spoken(model, pcm, windows: int = 8) -> tuple[str, list[str]]:
    """Whisper's own language detection only listens to the first 30 seconds, which in a church service
    may be a song or an interpreter. Listen to up to `windows` 30 s windows spread over the whole
    recording (skipping quiet ones) and return the most common language plus every language heard."""
    import numpy as np
    sr, win = 16000, 30 * 16000
    n = len(pcm)
    if n <= win:
        starts = [0]
    else:
        k = max(1, min(windows, n // win))
        starts = [int(i * (n - win) / max(1, k - 1)) for i in range(k)] if k > 1 else [(n - win) // 2]
    votes: list[str] = []
    for st in starts:
        chunk = pcm[st:st + win]
        if len(chunk) < sr * 5 or float(np.sqrt(np.mean(chunk ** 2))) < 0.005:
            continue  # silence: nothing to hear
        try:
            lang, prob, _ = model.detect_language(audio=chunk)
        except Exception:
            continue
        if prob >= 0.5:
            votes.append(lang)
    if not votes:
        return "", []
    top = max(set(votes), key=votes.count)
    return top, sorted(set(votes), key=lambda x: -votes.count(x))


def plan_task(subtitles: str, chosen: str | None, heard: list[str]) -> tuple[str, bool]:
    """(task, multilingual) for Whisper. English subtitles translate anything that isn't English;
    when more than one language is heard (preacher + interpreter) each 30 s piece is detected on its own."""
    if subtitles != "en":
        return "transcribe", False
    if chosen and chosen not in ("auto", ""):
        return ("transcribe", False) if chosen == "en" else ("translate", False)
    if heard == ["en"]:
        return "transcribe", False
    return "translate", len(heard) > 1


def whisper_words(model, pcm, settings: dict, *, language: str | None, task: str, multilingual: bool,
                  offset_ms: int = 0, on_segment: Callable[[float], None] | None = None):
    """Run Whisper over 16 kHz samples. Returns (words, info); word times are offset by offset_ms.
    One piece at a time by default; the batched pipeline is faster but lost about a third of the words in
    our CI check (packaging/whisper_check.py --bench), so it's opt-in (settings whisper_batched)."""
    kw = dict(language=language, task=task, word_timestamps=True, vad_filter=True,
              vad_parameters={"min_silence_duration_ms": 500},
              beam_size=int(settings.get("whisper_beam", 5) or 5), multilingual=multilingual)
    segments = info = None
    if settings.get("whisper_batched", False):
        try:
            from faster_whisper import BatchedInferencePipeline
            segments, info = BatchedInferencePipeline(model).transcribe(
                pcm, batch_size=int(settings.get("whisper_batch_size", 8) or 8), **kw)
        except ImportError:
            segments = None  # faster-whisper older than 1.1: no batching
    if segments is None:
        segments, info = model.transcribe(pcm, condition_on_previous_text=False, **kw)
    words: list[Word] = []
    for seg in segments:  # generator: transcription happens while we iterate
        for w in seg.words or []:
            t = w.word.strip()
            if t:
                words.append((offset_ms + int(w.start * 1000), offset_ms + int(w.end * 1000), t))
        if on_segment:
            on_segment(seg.end)
    words.sort(key=lambda w: w[0])
    return words, info


def _local(audio, duration_ms, settings, language, on_progress, cancel, subtitles="spoken"):
    name = settings.get("whisper_model", "small")
    chosen = None if language in (None, "", "auto") else language
    on_progress(0.0, f"Loading Whisper '{name}' (first run downloads it)")
    pcm = _pcm16k(audio)
    model = _load_model(name, settings.get("whisper_device", "auto"))
    heard: list[str] = [chosen] if chosen else []
    if subtitles == "en" and not chosen:
        on_progress(0.0, "Listening for the spoken language")
        top, heard = detect_spoken(model, pcm)
    task, multilingual = plan_task(subtitles, chosen, heard)
    if task == "translate" and name.startswith("distil"):
        # distil-* models only know English and can't translate: use the multilingual 'small' for this one
        name = "small"
        on_progress(0.0, "Loading Whisper 'small' to translate (distil models are English only)")
        model = _load_model(name, settings.get("whisper_device", "auto"))
    spoken = chosen or (heard[0] if heard else "")
    verb = "Translating" if task == "translate" else "Transcribing"
    total = max(1, duration_ms / 1000)

    def seg_done(end_s: float):
        if cancel.is_set():
            raise ffmpeg.Cancelled()
        on_progress(min(0.999, end_s / total), f"{verb} {int(end_s // 60)}:{int(end_s % 60):02d}")

    words, info = whisper_words(model, pcm, settings, language=chosen or (heard[0] if heard and not multilingual else None),
                                task=task, multilingual=multilingual, on_segment=seg_done)
    words.sort(key=lambda w: w[0])
    detected = info.language if info is not None else ""
    spoken = spoken or detected or (language or "en")
    return words, ("en" if task == "translate" else spoken), spoken


# ------------------------------------------------------------------ openai
def _openai(audio, duration_ms, settings, language, on_progress, cancel, subtitles="spoken"):
    import httpx
    key = config.get_secret("openai_api_key")
    if not key:
        raise TranscribeError("OpenAI transcription selected but no OpenAI API key in Settings.")
    # OpenAI's translations endpoint gives English text per segment (no word times); used when English
    # subtitles are wanted and the speech isn't English (or we don't know)
    translate = subtitles == "en" and language not in ("en",)
    work = audio.parent / "asr_chunks"
    work.mkdir(exist_ok=True)
    for old in work.glob("*.mp3"):
        old.unlink()
    # 10-minute mono MP3 chunks stay far under the 25 MB API limit
    r = ffmpeg.run([ffmpeg.ffmpeg_bin(), "-y", "-i", str(audio), "-f", "segment", "-segment_time", "600",
                    "-c:a", "libmp3lame", "-b:a", "48k", str(work / "c%04d.mp3")], timeout=3600)
    if r.returncode != 0:
        raise TranscribeError("Could not split audio for upload.")
    chunks = sorted(work.glob("c*.mp3"))
    words: list[Word] = []
    lang = language if language and language != "auto" else ""
    with httpx.Client(timeout=600) as cli:
        for i, c in enumerate(chunks):
            if cancel.is_set():
                raise ffmpeg.Cancelled()
            on_progress(i / max(1, len(chunks)), f"Uploading chunk {i + 1}/{len(chunks)} to OpenAI")
            if translate:
                url = "https://api.openai.com/v1/audio/translations"
                data = [("model", "whisper-1"), ("response_format", "verbose_json")]
            else:
                url = "https://api.openai.com/v1/audio/transcriptions"
                data = [("model", "whisper-1"), ("response_format", "verbose_json"),
                        ("timestamp_granularities[]", "word")]
                if language and language != "auto":
                    data.append(("language", language))
            for attempt in range(3):
                with open(c, "rb") as fh:
                    resp = cli.post(url, headers={"Authorization": f"Bearer {key}"},
                                    data=data, files={"file": (c.name, fh, "audio/mpeg")})
                if resp.status_code < 500:
                    break
            if resp.status_code != 200:
                raise TranscribeError(f"OpenAI transcription failed ({resp.status_code}): {resp.text[:300]}")
            js = resp.json()
            if not translate:
                lang = js.get("language", lang)
            off = i * 600_000
            if translate:
                for sgm in js.get("segments", []):
                    words.extend(_spread(off + int(sgm["start"] * 1000), off + int(sgm["end"] * 1000),
                                         str(sgm.get("text", ""))))
                continue
            for w in js.get("words", []):
                t = str(w.get("word", "")).strip()
                if t:
                    words.append((off + int(w["start"] * 1000), off + int(w["end"] * 1000), t))
    lang_map = {"english": "en", "french": "fr", "spanish": "es", "portuguese": "pt", "german": "de"}
    spoken = lang_map.get(str(lang).lower(), str(lang)[:5]) or ("" if translate else "en")
    return words, ("en" if translate else spoken), spoken


def _spread(a: int, b: int, text: str) -> list[Word]:
    """Words of a cue spread across its duration, weighted by length (cues have no word times)."""
    toks = re.sub(r"<[^>]+>|\{[^}]+\}", "", text).split()
    if not toks or b <= a:
        return []
    weights = [len(t) + 2 for t in toks]
    tot = sum(weights)
    out: list[Word] = []
    t = float(a)
    for tok, wgt in zip(toks, weights):
        d = (b - a) * wgt / tot
        out.append((int(t), int(t + d), tok))
        t += d
    return out


# ------------------------------------------------------------------ srt
_TS = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def _ms(h, m, s, f):
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(f.ljust(3, "0")[:3])


def parse_srt(path: str) -> list[Word]:
    """Cue text spread across the cue duration, weighted by word length."""
    txt = Path(path).read_text("utf-8-sig", errors="replace")
    words: list[Word] = []
    for block in re.split(r"\r?\n\s*\r?\n", txt):
        lines = [ln for ln in block.strip().splitlines() if ln.strip()]
        for i, ln in enumerate(lines):
            m = _TS.search(ln)
            if not m:
                continue
            a, b = _ms(*m.groups()[:4]), _ms(*m.groups()[4:])
            text = " ".join(lines[i + 1:])
            words.extend(_spread(a, b, text))
            break
    words.sort()
    return words

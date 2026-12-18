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
               on_progress: Callable[[float, str], None], cancel: threading.Event) -> tuple[list[Word], str]:
    mode = settings.get("transcriber", "local")
    if mode == "openai":
        return _openai(audio, duration_ms, settings, language, on_progress, cancel)
    return _local(audio, duration_ms, settings, language, on_progress, cancel)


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
            try:
                _model_cache[key] = WhisperModel(
                    name, device=device, compute_type="float16" if device == "cuda" else "int8",
                    cpu_threads=threads, download_root=str(config.DATA_DIR / "models"))
            except Exception as e:
                msg = str(e)
                if any(k in msg.lower() for k in ("403", "connection", "resolve", "timed out", "huggingface", "offline")):
                    raise TranscribeError(
                        f"Couldn't download the Whisper '{name}' model ({msg[:120]}). Check your internet connection "
                        "and click Retry, or switch Transcription to OpenAI in Settings.") from e
                raise TranscribeError(f"Whisper failed to load: {msg[:300]}") from e
        return _model_cache[key]


def _pcm16k(audio: Path):
    """16 kHz mono float32 samples, decoded by our FFmpeg. faster-whisper would otherwise decode the file
    itself with PyAV, and a PyAV release that drops an argument it passes (PyAV 19 dropped
    metadata_errors) breaks every transcription. Handing it samples keeps PyAV out of the path."""
    import subprocess
    import numpy as np
    proc = subprocess.run([ffmpeg.ffmpeg_bin(), "-nostdin", "-v", "error", "-i", str(audio), "-f", "s16le",
                           "-ac", "1", "-ar", "16000", "-"], capture_output=True, creationflags=ffmpeg.CREATE_NO_WINDOW)
    if proc.returncode != 0:
        raise TranscribeError("Could not read the audio: " + proc.stderr.decode("utf-8", "replace")[-300:])
    return np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def _local(audio, duration_ms, settings, language, on_progress, cancel):
    on_progress(0.0, f"Loading Whisper '{settings.get('whisper_model', 'small')}' (first run downloads it)")
    model = _load_model(settings.get("whisper_model", "small"), settings.get("whisper_device", "auto"))
    segments, info = model.transcribe(
        _pcm16k(audio), language=None if language in (None, "", "auto") else language,
        word_timestamps=True, vad_filter=True, vad_parameters={"min_silence_duration_ms": 500},
        beam_size=5, condition_on_previous_text=False)
    words: list[Word] = []
    total = max(1, duration_ms / 1000)
    for seg in segments:  # generator: transcription happens while we iterate
        if cancel.is_set():
            raise ffmpeg.Cancelled()
        for w in seg.words or []:
            t = w.word.strip()
            if t:
                words.append((int(w.start * 1000), int(w.end * 1000), t))
        on_progress(min(0.999, seg.end / total), f"Transcribing {int(seg.end // 60)}:{int(seg.end % 60):02d}")
    return words, info.language or (language or "en")


# ------------------------------------------------------------------ openai
def _openai(audio, duration_ms, settings, language, on_progress, cancel):
    import httpx
    key = config.get_secret("openai_api_key")
    if not key:
        raise TranscribeError("OpenAI transcription selected but no OpenAI API key in Settings.")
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
    lang = language or "en"
    with httpx.Client(timeout=600) as cli:
        for i, c in enumerate(chunks):
            if cancel.is_set():
                raise ffmpeg.Cancelled()
            on_progress(i / max(1, len(chunks)), f"Uploading chunk {i + 1}/{len(chunks)} to OpenAI")
            data = [("model", "whisper-1"), ("response_format", "verbose_json"),
                    ("timestamp_granularities[]", "word")]
            if language and language != "auto":
                data.append(("language", language))
            for attempt in range(3):
                with open(c, "rb") as fh:
                    resp = cli.post("https://api.openai.com/v1/audio/transcriptions",
                                    headers={"Authorization": f"Bearer {key}"},
                                    data=data, files={"file": (c.name, fh, "audio/mpeg")})
                if resp.status_code < 500:
                    break
            if resp.status_code != 200:
                raise TranscribeError(f"OpenAI transcription failed ({resp.status_code}): {resp.text[:300]}")
            js = resp.json()
            lang = js.get("language", lang)
            off = i * 600_000
            for w in js.get("words", []):
                t = str(w.get("word", "")).strip()
                if t:
                    words.append((off + int(w["start"] * 1000), off + int(w["end"] * 1000), t))
    lang_map = {"english": "en", "french": "fr", "spanish": "es", "portuguese": "pt", "german": "de"}
    return words, lang_map.get(str(lang).lower(), str(lang)[:5])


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
            text = re.sub(r"<[^>]+>|\{[^}]+\}", "", text)
            toks = text.split()
            if not toks or b <= a:
                break
            weights = [len(t) + 2 for t in toks]
            tot = sum(weights)
            t = a
            for tok, wgt in zip(toks, weights):
                d = (b - a) * wgt / tot
                words.append((int(t), int(t + d), tok))
                t += d
            break
    words.sort()
    return words

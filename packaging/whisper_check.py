"""Checks English subtitles and Whisper speed on synthetic speech (runs in CI, needs espeak-ng and internet
for the Whisper model download).

    python packaging/whisper_check.py [engine_dir] [--model small] [--bench]

1. French speech with English subtitles must come back as English words (Whisper's translate task).
2. A French + English mix (preacher and interpreter) must come back as English too.
3. English speech with English subtitles is transcribed, not translated.
4. --bench also times the old way (one piece at a time, beam 5) against the batched way on the same audio.
Exits non-zero if a check fails."""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

FR = ("Mes frères et mes sœurs, aujourd'hui nous allons parler de la foi. La foi, c'est la ferme assurance des choses "
      "qu'on espère. Quand tout semble perdu, Dieu est encore fidèle. Il ne nous abandonne jamais. "
      "Regardez Abraham : il a cru, et cela lui fut imputé à justice. Alors je vous le demande ce matin, "
      "est-ce que vous croyez vraiment ? Ne laissez pas la peur prendre la place de la foi dans votre cœur. "
      "Le Seigneur est bon, et sa miséricorde dure à toujours. Rendons grâce à l'Éternel pour tous ses bienfaits.")
EN = ("My brothers and sisters, today we are going to talk about faith. Faith is the substance of things hoped for. "
      "When everything seems lost, God is still faithful. He never leaves us. Look at Abraham: he believed, "
      "and it was counted to him as righteousness. So I ask you this morning, do you really believe?")
STOP = {"the", "and", "is", "of", "to", "we", "you", "he", "it", "in", "a", "god", "lord", "faith", "his", "for", "us",
        "not", "that", "do", "are", "this", "our", "my", "your", "will", "be", "all"}
FR_STOP = {"le", "la", "les", "et", "est", "de", "des", "nous", "vous", "il", "ne", "pas", "que", "qui", "dans", "foi"}


def tts(text: str, voice: str, out: Path) -> Path:
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        raise SystemExit("espeak-ng is needed for this check")
    subprocess.run([exe, "-v", voice, "-s", "150", "-w", str(out), text], check=True)
    return out


def concat(ff: str, parts: list[Path], out: Path, repeat: int = 1) -> Path:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts * repeat))
    subprocess.run([ff, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-ac", "1", "-ar", "16000",
                    "-c:a", "flac", str(out)], check=True)
    return out


def ratio(words, vocab) -> float:
    toks = [re.sub(r"[^\w']", "", w[2].lower()) for w in words]
    toks = [t for t in toks if t]
    return sum(t in vocab for t in toks) / max(1, len(toks))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    model = sys.argv[sys.argv.index("--model") + 1] if "--model" in sys.argv else "small"
    if model in args:
        args.remove(model)
    engine = Path(args[0] if args else Path(__file__).resolve().parent.parent / "engine").resolve()
    sys.path.insert(0, str(engine))
    from clickmaker import config, ffmpeg, transcribe
    config.set_data_dir(tempfile.mkdtemp(prefix="cm-whisper-"))
    ff = ffmpeg.ffmpeg_bin()
    work = Path(tempfile.mkdtemp(prefix="cm-speech-"))
    fr = tts(FR, "fr", work / "fr.wav")
    en = tts(EN, "en", work / "en.wav")
    fr_audio = concat(ff, [fr], work / "fr.flac")
    en_audio = concat(ff, [en], work / "en.flac")
    mix_audio = concat(ff, [fr, en], work / "mix.flac", repeat=2)
    settings = {**config.DEFAULT_SETTINGS, "whisper_model": model, "whisper_device": "cpu"}
    cancel = threading.Event()
    failed = []

    def run(label, audio, language, subs, **over):
        dur = int(float(subprocess.run([ffmpeg.ffprobe_bin(), "-v", "error", "-show_entries", "format=duration",
                                        "-of", "csv=p=0", str(audio)], capture_output=True, text=True).stdout) * 1000)
        t = time.time()
        words, lang, spoken = transcribe.transcribe(audio, dur, {**settings, **over}, language,
                                                    lambda f, d: None, cancel, subs)
        took = time.time() - t
        text = " ".join(w[2] for w in words)
        print(f"\n[{label}] {took:.1f}s for {dur / 1000:.0f}s audio, words in '{lang}', spoken '{spoken}', "
              f"{len(words)} words, English share {ratio(words, STOP):.0%}, French share {ratio(words, FR_STOP):.0%}")
        print("   ", text[:600])
        return words, lang, spoken, took

    # warm the model (download + load) so timings below are fair
    run("warm-up", en_audio, "en", "spoken")

    w, lang, spoken, _ = run("French speech, English subtitles", fr_audio, "auto", "en")
    if lang != "en" or ratio(w, STOP) < 0.2 or ratio(w, FR_STOP) > 0.1:
        failed.append("French speech did not come back as English")
    if spoken != "fr":
        failed.append(f"spoken language should be 'fr', got {spoken!r}")
    w, lang, spoken, _ = run("French speech, French chosen, English subtitles", fr_audio, "fr", "en")
    if lang != "en" or ratio(w, STOP) < 0.2:
        failed.append("French (chosen) speech did not come back as English")
    w, lang, spoken, _ = run("French + English mix, English subtitles", mix_audio, "auto", "en")
    if lang != "en" or ratio(w, STOP) < 0.2 or ratio(w, FR_STOP) > 0.1:
        failed.append("Mixed speech did not come back as English")
    w, lang, spoken, _ = run("English speech, English subtitles", en_audio, "auto", "en")
    if lang != "en" or spoken != "en" or ratio(w, STOP) < 0.3:
        failed.append("English speech was not transcribed as English")
    w, lang, spoken, _ = run("French speech, same-language subtitles", fr_audio, "fr", "spoken")
    if lang != "fr" or ratio(w, FR_STOP) < 0.2:
        failed.append("French subtitles should still be possible")

    if "--bench" in sys.argv:
        long_audio = concat(ff, [fr, en], work / "long.flac", repeat=6)
        print("\nSpeed on the same audio (French + English, English subtitles):")
        _, _, _, old = run("one piece at a time, beam 5 (v1.0.2 way)", long_audio, "auto", "en", whisper_batched=False)
        _, _, _, new = run("batched x8, beam 5", long_audio, "auto", "en", whisper_batched=True)
        _, _, _, new1 = run("batched x8, beam 1", long_audio, "auto", "en", whisper_batched=True, whisper_beam=1)
        print(f"\nbatched beam 5 is {old / max(new, 0.01):.1f}x faster; batched beam 1 is {old / max(new1, 0.01):.1f}x faster")

    if failed:
        print("\nFAILED:\n- " + "\n- ".join(failed), file=sys.stderr)
        return 1
    print("\nWhisper check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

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
FR_LONG = [
    "Ouvrez vos bibles au livre des Psaumes, chapitre cent seize. Le psalmiste se demande comment il pourrait "
    "rendre au Seigneur tous ses bienfaits. Il a été sauvé de la mort, ses yeux ont été sauvés des larmes. "
    "Et vous, qu'est-ce que Dieu a fait pour vous cette année ? Prenez un moment pour vous en souvenir.",
    "Beaucoup de gens attendent d'avoir tout compris avant d'avancer. Mais la Bible nous montre des hommes et des "
    "femmes qui ont marché sans voir le chemin. Pierre est sorti du bateau. Ruth a quitté son pays. "
    "Marie a dit oui à l'ange. Leur obéissance est venue avant leur compréhension.",
    "Quand vous traversez une saison difficile, souvenez-vous que la nuit ne dure pas pour toujours. "
    "Les pleurs peuvent durer une nuit, mais la joie vient le matin. Votre famille, votre travail, votre santé, "
    "remettez tout entre les mains de celui qui ne dort jamais. Amen.",
]
EN_LONG = [
    "Open your bibles to the book of Psalms, chapter one hundred and sixteen. The psalmist asks how he could ever "
    "repay the Lord for all his goodness. He was saved from death, his eyes were saved from tears. "
    "And you, what has God done for you this year? Take a moment to remember it.",
    "Many people wait until they understand everything before they move forward. But the Bible shows us men and "
    "women who walked without seeing the road. Peter stepped out of the boat. Ruth left her country. "
    "Mary said yes to the angel. Their obedience came before their understanding.",
    "When you go through a hard season, remember that the night does not last forever. Weeping may last for a "
    "night, but joy comes in the morning. Your family, your work, your health, put everything in the hands of "
    "the one who never sleeps. Amen.",
]
STOP = {"the", "and", "is", "of", "to", "we", "you", "he", "it", "in", "a", "god", "lord", "faith", "his", "for", "us",
        "not", "that", "do", "are", "this", "our", "my", "your", "will", "be", "all"}
FR_FR_LONG = [
    "Ouvrez vos bibles au livre des Psaumes, chapitre cent seize. Le psalmiste se demande comment il pourrait "
    "rendre au Seigneur tous ses bienfaits. Il a été sauvé de la mort, ses yeux ont été sauvés des larmes. "
    "Et vous, qu'est-ce que Dieu a fait pour vous cette année ? Prenez un moment pour vous en souvenir.",
    "Beaucoup de gens attendent d'avoir tout compris avant d'avancer. Mais la Bible nous montre des hommes et des "
    "femmes qui ont marché sans voir le chemin. Pierre est sorti du bateau. Ruth a quitté son pays. "
    "Marie a dit oui à l'ange. Leur obéissance est venue avant leur compréhension.",
    "Quand vous traversez une saison difficile, souvenez-vous que la nuit ne dure pas pour toujours. "
    "Les pleurs peuvent durer une nuit, mais la joie vient le matin. Votre famille, votre travail, votre santé, "
    "remettez tout entre les mains de celui qui ne dort jamais. Amen.",
]
EN_LONG = [
    "Open your bibles to the book of Psalms, chapter one hundred and sixteen. The psalmist asks how he could ever "
    "repay the Lord for all his goodness. He was saved from death, his eyes were saved from tears. "
    "And you, what has God done for you this year? Take a moment to remember it.",
    "Many people wait until they understand everything before they move forward. But the Bible shows us men and "
    "women who walked without seeing the road. Peter stepped out of the boat. Ruth left her country. "
    "Mary said yes to the angel. Their obedience came before their understanding.",
    "When you go through a hard season, remember that the night does not last forever. Weeping may last for a "
    "night, but joy comes in the morning. Your family, your work, your health, put everything in the hands of "
    "the one who never sleeps. Amen.",
]
STOP = {"le", "la", "les", "et", "est", "de", "des", "nous", "vous", "il", "ne", "pas", "que", "qui", "dans", "foi"}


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
        # distinct sentences (repeating one paragraph makes Whisper skip or loop), French and English blocks
        parts, expected = [], 0
        for i, (text, voice) in enumerate([(FR_LONG[0], "fr"), (EN_LONG[0], "en"), (FR_LONG[1], "fr"),
                                           (EN_LONG[1], "en"), (FR_LONG[2], "fr"), (EN_LONG[2], "en")]):
            parts.append(tts(text, voice, work / f"long{i}.wav"))
            expected += len(text.split())
        long_audio = concat(ff, parts, work / "long.flac")
        print(f"\nSpeed on the same audio (French + English blocks, English subtitles, about {expected} words spoken):")
        rows = []
        for label, over in [("one piece at a time, beam 5 (v1.0.2 way)", {"whisper_batched": False, "whisper_beam": 5}),
                            ("one piece at a time, beam 1", {"whisper_batched": False, "whisper_beam": 1}),
                            ("batched x8, beam 5", {"whisper_batched": True, "whisper_beam": 5}),
                            ("batched x8, beam 1", {"whisper_batched": True, "whisper_beam": 1}),
                            ("batched x4, beam 5", {"whisper_batched": True, "whisper_beam": 5, "whisper_batch_size": 4})]:
            w, _, _, took = run(label, long_audio, "auto", "en", **over)
            rows.append((label, took, len(w)))
        base = rows[0][1]
        print("\nSUMMARY")
        for label, took, n in rows:
            print(f"  {label:45s} {took:6.1f}s  {base / max(took, 0.01):4.2f}x  {n} words ({n / max(1, expected):.0%} of spoken)")
        if "--medium" in sys.argv:
            run("medium model, French speech, English subtitles", fr_audio, "auto", "en", whisper_model="medium")

    if failed:
        print("\nFAILED:\n- " + "\n- ".join(failed), file=sys.stderr)
        return 1
    print("\nWhisper check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

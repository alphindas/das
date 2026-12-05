"""Word and character error rate of Sarvam speech-to-text:  python -m evals.wer.run_wer

Sends each clip in evals/wer/clips/ to Sarvam (the same call DAS makes, no offline fallback:
the offline model is English only) and compares the answer with sentences.txt. About 3 minutes
of audio for 30 clips. Results are saved to a new results-<time>.json next to this file.

WER = (wrong + missing + extra words) / words in the sentence. CER is the same for characters,
without spaces; it is fairer to Malayalam, where one long word can hold a whole phrase.
A word written in the other script ("alarm" / "അലാറം") or a number written as a word counts
as an error, so read the saved answers before judging the number.
"""

import json
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import soundfile as sf

from backend import config, net

HERE = Path(__file__).resolve().parent
SENTENCES = HERE / "sentences.txt"
CLIPS_DIR = HERE / "clips"
# Older keyboards write a chillu as consonant + virama + zero-width joiner.
_CHILLU = {"ണ്\u200d": "ൺ", "ന്\u200d": "ൻ", "ര്\u200d": "ർ", "ല്\u200d": "ൽ", "ള്\u200d": "ൾ", "ക്\u200d": "ൿ"}


def load_sentences(path=None):
    """[(number, text)] from lines like "07 | brightness 50 percent ആക്കൂ"."""
    found = []
    for line in Path(path or SENTENCES).read_text(encoding="utf-8-sig").splitlines():
        number, bar, text = line.partition("|")
        if bar and number.strip().isdigit():
            found.append((int(number), text.strip()))
    return found


def normalise(text):
    """Words without differences that are not hearing mistakes: case, punctuation, joiners,
    old and new chillu letters."""
    text = unicodedata.normalize("NFC", text)
    for old, new in _CHILLU.items():
        text = text.replace(old, new)
    text = text.replace("\u200c", "").replace("\u200d", "").casefold()
    # Punctuation and symbols become spaces ("to-do" = "to do"); % is a word people say.
    text = text.replace("%", " percent ")
    return "".join(" " if unicodedata.category(c)[0] in "PSZC" else c for c in text).split()


def edits(reference, heard):
    """The fewest insertions, deletions and substitutions that turn one list into the other."""
    previous = list(range(len(heard) + 1))
    for i, expected in enumerate(reference, 1):
        current = [i]
        for j, got in enumerate(heard, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (expected != got)))
        previous = current
    return previous[-1]


def score(pairs):
    """Totals over [(reference text, heard text)]: all errors divided by all words (not an
    average of per-sentence rates, so a short sentence does not count more than a long one)."""
    word_errors = words = char_errors = chars = exact = 0
    for reference, heard in pairs:
        r, h = normalise(reference), normalise(heard)
        word_errors += edits(r, h)
        words += len(r)
        char_errors += edits(list("".join(r)), list("".join(h)))
        chars += len("".join(r))
        exact += r == h
    return {"sentences": len(pairs), "words": words, "wer": word_errors / words if words else None,
            "cer": char_errors / chars if chars else None, "exact_sentences": exact}


def main():
    from backend.audio import failover, stt

    sys.stdout.reconfigure(encoding="utf-8")
    net.install(config.PREFER_IPV4)
    rows, missing = [], []
    for number, text in load_sentences():
        path = CLIPS_DIR / f"{number:02d}.wav"
        if not path.exists():
            missing.append(number)
            continue
        audio, rate = sf.read(path, dtype="int16")
        if rate != config.SAMPLE_RATE or audio.ndim != 1:
            raise SystemExit(f"{path.name} must be {config.SAMPLE_RATE} Hz mono WAV.")
        began = time.perf_counter()
        try:
            heard, lang = stt._sarvam(audio)
        except Exception as e:                       # never a partial number that looks complete
            raise SystemExit(f"Sarvam failed on {path.name} ({type(e).__name__}). Nothing saved; run again.")
        failover.health().usage.add_stt(len(audio) / config.SAMPLE_RATE)
        one = score([(text, heard)])
        rows.append({"number": number, "reference": text, "heard": heard, "lang": lang,
                     "wer": one["wer"], "ms": round((time.perf_counter() - began) * 1000)})
        print(f"{number:02d} WER {one['wer']:.0%}  {heard}", flush=True)
    if not rows:
        raise SystemExit(f"No clips in {CLIPS_DIR}. Record them first (see sentences.txt).")
    total = score([(r["reference"], r["heard"]) for r in rows])
    print(f"\n{total['sentences']} clips, {total['words']} words: WER {total['wer']:.1%}, CER {total['cer']:.1%}, "
          f"{total['exact_sentences']} sentences exactly right")
    if missing:
        print(f"NOT MEASURED (no clip): {missing}")
    path = HERE / f"results-{datetime.now():%Y-%m-%d-%H%M%S}.json"
    path.write_text(json.dumps({"engine": "sarvam saaras:v4", **total, "missing": missing, "clips": rows},
                               ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {path.name}")


if __name__ == "__main__":
    main()

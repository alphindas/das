"""Word and character error rate of Sarvam speech-to-text:  python -m evals.wer.run_wer

Sends each clip in evals/wer/clips/ to Sarvam (the same call DAS makes, no offline fallback:
the offline model is English only) and compares the answer with sentences.txt. About 3 minutes
of audio for 30 clips. Results are saved to a new results-<time>.json next to this file.

WER = (wrong + missing + extra words) / words in the sentence. CER is the same for characters,
without spaces; it is fairer to Malayalam, where one long word can hold a whole phrase.
Two scores are printed side by side. RAW: a word written in the other script ("alarm" / "അലാറം")
counts as an error. NORMALIZED: the pairs listed in SAME_AS are treated as the same.
Score a saved file again without calling Sarvam:  python -m evals.wer.run_wer --rescore <file>
"""

import argparse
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
# name: (sentences file, folder of clips, start of the result file's name)
SETS = {"main": (SENTENCES, CLIPS_DIR, "results"),
        "heldout": (HERE / "sentences_heldout.txt", CLIPS_DIR / "heldout", "heldout-results")}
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


# ---------- the "normalized" score ----------
# Both texts are rewritten to ONE spelling before comparing, only for the pairs listed here:
# the same word in the other script, and an English word whose Malayalam ending was written
# apart in the sentence but joined by Sarvam. Digits and "%" need no entry. Nothing is guessed:
# no sound-alike matching, and Malayalam spelling variants or other verb forms stay errors.
# FROZEN. written after run 2026-12-05-114204; do not tune on test sets.
# So the normalized score of that run was fitted to it. The fair number is the held-out set.
SAME_AS = {
    # an English word with its Malayalam ending (written apart -> joined)
    "youtube ൽ": "യൂട്യൂബിൽ", "bike ന്റെ": "ബൈക്കിന്റെ", "march ൽ": "മാർച്ചിൽ", "priya ക്ക്": "പ്രിയയ്ക്ക്",
    "calendar ൽ": "കലണ്ടറിൽ", "rahul ന്": "രാഹുലിന്", "whatsapp ൽ": "വാട്സാപ്പിൽ", "folder ൽ": "ഫോൾഡറിൽ",
    "das ലെ": "ദാസിലെ",
    # the same word in the other script
    "alarm": "അലാറം", "minute": "മിനിറ്റ്", "timer": "ടൈമർ", "weather": "വെതർ", "volume": "വോളിയം",
    "brightness": "ബ്രൈറ്റ്നസ്", "chrome": "ക്രോം", "notepad": "നോട്ട്പാഡ്", "close": "ക്ലോസ്",
    "screenshot": "സ്ക്രീൻഷോട്ട്", "wifi": "വൈഫൈ", "off": "ഓഫ്", "battery": "ബാറ്ററി", "play": "പ്ലേ",
    "pause": "പോസ്", "search": "സെർച്ച്", "to do": "ടു ഡു", "list": "ലിസ്റ്റ്", "notes": "നോട്ട്സ്",
    "service": "സർവീസ്", "bike": "ബൈക്ക്", "email": "ഇമെയിൽ", "friday": "ഫ്രൈഡേ", "meeting": "മീറ്റിംഗ്",
    "add": "ആഡ്", "message": "മെസ്സേജ്", "percent": "പെർസെന്റ്", "dollar": "ഡോളർ", "downloads": "ഡൗൺലോഡ്സ്",
    "resume": "റെസ്യൂം", "file": "ഫയൽ", "python": "പൈത്തൺ", "jobs": "ജോബ്സ്", "router": "റൂട്ടർ",
    "explain": "എക്സ്പ്ലെയിൻ", "good": "ഗുഡ്", "morning": "മോർണിംഗ്", "briefing": "ബ്രീഫിംഗ്",
}


def to_one_form(words):
    """normalise()d words with every listed phrase rewritten. The longest phrase wins."""
    table = {tuple(normalise(k)): normalise(v) for k, v in SAME_AS.items()}
    longest = max(len(k) for k in table)
    out, i = [], 0
    while i < len(words):
        for size in range(longest, 0, -1):
            key = tuple(words[i:i + size])
            if len(key) == size and key in table:
                out += table[key]
                i += size
                break
        else:
            out.append(words[i])
            i += 1
    return out


def edits(reference, heard):
    """The fewest insertions, deletions and substitutions that turn one list into the other."""
    previous = list(range(len(heard) + 1))
    for i, expected in enumerate(reference, 1):
        current = [i]
        for j, got in enumerate(heard, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (expected != got)))
        previous = current
    return previous[-1]


def score(pairs, normalized=False):
    """Totals over [(reference text, heard text)]: all errors divided by all words (not an
    average of per-sentence rates, so a short sentence does not count more than a long one)."""
    word_errors = words = char_errors = chars = exact = 0
    for reference, heard in pairs:
        r, h = normalise(reference), normalise(heard)
        if normalized:
            r, h = to_one_form(r), to_one_form(h)
        word_errors += edits(r, h)
        words += len(r)
        char_errors += edits(list("".join(r)), list("".join(h)))
        chars += len("".join(r))
        exact += r == h
    return {"sentences": len(pairs), "words": words, "word_errors": word_errors, "wer": word_errors / words if words else None,
            "cer": char_errors / chars if chars else None, "exact_sentences": exact}


def side_by_side(rows):
    """(raw, normalized) totals for saved clips, and the table to print."""
    pairs = [(r["reference"], r["heard"]) for r in rows]
    raw, norm = score(pairs), score(pairs, normalized=True)
    lines = [f"{'':22}{'raw':>8}{'normalized':>12}",
             f"{'WER':22}{raw['wer']:>8.1%}{norm['wer']:>12.1%}",
             f"{'CER':22}{raw['cer']:>8.1%}{norm['cer']:>12.1%}",
             f"{'word errors / words':22}{raw['word_errors']:>4}/{raw['words']:<4}"
             f"{norm['word_errors']:>7}/{norm['words']}",
             f"{'sentences exactly right':22}{raw['exact_sentences']:>8}{norm['exact_sentences']:>12}"]
    return raw, norm, "\n".join(lines)


def rescore(path):
    """Score a saved results file again. Sarvam is not called; the file is not changed."""
    saved = json.loads(Path(path).read_text(encoding="utf-8"))
    raw, norm, text = side_by_side(saved["clips"])
    print(text)
    out = Path(path).with_name(Path(path).stem + "-rescored.json")
    out.write_text(json.dumps({"from": Path(path).name, "raw": raw, "normalized": norm},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"saved {out.name}")


def parse_numbers(only):
    return [int(n) for n in only.split(",")] if only else []


def measure(clips_dir, sentences):
    """Send these sentences' clips to Sarvam. Returns (rows, numbers without a clip)."""
    from backend.audio import failover, stt

    rows, missing = [], []
    for number, text in sentences:
        path = clips_dir / f"{number:02d}.wav"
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
    return rows, missing


def merge(base_rows, new_rows):
    """base_rows with the re-measured clips replaced, in number order."""
    rows = {r["number"]: r for r in base_rows}
    rows.update({r["number"]: r for r in new_rows})
    return [rows[n] for n in sorted(rows)]


def save(prefix, body, ending=""):
    """A new file next to this script. "x": an existing result is never replaced."""
    path = HERE / f"{prefix}-{datetime.now():%Y-%m-%d-%H%M%S}{ending}.json"
    with open(path, "x", encoding="utf-8") as f:
        f.write(json.dumps({"engine": "sarvam saaras:v4", **body}, ensure_ascii=False, indent=2))
    return path


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    # allow_abbrev=False and argparse's own errors: a typo must not start a paid run.
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--set", choices=list(SETS), default="main")
    parser.add_argument("--only", help="send only these clips, for example 25 (needs --into)")
    parser.add_argument("--into", help="saved results file to merge the --only clips into")
    parser.add_argument("--rescore", help="score a saved results file again, without Sarvam")
    args = parser.parse_args(argv)
    if args.rescore:
        return rescore(args.rescore)
    if bool(args.only) != bool(args.into):
        parser.error("--only and --into go together")

    sentences_file, clips_dir, prefix = SETS[args.set]
    sentences = load_sentences(sentences_file)
    base = None
    if args.only:                       # every check comes before anything is sent
        wanted = parse_numbers(args.only)
        sentences = [(n, t) for n, t in sentences if n in wanted]
        if len(sentences) != len(set(wanted)):
            parser.error("--only names a sentence that does not exist")
        base = json.loads(Path(args.into).read_text(encoding="utf-8"))
        before = {r["number"]: r["reference"] for r in base["clips"]}
        if any(before.get(n, t) != t for n, t in sentences):
            parser.error("that results file was made with other sentences")
        if any(not (clips_dir / f"{n:02d}.wav").exists() for n, _ in sentences):
            parser.error("record the clip first (record_clips --only)")

    net.install(config.PREFER_IPV4)
    rows, missing = measure(clips_dir, sentences)
    if not rows:
        raise SystemExit(f"No clips in {clips_dir}. Record them first.")
    extra, ending = {}, ""
    if base is not None:
        extra = {"merged_from": Path(args.into).name, "measured_again": [r["number"] for r in rows]}
        missing = [n for n in base.get("missing", []) if n not in extra["measured_again"]]
        rows, ending = merge(base["clips"], rows), "-merged"
    total, norm, table = side_by_side(rows)
    print(f"\n{total['sentences']} clips ({args.set} set)\n{table}")
    if missing:
        print(f"NOT MEASURED (no clip): {missing}")
    path = save(prefix, {"set": args.set, **extra, **total, "normalized": norm, "missing": missing,
                         "clips": rows}, ending)
    print(f"saved {path.name}")


if __name__ == "__main__":
    main()

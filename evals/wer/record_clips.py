"""Record the clips for the speech test:  python -m evals.wer.record_clips [--set heldout] [--only 25]

Shows each sentence of sentences.txt, records from the default microphone between two presses
of Enter, and saves NN.wav (16 kHz mono) in the set's clip folder. Clips that exist are skipped,
except those named with --only: they are recorded again and the old clip is kept under another name.
"""

import argparse
import sys
from datetime import datetime

import numpy as np
import sounddevice as sd
import soundfile as sf

from backend import config
from evals.wer.run_wer import SETS, load_sentences, parse_numbers


def record():
    chunks = []
    with sd.InputStream(samplerate=config.SAMPLE_RATE, channels=1, dtype="int16",
                        callback=lambda data, frames, when, status: chunks.append(data.copy())):
        input("  recording... press Enter when you have finished ")
    return np.concatenate(chunks)[:, 0] if chunks else np.zeros(0, dtype="int16")


def keep_old(path):
    """Rename an existing clip so it is not lost."""
    if path.exists():
        path.rename(path.with_name(f"{path.stem}-old-{datetime.now():%H%M%S}.wav"))


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--set", choices=list(SETS), default="main")
    parser.add_argument("--only", help="record only these numbers (again), for example 25")
    args = parser.parse_args(argv)
    sentences_file, clips_dir, _ = SETS[args.set]
    only = set(parse_numbers(args.only))
    sentences = load_sentences(sentences_file)
    if only - {n for n, _ in sentences}:
        parser.error("--only names a sentence that does not exist")
    clips_dir.mkdir(parents=True, exist_ok=True)
    print(f"If Malayalam looks broken here, keep {sentences_file.name} open in an editor and read from it.")
    for number, text in sentences:
        path = clips_dir / f"{number:02d}.wav"
        if (only and number not in only) or (not only and path.exists()):
            continue
        print(f"\n{number:02d}:  {text}")
        input("  press Enter, then read it ")
        audio = record()
        keep_old(path)
        sf.write(path, audio, config.SAMPLE_RATE, subtype="PCM_16")
        loudest = int(np.abs(audio.astype(np.int32)).max()) if len(audio) else 0
        print(f"  saved {path.name}, {len(audio) / config.SAMPLE_RATE:.1f} s"
              + (f"  (VERY QUIET: check the microphone and use --only {number})" if loudest < 1000 else ""))
    print("\nDone.")


if __name__ == "__main__":
    main()

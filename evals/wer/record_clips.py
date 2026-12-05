"""Record the clips for the speech test:  python -m evals.wer.record_clips [--redo 3,7]

Shows each sentence of sentences.txt, records from the default microphone between two presses
of Enter, and saves evals/wer/clips/NN.wav (16 kHz mono). Clips that exist are skipped.
"""

import argparse
import sys

import numpy as np
import sounddevice as sd
import soundfile as sf

from backend import config
from evals.wer.run_wer import CLIPS_DIR, load_sentences


def record():
    chunks = []
    with sd.InputStream(samplerate=config.SAMPLE_RATE, channels=1, dtype="int16",
                        callback=lambda data, frames, when, status: chunks.append(data.copy())):
        input("  recording... press Enter when you have finished ")
    return np.concatenate(chunks)[:, 0] if chunks else np.zeros(0, dtype="int16")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--redo", help="record these numbers again, for example 3,7")
    args = parser.parse_args()
    redo = {int(n) for n in args.redo.split(",")} if args.redo else set()
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    print("If Malayalam looks broken here, keep sentences.txt open in an editor and read from it.")
    for number, text in load_sentences():
        path = CLIPS_DIR / f"{number:02d}.wav"
        if redo and number not in redo:
            continue
        if path.exists() and number not in redo:
            continue
        print(f"\n{number:02d}:  {text}")
        input("  press Enter, then read it ")
        audio = record()
        sf.write(path, audio, config.SAMPLE_RATE, subtype="PCM_16")
        loudest = int(np.abs(audio.astype(np.int32)).max()) if len(audio) else 0
        print(f"  saved {path.name}, {len(audio) / config.SAMPLE_RATE:.1f} s"
              + ("  (VERY QUIET: check the microphone and use --redo)" if loudest < 1000 else ""))
    print("\nDone. Next: python -m evals.wer.run_wer")


if __name__ == "__main__":
    main()

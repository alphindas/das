"""Wake word detection with openWakeWord (runs on the CPU)."""

import threading
import time

from openwakeword.model import Model
from openwakeword.utils import download_models

from backend import config

DOWNLOAD_SECONDS = 30


def download_with_timeout(names, timeout=DOWNLOAD_SECONDS):
    """openWakeWord downloads missing model files (it touches no network when all are there), and
    sets no timeout of its own. Give up waiting after a while; loading then says what is wrong."""
    def work():
        try:
            download_models(names)
        except Exception as e:
            print(f"[DAS] Could not download the wake word model ({type(e).__name__}).")

    thread = threading.Thread(target=work, name="wake-download", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        print("[DAS] The wake word model download is taking too long; not waiting for it.")


def load_wake_model():
    if not config.WAKE_MODEL.endswith(".onnx"):
        download_with_timeout([config.WAKE_MODEL])   # built-in model, e.g. "hey_jarvis"
    return Model(wakeword_models=[config.WAKE_MODEL], inference_framework="onnx")


def is_wake_word(model, frame):
    """Score one 80 ms frame. Returns (heard, milliseconds the scoring took)."""
    began = time.perf_counter()
    scores = model.predict(frame)
    took_ms = (time.perf_counter() - began) * 1000
    return max(scores.values()) >= config.WAKE_THRESHOLD, took_ms


def wait_for_wake_word(model, mic, interrupt=None):
    """Block until the wake word is heard. Returns the scoring time of that last frame (ms).
    interrupt: a threading.Event; when it is set (an alarm is due), stop and return None."""
    print("\n[DAS] Sleeping... say the wake word.")
    model.reset()   # forget the old audio, so the last wake word can't trigger again
    mic.flush()     # skip what the mic heard while DAS was busy or speaking
    debug = WakeDebug() if config.WAKE_DEBUG else None
    # While waiting, no speaker is open, so the mic may heal itself (after sleep, or when the
    # default microphone changes). See Microphone in record.py.
    mic.enter_idle()
    try:
        while True:
            if interrupt is not None and interrupt.is_set():
                return None
            frame = mic.read()
            began = time.perf_counter()
            scores = model.predict(frame)
            took_ms = (time.perf_counter() - began) * 1000
            score = max(scores.values())
            if debug:
                debug.add(score)
            if score >= config.WAKE_THRESHOLD:
                print("[DAS] Awake!")
                return took_ms
    finally:
        mic.leave_idle()


class WakeDebug:
    """DAS_WAKE_DEBUG=1: once per second, print the highest wake score of that second
    (only when it is above 0.1, so silence prints nothing)."""

    FRAMES_PER_SECOND = round(config.SAMPLE_RATE / config.FRAME)   # 12.5 -> 12

    def __init__(self):
        self.peak = 0.0
        self.frames = 0

    def add(self, score):
        self.peak = max(self.peak, score)
        self.frames += 1
        if self.frames >= self.FRAMES_PER_SECOND:
            if self.peak > 0.1:
                print(f"[DAS] wake peak {self.peak:.3f} (threshold {config.WAKE_THRESHOLD})")
            self.peak = 0.0
            self.frames = 0

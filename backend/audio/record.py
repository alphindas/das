"""The microphone, silero-vad, and recording a command until you stop talking.

One mic stream stays open the whole time. Wake word and recording both read from it,
so no audio is lost while switching from one to the other.
"""

import hashlib
import os
import queue
import threading
import time
from collections import deque

import numpy as np
import onnxruntime as ort
import requests
import sounddevice as sd

from backend import config
from backend.audio import devices

FRAME_SECONDS = config.FRAME / config.SAMPLE_RATE
QUEUE_FRAMES = int(15 / FRAME_SECONDS)        # keep at most ~15 s of unread audio
PREROLL_FRAMES = int(np.ceil(0.5 / FRAME_SECONDS))   # about 0.5 s


# ---------- the microphone ----------
class MicError(RuntimeError):
    """The microphone stopped delivering audio."""


RESUME_GAP_SECONDS = 10      # idle and no mic read for this long: the PC was asleep
DEVICE_CHECK_SECONDS = 15    # how often to ask "is the default microphone still the same?"


class Microphone:
    """One input stream that stays open. It also heals itself, so DAS keeps working all day:

    - while DAS waits for the wake word ("idle") a stream that delivers nothing is reopened
      quietly, once, before anyone sees an error;
    - a long gap between reads while idle means the laptop was asleep: the stream is reopened;
    - a background check notices when the DEFAULT microphone changed (headphones plugged in)
      and the stream is reopened on the new one, but only while idle, never mid-sentence.
    Reopening also makes PortAudio forget its old device list (see audio/devices.py).
    """

    def __init__(self, probe=None, refresh=None, clock=time.time):
        self._frames = queue.Queue(maxsize=QUEUE_FRAMES)
        self._preroll = deque(maxlen=PREROLL_FRAMES)
        self._stream = None
        self.level = 0.0     # loudness 0..1 of the last frame, for the UI
        self._probe = probe or devices.default_input_name
        self._refresh = refresh or devices.refresh_portaudio
        self._clock = clock
        self.idle = False                       # True only while waiting for the wake word
        self._last_read = clock()
        self._device_changed = threading.Event()
        self._watcher = None
        self._stop_watch = threading.Event()
        self._last_note = {}                    # line -> when it was last printed

    # ----- self-healing -----
    def enter_idle(self):
        """DAS is waiting for the wake word: no speaker is open, so a reopen is safe now."""
        self.idle = True
        self._last_read = self._clock()

    def leave_idle(self):
        self.idle = False

    def _note(self, text):
        """Print a line, but not the same line again within 60 s (a missing mic would repeat)."""
        now = self._clock()
        if text not in self._last_note or now - self._last_note[text] > 60:
            print(f"[DAS] {text}")
            self._last_note[text] = now

    def reopen(self, reason):
        """Close the stream, refresh PortAudio's device list, open the stream again. Returns True
        if it worked. Never raises: the caller decides what a failure means."""
        self._note(f"Reopening the microphone ({reason}).")
        try:
            self.stop()
        except Exception:
            pass                                # the old device may already be gone
        try:
            self._refresh()
            self.start()
        except Exception as e:
            self._note(f"Could not reopen the microphone: {type(e).__name__}")
            return False
        self.flush()                            # audio from before the change is useless
        self._last_read = self._clock()
        return True

    def _heal_before_read(self):
        """Idle only. Called before every read."""
        now = self._clock()
        gap = now - self._last_read
        self._last_read = now
        if gap > RESUME_GAP_SECONDS:
            self.reopen("the computer was asleep")
            self._device_changed.clear()
        elif self._device_changed.is_set():
            self._device_changed.clear()
            self.reopen("the default microphone changed")

    def watch_devices(self):
        """Start the background check for a changed default microphone (once)."""
        if self._watcher is not None:
            return
        self._watcher = threading.Thread(target=self._watch, name="mic-watch", daemon=True)
        self._watcher.start()

    def _watch(self):
        known = None        # the default mic name as the helper saw it LAST time. Only helper
        #                     answers are compared with each other, never with our own stream's name.
        while not self._stop_watch.is_set():
            known = self._check_once(known)
            if self._stop_watch.wait(DEVICE_CHECK_SECONDS):      # a sleep that stop_watching() can cut short
                break

    def _check_once(self, known):
        """Ask which microphone is the default now. Returns the name to remember."""
        name = self._probe()
        if name is None:
            return known                        # no answer this time: keep what we knew
        if known is not None and name != known:
            self._device_changed.set()
        return name

    def stop_watching(self):
        self._stop_watch.set()

    def start(self):
        self._stream = sd.InputStream(
            samplerate=config.SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=config.FRAME,
            callback=self._on_audio,
        )
        self._stream.start()

    def stop(self):
        if self._stream is not None:
            stream, self._stream = self._stream, None
            stream.close()

    def restart(self):
        """Used by the voice loop after a MicError. Raises if the microphone cannot be opened."""
        try:
            self.stop()
        except sd.PortAudioError:
            pass  # the old device may already be gone
        self._refresh()      # the speaker is closed here, so PortAudio may rebuild its device list
        self.start()
        self.flush()

    def _on_audio(self, indata, frame_count, time_info, status):
        """Runs on sounddevice's own thread every 80 ms, so it must be quick."""
        frame = indata[:, 0].copy()
        rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2))) / 32768.0
        self.level = min(1.0, rms * 6)      # normal speech is about 0.02 to 0.15
        while True:
            try:
                self._frames.put_nowait(frame)
                return
            except queue.Full:
                try:
                    self._frames.get_nowait()   # throw away the oldest frame
                except queue.Empty:
                    pass

    def read(self, timeout=2.0):
        """Wait for the next 80 ms frame (1280 int16 samples)."""
        if self.idle:
            self._heal_before_read()
        try:
            frame = self._frames.get(timeout=timeout)
        except queue.Empty:
            frame = None
        if frame is None and self.idle and self.reopen("no audio for a while"):
            try:
                frame = self._frames.get(timeout=timeout)       # one more try on the fresh stream
            except queue.Empty:
                frame = None
        if frame is None:
            raise MicError("No audio from the microphone.")
        self._preroll.append(frame)
        return frame

    def recent(self):
        """The last ~0.5 s that was read. Used so a barge-in keeps your first words."""
        return list(self._preroll)

    def keep_recent(self, seconds):
        """Throw away unread audio EXCEPT the newest `seconds`. Used after DAS stops speaking:
        what was captured while its voice was audible is dropped, but an answer that has
        already started is kept. Returns (seconds kept, seconds dropped)."""
        keep = int(np.ceil(max(0.0, seconds) / FRAME_SECONDS))
        drop = max(0, self._frames.qsize() - keep)
        for _ in range(drop):          # only the oldest frames: new ones keep their order
            try:
                self._frames.get_nowait()
            except queue.Empty:
                break
        self._preroll.clear()
        return (self._frames.qsize() * FRAME_SECONDS, drop * FRAME_SECONDS)

    def flush(self):
        """Forget audio nobody read, for example while DAS was thinking or speaking."""
        while True:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                break
        self._preroll.clear()


# ---------- silero-vad: "is this speech?" ----------
VAD_URL = (
    "https://raw.githubusercontent.com/snakers4/silero-vad/v6.2.1/"
    "src/silero_vad/data/silero_vad.onnx"
)
VAD_SHA256 = "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"
VAD_PATH = config.PROJECT_DIR / "backend" / "models" / "silero_vad.onnx"

VAD_WINDOW = 512     # silero reads 32 ms at a time (at 16 kHz)
VAD_CONTEXT = 64     # ...plus the last 64 samples of the window before it


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def ensure_vad_model():
    """Download the silero model once, and check it is exactly the file we expect."""
    if VAD_PATH.exists() and _sha256(VAD_PATH.read_bytes()) == VAD_SHA256:
        return VAD_PATH
    print("[DAS] Downloading the silero-vad model (about 2 MB, only once)...")
    r = requests.get(VAD_URL, timeout=60)
    r.raise_for_status()
    if _sha256(r.content) != VAD_SHA256:
        raise RuntimeError("The downloaded silero-vad model does not match the expected file.")
    VAD_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = VAD_PATH.with_suffix(".tmp")
    temp.write_bytes(r.content)
    os.replace(temp, VAD_PATH)
    return VAD_PATH


class SileroVAD:
    def __init__(self):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(ensure_vad_model()), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.reset()

    def reset(self):
        """Start fresh. The model remembers what it heard before, so call this
        before each new recording."""
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._context = np.zeros(VAD_CONTEXT, dtype=np.float32)
        self._leftover = np.zeros(0, dtype=np.float32)

    def probabilities(self, frame):
        """Take int16 audio of any length. Return one speech probability (0 to 1)
        for each complete 512-sample window. Extra samples wait for the next call."""
        audio = np.concatenate([self._leftover, frame.astype(np.float32) / 32768.0])
        results = []
        start = 0
        while start + VAD_WINDOW <= len(audio):
            window = audio[start:start + VAD_WINDOW]
            model_input = np.concatenate([self._context, window])
            output, self._state = self.session.run(
                None,
                {
                    "input": model_input[np.newaxis, :],
                    "state": self._state,
                    "sr": np.array(config.SAMPLE_RATE, dtype=np.int64),
                },
            )
            self._context = window[-VAD_CONTEXT:]
            results.append(float(output[0, 0]))
            start += VAD_WINDOW
        self._leftover = audio[start:]
        return results


# ---------- deciding when you have finished ----------
MIN_SPEECH_SECONDS = 0.2   # shorter sounds (a click, the end of the wake word) don't count
MAX_GAP_SECONDS = 0.1      # a longer gap before that restarts the count


class EndOfSpeech:
    """Feed it speech probabilities. It says when the person has finished talking."""

    WINDOW_SECONDS = VAD_WINDOW / config.SAMPLE_RATE

    def __init__(self, threshold=config.VAD_THRESHOLD, silence_seconds=config.SILENCE_SECONDS,
                 min_speech_seconds=MIN_SPEECH_SECONDS, max_gap_seconds=MAX_GAP_SECONDS):
        self.threshold = threshold
        self.silence_seconds = silence_seconds
        self.min_speech_seconds = min_speech_seconds
        self.max_gap_seconds = max_gap_seconds
        self.heard_speech = False
        self.speech_time = 0.0
        self.quiet_time = 0.0

    def add(self, probability):
        """Add one window. Returns True when speech was heard and then it went quiet."""
        if probability >= self.threshold:
            self.speech_time += self.WINDOW_SECONDS
            self.quiet_time = 0.0
            if self.speech_time >= self.min_speech_seconds:
                self.heard_speech = True
        elif probability < self.threshold - 0.15 or self.quiet_time > 0:
            # Quiet starts only on a clearly low score, so a score hovering just
            # under the threshold doesn't cut you off.
            self.quiet_time += self.WINDOW_SECONDS
            if not self.heard_speech and self.quiet_time > self.max_gap_seconds:
                self.speech_time = 0.0
        return self.heard_speech and self.quiet_time >= self.silence_seconds


def record_command(mic, vad, preroll=None, max_seconds=None, should_stop=None,
                   silence_seconds=None, min_speech_seconds=None, max_gap_seconds=None, stats=None):
    """Record until you stop talking.

    preroll: frames to start with (barge-in by voice passes the last 0.5 s, so your
    first words are not lost).
    max_seconds: stop listening after this long (default: MAX_COMMAND_SECONDS).
    should_stop: function checked on every frame; if it returns True, give up (None).
    silence_seconds, min_speech_seconds, max_gap_seconds: end-of-speech rules for short
    answers such as "yes" or "no" (see EndOfSpeech).
    stats: a dict that is filled with what the VAD saw ("peak", "windows", "speech_windows"),
    so a missed answer can be explained.
    Returns (int16 audio, seconds of quiet that ended it), or None if nobody spoke.
    """
    print("[DAS] Listening...")
    vad.reset()
    end = EndOfSpeech(
        silence_seconds=silence_seconds if silence_seconds is not None else config.SILENCE_SECONDS,
        min_speech_seconds=MIN_SPEECH_SECONDS if min_speech_seconds is None else min_speech_seconds,
        max_gap_seconds=MAX_GAP_SECONDS if max_gap_seconds is None else max_gap_seconds)
    if stats is not None:
        stats.update(peak=0.0, windows=0, speech_windows=0)
    chunks = []
    max_frames = int((max_seconds or config.MAX_COMMAND_SECONDS) / FRAME_SECONDS)
    finished = False
    pending = list(preroll or [])
    while not finished and len(chunks) < max_frames:
        if should_stop is not None and should_stop():
            return None
        frame = pending.pop(0) if pending else mic.read()
        chunks.append(frame)
        for probability in vad.probabilities(frame):
            if stats is not None:
                stats["peak"] = max(stats["peak"], probability)
                stats["windows"] += 1
                stats["speech_windows"] += probability >= end.threshold
            if end.add(probability):
                finished = True
                break
    if not end.heard_speech:
        return None
    return np.concatenate(chunks), end.quiet_time

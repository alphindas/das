"""The microphone, silero-vad, and recording a command until you stop talking.

One mic stream stays open the whole time. Wake word and recording both read from it,
so no audio is lost while switching from one to the other.
"""

import hashlib
import os
import queue
from collections import deque

import numpy as np
import onnxruntime as ort
import requests
import sounddevice as sd

from backend import config

FRAME_SECONDS = config.FRAME / config.SAMPLE_RATE
QUEUE_FRAMES = int(15 / FRAME_SECONDS)        # keep at most ~15 s of unread audio
PREROLL_FRAMES = int(np.ceil(0.5 / FRAME_SECONDS))   # about 0.5 s


# ---------- the microphone ----------
class MicError(RuntimeError):
    """The microphone stopped delivering audio."""


class Microphone:
    def __init__(self):
        self._frames = queue.Queue(maxsize=QUEUE_FRAMES)
        self._preroll = deque(maxlen=PREROLL_FRAMES)
        self._stream = None
        self.level = 0.0     # loudness 0..1 of the last frame, for the UI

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
        try:
            self.stop()
        except sd.PortAudioError:
            pass  # the old device may already be gone
        self.start()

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
        try:
            frame = self._frames.get(timeout=timeout)
        except queue.Empty:
            raise MicError("No audio from the microphone.") from None
        self._preroll.append(frame)
        return frame

    def recent(self):
        """The last ~0.5 s that was read. Used so a barge-in keeps your first words."""
        return list(self._preroll)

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

    def __init__(self, threshold=config.VAD_THRESHOLD, silence_seconds=config.SILENCE_SECONDS):
        self.threshold = threshold
        self.silence_seconds = silence_seconds
        self.heard_speech = False
        self.speech_time = 0.0
        self.quiet_time = 0.0

    def add(self, probability):
        """Add one window. Returns True when speech was heard and then it went quiet."""
        if probability >= self.threshold:
            self.speech_time += self.WINDOW_SECONDS
            self.quiet_time = 0.0
            if self.speech_time >= MIN_SPEECH_SECONDS:
                self.heard_speech = True
        elif probability < self.threshold - 0.15 or self.quiet_time > 0:
            # Quiet starts only on a clearly low score, so a score hovering just
            # under the threshold doesn't cut you off.
            self.quiet_time += self.WINDOW_SECONDS
            if not self.heard_speech and self.quiet_time > MAX_GAP_SECONDS:
                self.speech_time = 0.0
        return self.heard_speech and self.quiet_time >= self.silence_seconds


def record_command(mic, vad, preroll=None):
    """Record until you stop talking.

    preroll: frames to start with (barge-in by voice passes the last 0.5 s, so your
    first words are not lost).
    Returns (int16 audio, seconds of quiet that ended it), or None if nobody spoke.
    """
    print("[DAS] Listening...")
    vad.reset()
    end = EndOfSpeech()
    chunks = []
    max_frames = int(config.MAX_COMMAND_SECONDS / FRAME_SECONDS)
    finished = False
    pending = list(preroll or [])
    while not finished and len(chunks) < max_frames:
        frame = pending.pop(0) if pending else mic.read()
        chunks.append(frame)
        for probability in vad.probabilities(frame):
            if end.add(probability):
                finished = True
                break
    if not end.heard_speech:
        return None
    return np.concatenate(chunks), end.quiet_time

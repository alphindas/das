"""Offline text-to-speech with Piper: an English voice, and a Malayalam voice trained on
the IMaSC corpus. The voice is chosen by the script of the text."""

import importlib.util
import re
import threading

import numpy as np

from backend import config
from backend.audio import local_models

MALAYALAM = re.compile("[ഀ-ൿ]")
NO_MALAYALAM_TEXT = "I can't speak Malayalam offline."

_voices = {}
_lock = threading.Lock()


def is_installed():
    return local_models.EN_VOICE.exists() and importlib.util.find_spec("piper") is not None


def _voice(path):
    with _lock:
        if path not in _voices:
            from piper import PiperVoice
            _voices[path] = PiperVoice.load(str(path))
        return _voices[path]


def _speak(path, text, speaker=None):
    from piper import SynthesisConfig
    settings = SynthesisConfig(speaker_id=speaker)
    return [(np.asarray(chunk.audio_float_array, dtype=np.float32), chunk.sample_rate)
            for chunk in _voice(path).synthesize(text, syn_config=settings)]


class Speaker:
    """Remembers that "I can't speak Malayalam offline" was already said."""

    def __init__(self):
        self.said_no_malayalam = False

    def synthesize(self, text):
        """Returns a list of (samples, sample_rate), like the Sarvam voice."""
        if not MALAYALAM.search(text):
            return _speak(local_models.EN_VOICE, text)
        if local_models.ML_VOICE.exists():
            return _speak(local_models.ML_VOICE, text, config.PIPER_ML_SPEAKER)
        if not self.said_no_malayalam:
            self.said_no_malayalam = True
            return _speak(local_models.EN_VOICE, NO_MALAYALAM_TEXT)
        # A moment of silence, so the Malayalam sentence still appears on screen.
        return [(np.zeros(2205, dtype=np.float32), 22050)]

"""Text to speech: Sarvam bulbul, one REST call per sentence, with Piper taking over
when Sarvam fails. See backend/audio/failover.py."""

import base64
import io

import numpy as np
import requests
import soundfile as sf

from backend import config
from backend.audio import failover, local_tts

TIMEOUT_SECONDS = 8
SILENT_CLIP_SECONDS = 0.05


def _is_malayalam(c):
    return "ഀ" <= c <= "ൿ"


def language_of(text, default):
    """The voice for one sentence, from its letters: a translation (or an email) can be in a
    different language from the one you spoke."""
    if any(_is_malayalam(c) for c in text):
        return "ml-IN"
    if any(c.isascii() and c.isalpha() for c in text):
        return "en-IN"
    return default                      # only digits and punctuation


def speakable(text):
    """False when most letters are in a script DAS has no voice for (Hindi, Arabic...).
    Such a sentence is shown on screen only."""
    letters = [c for c in text if c.isalpha()]
    foreign = sum(not (c < "\u0250" or _is_malayalam(c)) for c in letters)    # up to accented Latin
    return foreign <= len(letters) / 2


def silent_clip():
    return [(np.zeros(int(22050 * SILENT_CLIP_SECONDS), dtype=np.float32), 22050)]


def synthesize(text, language_code):
    """Speech for one sentence: a list of (samples, sample_rate) clips."""
    health = failover.health()
    if health.should_try() or not local_tts.is_installed():
        try:
            clips = _sarvam(text, language_code)
        except requests.RequestException as e:
            health.failed(e)
            if not local_tts.is_installed():
                raise
            print(f"[DAS] Sarvam text-to-speech failed ({type(e).__name__}); using the offline voice.")
        else:
            health.usage.add_tts(len(text[:2500]))
            health.used("tts", "sarvam")
            return clips
    if health.local_speaker is None:
        health.local_speaker = local_tts.Speaker()
    clips = health.local_speaker.synthesize(text)
    health.used("tts", "piper")
    return clips


def _sarvam(text, language_code):
    lang = language_code if language_code in ("ml-IN", "en-IN") else "en-IN"
    r = requests.post(
        "https://api.sarvam.ai/text-to-speech",
        headers={
            "api-subscription-key": config.require_key("SARVAM_API_KEY"),
            "Content-Type": "application/json",
        },
        json={
            "text": text[:2500],
            "language_code": lang,
            "model": "bulbul:v3",
            "speaker": config.TTS_SPEAKER,
            "speech_sample_rate": 22050,
        },
        timeout=TIMEOUT_SECONDS,
    )
    r.raise_for_status()
    return [sf.read(io.BytesIO(base64.b64decode(clip)), dtype="float32") for clip in r.json()["audios"]]

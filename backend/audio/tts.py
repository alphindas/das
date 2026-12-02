"""Text to speech with Sarvam bulbul. One REST call per sentence."""

import base64
import io

import requests
import soundfile as sf

from backend import config


def synthesize(text, language_code):
    """Ask Sarvam for speech. Returns a list of (samples, sample_rate) clips."""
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
        timeout=20,
    )
    r.raise_for_status()
    return [sf.read(io.BytesIO(base64.b64decode(clip)), dtype="float32") for clip in r.json()["audios"]]

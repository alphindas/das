"""Speech to text with Sarvam saaras (English, Malayalam and mixed)."""

import io

import requests
import soundfile as sf

from backend import config


def speech_to_text(audio):
    """Return (transcript, language_code) for 16 kHz int16 audio."""
    buf = io.BytesIO()
    sf.write(buf, audio, config.SAMPLE_RATE, format="WAV", subtype="PCM_16")
    buf.seek(0)
    r = requests.post(
        "https://api.sarvam.ai/speech-to-text",
        headers={"api-subscription-key": config.require_key("SARVAM_API_KEY")},
        files={"file": ("command.wav", buf, "audio/wav")},
        data={"model": "saaras:v4", "language_code": "unknown"},
        timeout=30,
    )
    r.raise_for_status()
    body = r.json()
    return body.get("transcript", "").strip(), body.get("language_code") or "en-IN"

"""Speech to text: Sarvam saaras (English, Malayalam and mixed), with faster-whisper
(English only) taking over when Sarvam fails. See backend/audio/failover.py."""

import io

import requests
import soundfile as sf

from backend import config
from backend.audio import failover, local_stt

TIMEOUT_SECONDS = 10


def speech_to_text(audio, short_answer=False):
    """Return (transcript, language_code) for 16 kHz int16 audio.
    Raises local_stt.OfflineEnglishOnly when offline and the audio cannot be understood."""
    health = failover.health()
    error = None
    if health.should_try() or not local_stt.is_installed():
        try:
            result = _sarvam(audio)
        except requests.RequestException as e:
            health.failed(e)
            if not local_stt.is_installed():
                raise
            error = e
        else:
            health.usage.add_stt(len(audio) / config.SAMPLE_RATE)
            health.used("stt", "sarvam")
            return result
    if error is not None:
        print(f"[DAS] Sarvam speech-to-text failed ({type(error).__name__}); using the offline model.")
    health.used("stt", "whisper")
    return local_stt.transcribe(audio, short_answer), "en-IN"


def _sarvam(audio):
    buf = io.BytesIO()
    sf.write(buf, audio, config.SAMPLE_RATE, format="WAV", subtype="PCM_16")
    buf.seek(0)
    r = requests.post(
        "https://api.sarvam.ai/speech-to-text",
        headers={"api-subscription-key": config.require_key("SARVAM_API_KEY")},
        files={"file": ("command.wav", buf, "audio/wav")},
        data={"model": "saaras:v4", "language_code": "unknown"},
        timeout=TIMEOUT_SECONDS,
    )
    r.raise_for_status()
    body = r.json()
    return body.get("transcript", "").strip(), body.get("language_code") or "en-IN"

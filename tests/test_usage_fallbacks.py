"""Sarvam usage counting, the low-credit warning, and the offline voice taking over."""

from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest
import requests

from backend import config
from backend.audio import failover, local_models, local_stt, local_tts, stt, tts
from backend.observability.usage import SarvamUsage

AUDIO = np.zeros(config.SAMPLE_RATE * 2, dtype=np.int16)       # 2 seconds
CLIP = [(np.zeros(10, dtype=np.float32), 22050)]


# ---------------------------------------------------------------- counting
def test_usage_is_counted_per_day_priced_and_saved(tmp_path):
    today = [date(2026, 12, 3)]
    usage = SarvamUsage(tmp_path / "u.json", credits=100, since="2026-12-03", today=lambda: today[0])
    usage.add_stt(3600)               # 30 rupees
    usage.add_tts(10_000)             # 30 rupees
    assert usage.remaining() == pytest.approx(40) and not usage.is_low()
    today[0] = date(2026, 12, 4)
    usage.add_tts(7_000)              # 21 rupees
    assert usage.remaining() == pytest.approx(19) and usage.is_low() and not usage.is_empty()
    again = SarvamUsage(tmp_path / "u.json", credits=100, since="2026-12-04", today=lambda: today[0])
    assert again.remaining() == pytest.approx(79)            # only from the balance date on
    assert again.summary()["tts_chars_today"] == 7000


def test_without_a_balance_there_is_no_estimate():
    usage = SarvamUsage()
    usage.add_tts(10**9)
    assert usage.remaining() is None and not usage.is_low() and not usage.is_empty()


def test_out_of_credits_is_told_once_per_balance(tmp_path):
    first = SarvamUsage(tmp_path / "u.json", credits=1, since="2026-12-01")
    assert first.should_tell_out() and not first.should_tell_out()
    assert not SarvamUsage(tmp_path / "u.json", credits=1, since="2026-12-01").should_tell_out()
    assert SarvamUsage(tmp_path / "u.json", credits=500, since="2026-12-09").should_tell_out()


# ---------------------------------------------------------------- failover
def http_error(status, text=""):
    return requests.HTTPError(response=SimpleNamespace(status_code=status, text=text))


@pytest.fixture
def world(monkeypatch):
    """A fake Sarvam that can be broken, and fake local engines."""
    now = [0.0]
    sarvam = SimpleNamespace(error=None, calls=0)
    health = failover.SarvamHealth(SarvamUsage(), clock=lambda: now[0])
    monkeypatch.setattr(failover, "_health", health)

    def fake(result):
        def call(*args):
            sarvam.calls += 1
            if sarvam.error:
                raise sarvam.error
            return result
        return call
    monkeypatch.setattr(stt, "_sarvam", fake(("sarvam heard", "ml-IN")))
    monkeypatch.setattr(tts, "_sarvam", fake(CLIP))
    monkeypatch.setattr(local_stt, "is_installed", lambda: True)
    monkeypatch.setattr(local_tts, "is_installed", lambda: True)
    monkeypatch.setattr(local_stt, "transcribe", lambda audio, short=False: "whisper heard")
    monkeypatch.setattr(local_tts, "_speak", lambda path, text, speaker=None: [(text, path.name)])
    return SimpleNamespace(sarvam=sarvam, health=health, now=now)


def test_sarvam_is_used_and_counted_when_it_works(world):
    assert stt.speech_to_text(AUDIO) == ("sarvam heard", "ml-IN")
    assert tts.synthesize("Hello.", "en-IN") == CLIP
    summary = world.health.usage.summary()
    assert summary["stt_seconds_today"] == 2 and summary["tts_chars_today"] == 6
    assert not world.health.offline()


@pytest.mark.parametrize("error", [requests.ConnectionError(), requests.Timeout(), http_error(500),
                                   http_error(429), http_error(401)])
def test_a_failure_switches_to_offline_and_stays_for_five_minutes(world, error):
    world.sarvam.error = error
    assert stt.speech_to_text(AUDIO) == ("whisper heard", "en-IN")
    assert tts.synthesize("Hi.", "en-IN")[0][1] == "en_US-ljspeech-medium.onnx"
    assert world.health.offline() and world.sarvam.calls == 1          # TTS did not wait for Sarvam
    world.sarvam.error = None
    world.now[0] = failover.STICKY_SECONDS + 1
    assert stt.speech_to_text(AUDIO)[0] == "sarvam heard" and not world.health.offline()


def test_one_bad_request_falls_back_but_does_not_stick(world):
    world.sarvam.error = http_error(400, "bad input")
    assert tts.synthesize("Hi.", "en-IN")[0][1] == "en_US-ljspeech-medium.onnx"
    world.sarvam.error = None
    assert tts.synthesize("Hi.", "en-IN") == CLIP


@pytest.mark.parametrize("error", [http_error(402), http_error(429, '{"code": "insufficient_quota_error"}')])
def test_out_of_credits_is_announced_once(world, error):
    world.sarvam.error = error
    tts.synthesize("Hi.", "en-IN")
    tts.synthesize("Again.", "en-IN")
    assert world.health.out_of_credits
    assert world.health.take_announcements() == [failover.OUT_OF_CREDITS_TEXT]
    assert world.health.take_announcements() == []


def test_an_empty_estimate_goes_offline_without_calling_sarvam(world):
    world.health.usage = SarvamUsage(credits=0.0)
    assert tts.synthesize("Hi.", "en-IN")[0][1] == "en_US-ljspeech-medium.onnx"
    assert world.sarvam.calls == 0
    assert world.health.take_announcements() == [failover.OUT_OF_CREDITS_TEXT]


def test_without_the_offline_models_sarvam_errors_are_raised_as_before(world, monkeypatch):
    monkeypatch.setattr(local_stt, "is_installed", lambda: False)
    monkeypatch.setattr(local_tts, "is_installed", lambda: False)
    world.sarvam.error = requests.ConnectionError()
    for _ in range(2):                                    # still tried, even while "sticky"
        with pytest.raises(requests.ConnectionError):
            tts.synthesize("Hi.", "en-IN")
        with pytest.raises(requests.ConnectionError):
            stt.speech_to_text(AUDIO)
    assert world.sarvam.calls == 4 and world.health.take_announcements() == []


def test_the_english_only_sentence_is_said_once_per_offline_spell(world):
    assert world.health.english_only_message() == failover.ENGLISH_ONLY_TEXT
    assert world.health.english_only_message() == failover.ENGLISH_ONLY_TEXT     # not said yet
    world.health.english_only_was_said()
    assert world.health.english_only_message() is None
    world.health.used("stt", "whisper")
    world.health.used("stt", "sarvam")                    # Sarvam came back
    assert world.health.english_only_message() == failover.ENGLISH_ONLY_TEXT


# ---------------------------------------------------------------- the offline voices
def test_malayalam_text_uses_the_imasc_voice(world, monkeypatch, tmp_path):
    voice = tmp_path / "ml-multi-low.onnx"
    voice.write_bytes(b"x")
    monkeypatch.setattr(local_models, "ML_VOICE", voice)
    assert local_tts.Speaker().synthesize("ശരി.")[0][1] == "ml-multi-low.onnx"


def test_without_a_malayalam_voice_it_says_so_once(world, monkeypatch, tmp_path):
    monkeypatch.setattr(local_models, "ML_VOICE", tmp_path / "missing.onnx")
    speaker = local_tts.Speaker()
    assert speaker.synthesize("ശരി.")[0][0] == local_tts.NO_MALAYALAM_TEXT
    silent = speaker.synthesize("അതെ.")
    assert len(silent) == 1 and not silent[0][0].any()       # still queued, so it shows on screen


# ---------------------------------------------------------------- offline speech-to-text
def hear(monkeypatch, language, probs, text, logprob=-0.2, no_speech=0.1, ratio=1.2, short=False):
    """Fake the model: what it detected, and what it would write."""
    monkeypatch.setattr(local_stt, "_recognise", lambda audio: (
        probs.get("en", 0.0), probs.get("ml", 0.0), language, lambda: (text, logprob, no_speech, ratio)))
    return local_stt.transcribe(AUDIO, short)


def test_clear_english_is_written_down(monkeypatch):
    assert hear(monkeypatch, "en", {"en": 0.9}, "Open Notepad.") == "Open Notepad."
    # an accent detected as another language, but English is still quite likely
    assert hear(monkeypatch, "hi", {"hi": 0.5, "en": 0.4}, "Open Notepad.") == "Open Notepad."


@pytest.mark.parametrize("language, probs, text, extra", [
    ("ml", {"ml": 0.8, "en": 0.1}, "guess", {}),
    ("ta", {"ta": 0.7, "en": 0.05}, "guess", {}),
    ("en", {"en": 0.9}, "", {}),
    ("en", {"en": 0.9}, "mumble", {"logprob": -1.6}),
    ("en", {"en": 0.9}, "Okay.", {"no_speech": 0.9}),
    ("en", {"en": 0.9}, "the the the the", {"ratio": 3.5}),
])
def test_malayalam_empty_or_garbled_is_refused_not_guessed(monkeypatch, language, probs, text, extra):
    with pytest.raises(local_stt.OfflineEnglishOnly):
        hear(monkeypatch, language, probs, text, **extra)


@pytest.mark.parametrize("language, probs", [
    ("ja", {"ja": 0.4, "en": 0.17, "ml": 0.02}),     # what a Malayalam "venda" was detected as
    ("en", {"en": 0.6, "ml": 0.3}),                    # not clearly English
    ("hi", {"hi": 0.5, "en": 0.4}),
])
def test_only_clearly_english_audio_can_be_a_spoken_yes(monkeypatch, language, probs):
    with pytest.raises(local_stt.OfflineEnglishOnly):
        hear(monkeypatch, language, probs, "Okay.", short=True)
    assert hear(monkeypatch, "en", {"en": 0.96}, "Yes.", short=True) == "Yes."


def test_every_offline_recognition_logs_numbers_but_never_the_words(monkeypatch, capsys):
    hear(monkeypatch, "en", {"en": 0.9}, "my private words")
    with pytest.raises(local_stt.OfflineEnglishOnly, match="no speech"):
        hear(monkeypatch, "en", {"en": 0.9}, "my private words", no_speech=0.8)
    out = capsys.readouterr().out
    assert "2.0 s of audio" in out and "no_speech 0.80" in out and "refused (sounds like no speech)" in out
    assert "accepted" in out and "private" not in out


def test_refused_recordings_are_kept_only_when_asked_for(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "LOG_DIR", tmp_path)
    for debug, expected in ((False, 0), (True, local_stt.KEEP_RECORDINGS)):
        monkeypatch.setattr(config, "STT_DEBUG", debug)
        for _ in range(local_stt.KEEP_RECORDINGS + 2):
            with pytest.raises(local_stt.OfflineEnglishOnly):
                hear(monkeypatch, "ml", {"ml": 0.9}, "x")
        assert len(list(tmp_path.glob("offline_stt/*.wav"))) == expected


# ---------------------------------------------------------------- "I understand English only" is spoken
def test_the_english_only_sentence_is_really_played_once(monkeypatch, capsys):
    """The real Assistant, Turn and Player; only the sound card, mic and voice are fakes."""
    import threading
    import time as clock

    from backend import turn as turn_module
    from backend.audio import player as player_module
    from backend.observability.latency import TurnTimer
    from backend.voice_loop import Assistant
    from test_turn import FakeMic, FakeVad, FakeWake

    played = []

    class SoundCard:
        def __init__(self, callback=None, **kwargs):
            self.callback, self.stop_event, self.latency = callback, threading.Event(), 0.0

        def start(self):
            def run():
                out = np.zeros((441, 1), dtype=np.float32)
                while not self.stop_event.is_set():
                    self.callback(out, 441, None, None)
                    if out.any():
                        played.append(1)
                    clock.sleep(0.01)
            threading.Thread(target=run, daemon=True).start()

        def stop(self):
            self.stop_event.set()

        def close(self):
            pass

    spoken = []
    monkeypatch.setattr(player_module.sd, "OutputStream", SoundCard)
    monkeypatch.setattr(config, "BARGE_IN", "wake")
    monkeypatch.setattr(turn_module, "synthesize", lambda text, lang: (
        spoken.append(text) or [(np.full(2205, 0.1, dtype=np.float32), 22050)]))
    assistant = Assistant()
    assistant.agent = SimpleNamespace(history=[])
    assistant.mic, assistant.wake, assistant.vad = FakeMic(), FakeWake(), FakeVad()
    assistant.player = player_module.Player()
    sent = []
    assistant.send = sent.append
    for _ in range(3):
        assistant.say_english_only(TurnTimer())
    assert spoken == [failover.ENGLISH_ONLY_TEXT] and played          # once, and audible
    out = capsys.readouterr().out
    assert out.count("shown on screen only") == 2
    captions = [m["text"] for m in sent if m["type"] == "caption"]
    assert captions.count(failover.ENGLISH_ONLY_TEXT) >= 3


# ---------------------------------------------------------------- model download
def test_a_download_with_the_wrong_hash_is_not_installed(monkeypatch, tmp_path):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            pass

        def iter_content(self, size):
            return [b"not the model"]
    monkeypatch.setattr(local_models.requests, "get", lambda *a, **k: Response())
    with pytest.raises(RuntimeError):
        local_models.download("http://x", tmp_path / "model.bin", "0" * 64)
    assert list(tmp_path.iterdir()) == []


def test_every_pinned_hash_is_a_sha256():
    hashes = [h for _, _, h in local_models.FILES] + [local_models.ML_ARCHIVE_SHA256]
    assert all(len(h) == 64 and int(h, 16) >= 0 for h in hashes)

"""Tests for the mic queue and end-of-speech logic. No real microphone is used."""

import numpy as np
import pytest

from backend import config
from backend.audio import record

SPEECH, UNSURE, QUIET = 0.9, 0.4, 0.05


def feed(end, probability, seconds):
    """Feed one probability for this long. Returns True if it ever said 'finished'."""
    windows = int(round(seconds / end.WINDOW_SECONDS))
    return any([end.add(probability) for _ in range(windows)])


def make_end():
    return record.EndOfSpeech(threshold=0.5, silence_seconds=1.2)


def test_finishes_after_speech_then_enough_quiet():
    end = make_end()
    assert not feed(end, SPEECH, 1.0)
    assert not feed(end, QUIET, 1.0)
    assert feed(end, QUIET, 0.4)


def test_silence_alone_never_finishes():
    end = make_end()
    assert not feed(end, QUIET, 12)
    assert not end.heard_speech


def test_a_pause_in_the_middle_does_not_cut_you_off():
    end = make_end()
    feed(end, SPEECH, 1.0)
    assert not feed(end, QUIET, 0.9)
    assert not feed(end, SPEECH, 0.5)
    assert not feed(end, QUIET, 1.0)   # the quiet count restarted


def test_short_blip_is_not_speech():
    # for example the last bit of "Hey Jarvis", or a click
    end = make_end()
    feed(end, SPEECH, 0.1)
    assert not feed(end, QUIET, 3)
    assert not end.heard_speech


def test_scattered_blips_do_not_add_up():
    end = make_end()
    for _ in range(10):
        feed(end, SPEECH, 0.07)
        feed(end, QUIET, 0.3)
    assert not end.heard_speech


def test_unsure_scores_do_not_start_the_quiet_timer():
    end = make_end()
    feed(end, SPEECH, 1.0)
    assert not feed(end, UNSURE, 3)


def test_unsure_scores_keep_the_quiet_timer_running():
    end = make_end()
    feed(end, SPEECH, 1.0)
    feed(end, QUIET, 0.1)
    assert feed(end, UNSURE, 1.2)


def frame(value):
    return np.full((config.FRAME, 1), value, dtype=np.int16)


def test_mic_keeps_order_and_preroll():
    mic = record.Microphone()
    for i in range(20):
        mic._on_audio(frame(i), config.FRAME, None, None)
    read = [mic.read()[0] for _ in range(10)]
    assert read == list(range(10))
    # pre-roll holds only what was already read, so nothing is repeated later
    assert [f[0] for f in mic.recent()] == read[-record.PREROLL_FRAMES:]
    assert mic.read()[0] == 10


def test_mic_flush_forgets_old_audio():
    mic = record.Microphone()
    mic._on_audio(frame(1), config.FRAME, None, None)
    mic.read()
    mic._on_audio(frame(2), config.FRAME, None, None)
    mic.flush()
    assert mic.recent() == []
    with pytest.raises(record.MicError):
        mic.read(timeout=0.05)


def test_mic_drops_the_oldest_audio_when_full():
    mic = record.Microphone()
    for i in range(record.QUEUE_FRAMES + 5):
        mic._on_audio(frame(i), config.FRAME, None, None)
    assert mic.read()[0] == 5


@pytest.mark.skipif(not record.VAD_PATH.exists(), reason="silero model not downloaded yet")
def test_vad_scores_silence_and_noise_as_not_speech():
    vad = record.SileroVAD()
    noise = np.random.default_rng(0).normal(0, 1000, 16000 * 2).astype(np.int16)
    for audio in (np.zeros(16000, dtype=np.int16), noise):
        vad.reset()
        assert max(vad.probabilities(audio)) < 0.5


@pytest.mark.skipif(not record.VAD_PATH.exists(), reason="silero model not downloaded yet")
def test_vad_cuts_any_frame_size_into_512_sample_windows():
    vad = record.SileroVAD()
    counts = [len(vad.probabilities(np.zeros(1280, dtype=np.int16))) for _ in range(4)]
    assert counts == [2, 3, 2, 3]   # 5120 samples = exactly 10 windows

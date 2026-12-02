"""Turn logic with fake mic, wake model, LLM and TTS. No audio device or network."""

import threading
import time

import numpy as np
import pytest

from backend import config, turn as turn_module
from backend.audio.player import Player
from backend.observability.latency import TurnTimer
from backend.turn import Turn


class FakeMic:
    def __init__(self):
        self.flushed = False

    def read(self, timeout=2.0):
        time.sleep(0.01)
        return np.zeros(config.FRAME, dtype=np.int16)

    def flush(self):
        self.flushed = True


class FakeWake:
    """Scores high after `fire_after` seconds (never, if None)."""

    def __init__(self, fire_after=None):
        self.fire_after, self.started = fire_after, time.time()

    def reset(self):
        self.started = time.time()

    def predict(self, frame):
        late = self.fire_after is not None and time.time() - self.started >= self.fire_after
        return {"hey": 1.0 if late else 0.0}


class FakeVad:
    def reset(self):
        pass

    def probabilities(self, frame):
        return [0.0, 0.0]


class FakeAgent:
    def __init__(self, sentences, delay=0.0, fail=None):
        self.sentences, self.delay, self.fail = sentences, delay, fail
        self.history = []
        self.closed = False

    def add_user(self, text):
        self.history.append(("user", text))

    def add_assistant(self, text):
        self.history.append(("assistant", text))

    def stream_sentences(self, cancel, on_token=None, on_first_answer_token=None, **kwargs):
        try:
            if self.fail:
                raise self.fail
            on_first_answer_token()
            for s in self.sentences:
                if cancel.is_set():
                    return
                on_token()
                yield s
                time.sleep(self.delay)
        finally:
            self.closed = True


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(config, "BARGE_IN", "wake")
    monkeypatch.setattr(turn_module, "synthesize",
                        lambda text, lang: [(np.full(2205, 0.1, dtype=np.float32), 22050)])
    sent = []
    player = Player()

    # A fake speaker: consume the player 20 ms per 20 ms in the background.
    stop = threading.Event()

    def speaker():
        out = np.zeros((441, 1), dtype=np.float32)
        while not stop.is_set():
            player._on_audio(out, 441, None, None)
            time.sleep(0.02)
    t = threading.Thread(target=speaker, daemon=True)
    t.start()
    yield player, sent
    stop.set()
    t.join()


def make_turn(player, sent, agent, wake, tmp_path):
    timer = TurnTimer(tmp_path / "l.jsonl")
    return Turn(agent, player, FakeMic(), wake, FakeVad(), sent.append, timer, "en-IN",
                speech_end_at=time.perf_counter()), timer


def test_normal_turn_speaks_everything_and_keeps_full_reply(setup, tmp_path):
    player, sent = setup
    agent = FakeAgent(["First one.", "Second one."])
    t, timer = make_turn(player, sent, agent, FakeWake(), tmp_path)
    result = t.run("hello")
    assert not result.barge_in and result.error is None
    assert result.spoken == "First one. Second one."
    assert agent.history == [("user", "hello"), ("assistant", "First one. Second one.")]
    assert timer.counts["tts_calls"] == 2
    for stage in ("llm_first_token", "tts_first_audio", "total"):
        assert stage in timer.values
    states = [m["state"] for m in sent if m["type"] == "state"]
    assert states == ["thinking", "speaking"]
    captions = [m for m in sent if m["type"] == "caption"]
    assert captions[-1] == {"type": "caption", "who": "das", "text": "First one. Second one.",
                            "lang": "en-IN", "final": True}


def test_barge_in_stops_everything_and_history_keeps_only_what_was_spoken(setup, tmp_path):
    player, sent = setup
    agent = FakeAgent([f"Sentence number {i}." for i in range(50)], delay=0.1)
    t, timer = make_turn(player, sent, agent, FakeWake(fire_after=0.6), tmp_path)
    start = time.time()
    result = t.run("tell me a story")
    assert result.barge_in
    assert time.time() - start < 3
    assert player.is_idle()
    assert agent.closed
    assert not [th for th in threading.enumerate() if th.name in ("llm", "tts")]
    spoken = result.spoken
    assert 0 < len(spoken.split(".")) < 40                      # not all 50 sentences
    assert agent.history[-1] == ("assistant", spoken + "…")
    last_caption = [m for m in sent if m["type"] == "caption"][-1]
    assert last_caption["final"] is True and last_caption["text"] == spoken + "…"
    assert timer.extra["interrupted"] is True


def test_barge_in_before_anything_was_said_leaves_a_marker_in_history(setup, tmp_path):
    player, sent = setup
    agent = FakeAgent(["Never said."], delay=1)
    # The wake word fires immediately, before audio can start.
    t, _ = make_turn(player, sent, agent, FakeWake(fire_after=0.0), tmp_path)
    result = t.run("hi")
    assert result.barge_in
    assert agent.history[-1][0] == "assistant" and agent.history[-1][1].endswith("…")


def test_llm_error_is_reported_with_state_error_first(setup, tmp_path):
    player, sent = setup
    agent = FakeAgent([], fail=RuntimeError("boom"))
    t, _ = make_turn(player, sent, agent, FakeWake(), tmp_path)
    result = t.run("hi")
    assert isinstance(result.error, RuntimeError)
    kinds = [(m["type"], m.get("state")) for m in sent]
    assert kinds.index(("state", "error")) + 1 == kinds.index(("error", None))


def test_fixed_reply_skips_the_llm_and_the_history(setup, tmp_path):
    player, sent = setup
    agent = FakeAgent(["should not be used"])
    t, _ = make_turn(player, sent, agent, FakeWake(), tmp_path)
    result = t.run(fixed_reply="Approved. Nothing was sent.")
    assert result.spoken == "Approved. Nothing was sent."
    assert agent.history == []


def test_voice_barge_in_needs_speech_in_a_row(setup, tmp_path, monkeypatch):
    player, sent = setup
    monkeypatch.setattr(config, "BARGE_IN", "voice")
    agent = FakeAgent([f"Sentence {i}." for i in range(50)], delay=0.1)
    t, _ = make_turn(player, sent, agent, FakeWake(), tmp_path)

    class SpeakingVad(FakeVad):
        def __init__(self):
            self.calls = 0

        def probabilities(self, frame):
            self.calls += 1
            return [0.9, 0.9] if self.calls > 5 else [0.0, 0.0]   # 5 quiet frames, then talking
    t.vad = SpeakingVad()
    assert t.run("hi").barge_in

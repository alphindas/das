import threading
from types import SimpleNamespace

import numpy as np

from backend.audio import player as player_module
from backend.audio.player import Player
from backend.brain.sentences import SentenceSplitter


def split_all(pieces):
    splitter = SentenceSplitter()
    out = []
    for piece in pieces:
        out += splitter.feed(piece)
    rest = splitter.flush()
    return out + ([rest] if rest else [])


def test_splits_sentences_even_when_text_arrives_in_tiny_pieces():
    text = "Hello there. How are you? I am fine!"
    assert split_all(list(text)) == ["Hello there.", "How are you?", "I am fine!"]


def test_sentence_is_held_until_the_next_character_arrives():
    splitter = SentenceSplitter()
    assert splitter.feed("Hello there.") == []     # might be the start of "3.5"
    assert splitter.feed(" Next") == ["Hello there."]


def test_decimals_urls_and_abbreviations_stay_together():
    assert split_all(["It costs 3.5 rupees. See example.com now."]) == [
        "It costs 3.5 rupees.", "See example.com now."]
    assert split_all(["Dr. Das is here. Hi!"]) == ["Dr. Das is here.", "Hi!"]


def test_malayalam_sentences_and_markdown_removal():
    assert split_all(["ഉണ്ട്, ഇന്ന് മൂന്ന് മെയിൽ ഉണ്ട്. ഒന്ന് **ഇന്റർവ്യൂ** ആണ്."]) == [
        "ഉണ്ട്, ഇന്ന് മൂന്ന് മെയിൽ ഉണ്ട്.", "ഒന്ന് ഇന്റർവ്യൂ ആണ്."]


def test_flush_returns_unfinished_text_once():
    splitter = SentenceSplitter()
    splitter.feed("No full stop here")
    assert splitter.flush() == "No full stop here"
    assert splitter.flush() is None


# ---- the agent: reasoning is never used, cancel stops the stream ----
def fake_chunk(content=None, reasoning=None):
    delta = SimpleNamespace(content=content, reasoning=reasoning)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


class FakeStream:
    def __init__(self, chunks, on_chunk=None):
        self.chunks, self.on_chunk, self.closed = chunks, on_chunk, False

    def __iter__(self):
        for i, chunk in enumerate(self.chunks):
            if self.on_chunk:
                self.on_chunk(i)
            yield chunk

    def close(self):
        self.closed = True


def make_agent(stream):
    from backend.brain import agent as agent_module
    agent = agent_module.Agent.__new__(agent_module.Agent)
    agent.history = []
    agent.groq = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(
        create=lambda **kwargs: stream)))
    return agent


def test_agent_streams_sentences_and_never_returns_reasoning():
    stream = FakeStream([
        fake_chunk(reasoning="SECRET THOUGHT"),
        fake_chunk(content="Hi there. "),
        fake_chunk(reasoning="more secret"),
        fake_chunk(content="All good."),
    ])
    agent = make_agent(stream)
    tokens, firsts = [], []
    out = list(agent.stream_sentences(threading.Event(),
                                      lambda: tokens.append(1), lambda: firsts.append(1)))
    assert out == ["Hi there.", "All good."]
    assert len(tokens) == 4 and len(firsts) == 1
    assert stream.closed


def test_agent_stops_and_closes_when_cancelled():
    cancel = threading.Event()
    stream = FakeStream(
        [fake_chunk(content="One. "), fake_chunk(content="Two. "), fake_chunk(content="Three. ")],
        on_chunk=lambda i: cancel.set() if i == 1 else None)
    agent = make_agent(stream)
    assert list(agent.stream_sentences(cancel)) == ["One."]
    assert stream.closed


# ---- the player ----
def run_block(player, frames=player_module.BLOCK):
    out = np.zeros((frames, 1), dtype=np.float32)
    player._on_audio(out, frames, None, None)
    return out[:, 0]


def test_player_plays_in_order_and_notes_what_started():
    p = Player()
    p.add("one", [(np.full(300, 0.5, dtype=np.float32), 22050)])
    p.add("two", [(np.full(300, 0.25, dtype=np.float32), 22050)])
    first = run_block(p)
    assert first[0] == 0.5 and first[400] == 0.25      # moved on to the next clip
    assert p.spoken_texts() == ["one", "two"]
    assert p.first_audio_at is not None
    run_block(p)
    assert p.is_idle()


def test_player_stop_gives_silence_in_the_very_next_block():
    p = Player()
    p.add("long", [(np.full(22050, 0.5, dtype=np.float32), 22050)])
    run_block(p)
    p.stop()
    assert not run_block(p).any()
    assert p.is_idle() and p.level == 0.0


def test_player_resamples_other_rates():
    p = Player()
    p.add("x", [(np.zeros(16000, dtype=np.float32), 16000)])
    assert len(p._clips[0][1]) == 22050

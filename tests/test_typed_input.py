"""Typing to DAS. Fake mic, wake model, LLM and speech; no audio device, no network."""

import json
import threading
import time

import numpy as np
import pytest

from backend import config, turn as turn_module, voice_loop
from backend.audio.player import Player
from backend.audio.tts import language_of, speakable
from backend.audio.wake import wait_for_wake_word
from backend.brain import router
from backend.brain.live_state import without_old_answers
from backend.brain.meanings import asked_word, meaning_note
from backend.brain.prompts import build_system_prompt, build_time_note
from backend.observability.latency import TurnTimer
from backend.safety.approve import ApprovalGate
from backend.storage import everyday_db
from backend.tools.base import Tool
from backend.tools.executor import Executor
from backend.turn import Turn
from backend.ui_server import UiServer
from tests.test_turn import FakeAgent, FakeMic, FakeVad, FakeWake


# ---------- the message from the UI ----------
def test_the_text_message_is_checked():
    got = []
    server = UiServer(on_approve=None, waiting_approvals=list, get_levels=None,
                      on_text=lambda text, speak: got.append((text, speak)))
    send = lambda message: server._handle_message(json.dumps(message))
    send({"type": "text", "text": "  hello  "})
    send({"type": "text", "text": "hi", "speak": True})
    send({"type": "text", "text": "hi", "speak": "yes"})                  # only true is true
    send({"type": "text", "text": "   "})
    send({"type": "text", "text": 5})
    send({"type": "text", "text": "x" * (config.MAX_TYPED_CHARS + 1)})
    assert got == [("hello", False), ("hi", True), ("hi", False)]
    UiServer(on_approve=None, waiting_approvals=list, get_levels=None)._handle_message(
        json.dumps({"type": "text", "text": "nobody listens"}))


# ---------- waking the voice loop ----------
class IdleMic(FakeMic):
    def enter_idle(self):
        pass

    def leave_idle(self):
        pass


def test_typing_ends_the_wait_for_the_wake_word():
    event = threading.Event()
    threading.Timer(0.1, event.set).start()
    began = time.time()
    assert wait_for_wake_word(FakeWake(), IdleMic(), interrupt=voice_loop.AnyEvent(threading.Event(), event)) is None
    assert time.time() - began < 2


def make_assistant(monkeypatch):
    assistant = voice_loop.Assistant()
    answered, sent = [], []
    assistant.send = sent.append
    assistant.mic, assistant.wake = IdleMic(), FakeWake()
    monkeypatch.setattr(assistant, "respond",
                        lambda timer, text, lang, speech_end_at, **kw: answered.append((text, lang, speech_end_at, kw))
                        or (False, None))
    return assistant, answered, sent


def test_a_typed_request_is_answered_in_order(monkeypatch):
    assistant, answered, sent = make_assistant(monkeypatch)
    assistant.typed_input("what's the time", False)
    assistant.typed_input("സമയം എത്ര?", True)
    assistant.one_round(False, None)
    assert assistant.typed_event.is_set()                       # one is still waiting
    assistant.one_round(False, None)
    assert not assistant.typed_event.is_set()
    assert answered == [("what's the time", "en-IN", None, {"typed": True, "silent": True}),
                        ("സമയം എത്ര?", "ml-IN", None, {"typed": True, "silent": False})]
    assert {"type": "caption", "who": "user", "text": "what's the time", "lang": "en-IN", "final": True} in sent


def test_typing_while_dasleeps_is_picked_up(monkeypatch):
    assistant, answered, _ = make_assistant(monkeypatch)
    threading.Timer(0.1, assistant.typed_input, ("hello", False)).start()
    assistant.one_round(False, None)
    assert [a[0] for a in answered] == ["hello"]


def test_only_a_few_wait(monkeypatch):
    assistant, _, _ = make_assistant(monkeypatch)
    for n in range(voice_loop.MAX_TYPED_WAITING + 2):
        assistant.typed_input(str(n), False)
    assert assistant.typed.qsize() == voice_loop.MAX_TYPED_WAITING


# ---------- the silent turn ----------
@pytest.fixture
def quiet(monkeypatch):
    """Any speech or any speaker use is a failure."""
    monkeypatch.setattr(config, "BARGE_IN", "wake")

    def no_speech(*args):
        raise AssertionError("a silent turn must not use text-to-speech")

    monkeypatch.setattr(turn_module, "synthesize", no_speech)
    player = Player()
    player.start = no_speech
    return player


def make_turn(player, agent, tmp_path, **kwargs):
    sent = []
    turn = Turn(agent, player, FakeMic(), FakeWake(), FakeVad(), sent.append,
                TurnTimer(tmp_path / "l.jsonl"), "en-IN", **kwargs)
    return turn, sent


def test_a_silent_reply_is_shown_and_kept(quiet, tmp_path):
    agent = FakeAgent(["First one.", "Second one."])
    turn, sent = make_turn(quiet, agent, tmp_path, silent=True)
    result = turn.run("hello")
    assert result.error is None and result.spoken == "First one. Second one."
    captions = [m for m in sent if m["type"] == "caption"]
    assert captions[-1] == {"type": "caption", "who": "das", "text": "First one. Second one.",
                            "lang": "en-IN", "final": True}
    assert agent.history[-1] == ("assistant", "First one. Second one.")
    assert not any(m.get("state") == "speaking" for m in sent)


class SendingAgent(FakeAgent):
    def stream_sentences(self, cancel, on_token=None, on_first_answer_token=None, executor=None, ctx=None):
        on_first_answer_token()
        yield executor.run_call("act", "{}", ctx)


@pytest.mark.parametrize("ok, expected", [(True, "done"), (False, "The user said no")])
def test_a_silent_approval_is_answered_by_the_button(quiet, tmp_path, ok, expected):
    tool = Tool(name="act", group="g", risk="external", icon="pc", func=lambda: "done", description="",
                parameters={"type": "object", "properties": {}}, describe=lambda a: "do it")
    sent = []
    gate = ApprovalGate(sent.append)
    turn, _ = make_turn(quiet, SendingAgent([]), tmp_path, silent=True, gate=gate, executor=Executor([tool]))

    def press():
        while not gate.waiting():
            time.sleep(0.01)
        time.sleep(0.1)                       # the voice thread must not answer or speak meanwhile
        gate.resolve(gate.waiting()[0]["id"], ok)

    threading.Thread(target=press, daemon=True).start()
    assert expected in turn.run("do it").spoken


class AlarmAgent(FakeAgent):
    def stream_sentences(self, cancel, on_token=None, on_first_answer_token=None, executor=None, ctx=None):
        on_first_answer_token()
        self.result = executor.run_call("set_alarm", json.dumps({"time": "7:00", "ampm": "unknown"}), ctx)
        return
        yield


# ---------- "morning or evening?" as buttons (the clock says Thursday 3 PM) ----------
def run_alarm(quiet, tmp_path, press, said="set an alarm for 7"):
    """press(gate, question_id): what the user does with the card."""
    sent = []
    gate = ApprovalGate(sent.append)
    agent = AlarmAgent([])
    turn, _ = make_turn(quiet, agent, tmp_path, silent=True, gate=gate, executor=Executor())

    def user():
        while not gate.waiting():
            time.sleep(0.01)
        time.sleep(0.1)
        press(gate, gate.waiting()[0]["id"])

    threading.Thread(target=user, daemon=True).start()
    result = turn.run(said)
    card = next(m for m in sent if m["type"] == "approval")
    return agent, result, turn, card, sent


@pytest.mark.parametrize("value, due", [("morning", "2026-12-04T07:00"), ("evening", "2026-12-03T19:00")])
def test_a_silent_turn_asks_with_two_buttons(quiet, tmp_path, clock, value, due):
    _, result, turn, card, sent = run_alarm(quiet, tmp_path, lambda gate, i: gate.choose(i, value))
    assert card["text"] == "7 in the morning or the evening?"
    assert card["choices"] == [{"value": "morning", "label": "Morning"}, {"value": "evening", "label": "Evening"}]
    assert [row["due_at"][:16] for row in everyday_db.alerts("pending")] == [due]
    assert {"type": "approval_resolved", "id": card["id"], "ok": True, "choice": value} in sent
    assert result.error is None and not turn.ctx.end_reply        # the model then confirms it


@pytest.mark.parametrize("press", [
    lambda gate, i: gate.resolve(i, False),     # Cancel, or no answer in time
    lambda gate, i: gate.resolve(i, True),      # "yes" never picks one (an old UI's Approve)
], ids=["cancel", "approve"])
def test_without_a_choice_no_alarm_is_set(quiet, tmp_path, clock, press):
    agent, result, turn, _, _ = run_alarm(quiet, tmp_path, press)
    assert everyday_db.alerts("pending") == []
    assert result.spoken == "I didn't set the alarm." and turn.ctx.end_reply
    assert agent.result.startswith("Error")


def test_malayalam_buttons(quiet, tmp_path, clock):
    _, _, _, card, _ = run_alarm(quiet, tmp_path, lambda gate, i: gate.choose(i, "morning"),
                                 said="7 മണിക്ക് അലാറം വെക്കൂ")
    assert [c["label"] for c in card["choices"]] == ["രാവിലെ", "വൈകുന്നേരം"]


def test_the_gate_only_takes_what_was_offered():
    sent = []
    gate = ApprovalGate(sent.append)
    choices = [{"value": "morning", "label": "Morning"}]
    question = gate.begin("Which?", choices=choices)
    assert gate.waiting() == [{"id": question, "text": "Which?", "choices": choices}]   # after a reconnect
    assert not gate.choose(question, "night") and not gate.choose("nope", "morning")
    assert gate.is_open(question)
    threading.Timer(0.05, gate.choose, (question, "morning")).start()
    assert gate.wait_choice(question) == "morning"
    assert not gate.choose(question, "morning")                      # once only

    ordinary = gate.begin("Send it?")
    assert not gate.choose(ordinary, "morning") and gate.is_open(ordinary)
    assert gate.wait(ordinary, timeout=0.2) is False                 # a choice cannot approve

    unanswered = gate.begin("Which?", choices=choices)
    assert gate.wait_choice(unanswered, timeout=0.2) is None


def test_the_choose_message_is_checked():
    got = []
    server = UiServer(on_approve=None, waiting_approvals=list, get_levels=None,
                      on_choose=lambda i, value: got.append((i, value)))
    for message in ({"id": "a", "value": "morning"}, {"id": 1, "value": "morning"},
                    {"id": "a", "value": True}, {"id": "a"}):
        server._handle_message(json.dumps({"type": "choose", **message}))
    assert got == [("a", "morning")]


# ---------- a line said after the model's reply (the date of an exchange rate) ----------
class RateAgent(FakeAgent):
    """Calls two conversions, then answers without any date."""

    def stream_sentences(self, cancel, on_token=None, on_first_answer_token=None, executor=None, ctx=None):
        ctx.say_after("That's the rate of 5 December.")
        ctx.say_after("That's the rate of 5 December.")
        on_first_answer_token()
        yield "100 dirhams is about 2,534 rupees."


def test_the_date_follows_the_reply_once_and_is_not_remembered(quiet, tmp_path):
    agent = RateAgent([])
    turn, _ = make_turn(quiet, agent, tmp_path, silent=True)
    result = turn.run("100 dirhams in rupees")
    assert result.spoken == "100 dirhams is about 2,534 rupees. That's the rate of 5 December."
    assert agent.history[-1] == ("assistant", "100 dirhams is about 2,534 rupees.")


# ---------- the voice for each sentence, and translation ----------
def test_the_voice_follows_the_sentence():
    assert language_of("ബസ് സ്റ്റാൻഡ് എവിടെയാണ്?", "en-IN") == "ml-IN"
    assert language_of("It means thank you.", "ml-IN") == "en-IN"
    assert language_of("9:07", "ml-IN") == "ml-IN"


def test_other_scripts_are_not_spoken():
    assert speakable("Hello there.") and speakable("ça va très bien") and speakable("നന്ദി")
    assert speakable("123.") and speakable("The Hindi word नमस्ते means hello.")
    assert not speakable("बस स्टैंड कहाँ है?") and not speakable("أين محطة الحافلات؟")


def test_an_unspeakable_sentence_is_only_shown(monkeypatch, tmp_path):
    spoken = []
    monkeypatch.setattr(config, "BARGE_IN", "wake")
    monkeypatch.setattr(turn_module, "synthesize",
                        lambda text, lang: spoken.append((text, lang)) or [(np.zeros(441, dtype=np.float32), 22050)])
    player = Player()
    stop = threading.Event()

    def play():
        out = np.zeros((441, 1), dtype=np.float32)
        while not stop.is_set():
            player._on_audio(out, 441, None, None)
            time.sleep(0.005)

    thread = threading.Thread(target=play, daemon=True)
    thread.start()
    turn, _ = make_turn(player, FakeAgent(["I've written it on screen.", "बस स्टैंड कहाँ है?"]), tmp_path)
    result = turn.run("say where is the bus stand in hindi")
    stop.set()
    thread.join()
    assert [text for text, _ in spoken] == ["I've written it on screen."]
    assert "बस" in result.spoken


@pytest.mark.parametrize("text", [
    "Translate 'where is the bus stand' to Malayalam", "How do you say thank you in Tamil?",
    "What does നന്ദി mean?", "ഇത് ഇംഗ്ലീഷിൽ എങ്ങനെ പറയും?", "'Good night' മലയാളത്തിൽ പറയൂ",
])
def test_translations_go_to_the_big_model_with_their_own_language_line(text):
    assert router.pick_route(text) == (router.BIG, "translation")
    assert "translation or the meaning" in build_time_note(text)


def test_ordinary_requests_are_not_translations():
    for text in ("Open Notepad", "What's the time?", "ക്രോം തുറക്കൂ"):
        assert router.pick_route(text)[0] == router.SMALL
        assert "translation" not in build_time_note(text)


def test_the_prompt_says_to_give_the_malayalam_meaning_first():
    for route in (router.SMALL, router.BIG):
        assert "give its Malayalam meaning first" in build_system_prompt(route)
    assert router.pick_route('What does "nandhi" mean?') == (router.BIG, "translation")


@pytest.mark.parametrize("text, word, script", [
    ("What does Nandi mean?", "nandi", "നന്ദി"), ('What does "nandhi" mean?', "nandhi", "നന്ദി"),
    ("what does the word sheri mean", "sheri", "ശരി"), ("What is the meaning of venda?", "venda", "വേണ്ട"),
    ("What's the meaning of kollam in English?", "kollam", "കൊള്ളാം"),
])
def test_a_malayalam_word_in_english_letters_gets_its_meaning(text, word, script):
    assert asked_word(text) == word
    note = build_time_note(text)
    assert script in note and "Answer in English" in note


@pytest.mark.parametrize("text", ["What does kollam mean?", "What is the meaning of Kollam?"])
def test_kollam_is_both_good_and_the_city(text):
    note = meaning_note(text)
    assert "കൊള്ളാം means: nice, good" in note and "കൊല്ലം is Kollam, a city in Kerala" in note
    assert "Say both" in note


def test_other_words_and_other_questions():
    assert "may be a Malayalam word" in meaning_note("What does poocha mean?")
    for text in ("What does that mean?", "What does നന്ദി mean?", "What do you mean by that?",
                 "What does the second email say?", "I mean it"):
        assert meaning_note(text) == "", text


def test_an_earlier_wrong_meaning_is_not_sent_again():
    history = [{"role": "user", "content": "Open Chrome"}, {"role": "assistant", "content": "Done."},
               {"role": "user", "content": "What does Nandi mean?"},
               {"role": "assistant", "content": "A Sanskrit name."},
               {"role": "user", "content": 'What does "nandhi" mean?'}]
    assert without_old_answers(history) == history[:2] + history[-1:]


def test_read_aloud_goes_to_the_big_model():
    assert router.pick_route("read it out loud")[0] == router.BIG

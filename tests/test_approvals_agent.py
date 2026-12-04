"""Spoken answers, the approval flow inside a turn, and the agent's tool loop."""

import json
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from backend import alert_text
from backend import config, turn as turn_module
from backend.audio import player as player_module
from backend.brain import agent as agent_module
from backend.brain.agent import Agent
from backend.safety.approve import ApprovalGate, parse_answer
from backend.tools import reminders
from backend.tools.alarm_time import clarify_alarm
from backend.tools.base import Tool
from backend.tools.executor import Executor, ToolContext
from test_turn import FakeMic, FakeVad, FakeWake, make_turn
from backend.observability.latency import TurnTimer


# ---------------------------------------------------------------- parse_answer
@pytest.mark.parametrize("text", [
    "yes", "Yes.", "YEAH", "yep", "Okay!", "ok", "haan", "Sheri.", "shari", "ശരി", "ശരി.", "അതെ", "athe",
    "yes please", "yes, yes", "haan sheri", "okay do it"])
def test_yes_answers(text):
    assert parse_answer(text) == "yes"


@pytest.mark.parametrize("text", [
    "no", "No.", "nope", "cancel", "stop", "venda", "വേണ്ട", "വേണ്ട.", "illa", "ഇല്ല", "don't",
    "no no no", "cancel that"])
def test_no_answers(text):
    assert parse_answer(text) == "no"


@pytest.mark.parametrize("text", [
    "", "   ", "...", "maybe", "what", "hmm", "yes no", "no, yes", "not okay", "sheri venda", "ശരി വേണ്ട",
    "yes I think so but not sure about it", "the weather is nice today", "open the calculator"])
def test_unclear_answers(text):
    assert parse_answer(text) == "unclear"


# ---------------------------------------------------------------- the gate
def test_first_answer_wins_between_button_and_voice():
    sent = []
    gate = ApprovalGate(sent.append)
    approval_id = gate.begin("Send it?")
    assert gate.resolve(approval_id, True) is True       # the button
    assert gate.resolve(approval_id, False) is False     # a late spoken "no" is ignored
    assert gate.wait(approval_id, timeout=0.1) is False  # already settled: nothing left to wait for
    assert [m["type"] for m in sent] == ["state", "approval", "approval_resolved"]


def test_wait_returns_the_answer_and_cancel_means_no():
    gate = ApprovalGate(lambda m: None)
    approval_id = gate.begin("x")
    threading.Timer(0.2, lambda: gate.resolve(approval_id, True)).start()
    assert gate.wait(approval_id, timeout=3) is True
    approval_id = gate.begin("y")
    cancel = threading.Event()
    threading.Timer(0.2, cancel.set).start()
    assert gate.wait(approval_id, timeout=3, cancel=cancel) is False
    assert not gate.is_open(approval_id)


# ---------------------------------------------------------------- the whole approval inside a turn
class Recorder:
    """Puts everything that happens, in order, on one list, so order can be asserted."""
    def __init__(self):
        self.events = []
        self.trimmed = []        # the "keep only the newest N seconds" values
        self.answer_delay = 0.0  # how long the (fake) user takes to answer


@pytest.fixture
def world(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "BARGE_IN", "wake")
    rec = Recorder()

    class FakeStream:
        def __init__(self, **kwargs):
            pass

        def start(self):
            rec.events.append("speaker-open")

        def stop(self):
            pass

        def close(self):
            rec.events.append("speaker-closed")

    monkeypatch.setattr(player_module.sd, "OutputStream", FakeStream)
    monkeypatch.setattr(turn_module, "synthesize", lambda text, lang: (
        rec.events.append(f"say:{text}") or [(np.full(2205, 0.1, dtype=np.float32), 22050)]))
    real_sleep = time.sleep      # make the waits in turn.py short, without touching the global time.sleep
    monkeypatch.setattr(turn_module, "time", SimpleNamespace(
        sleep=lambda s: real_sleep(min(s, 0.01)), monotonic=time.monotonic, perf_counter=time.perf_counter))

    player = player_module.Player()
    stop = threading.Event()

    def speaker():                     # a fake sound card that plays only while the stream is open
        out = np.zeros((441, 1), dtype=np.float32)
        while not stop.is_set():
            if player._stream is not None:
                player._on_audio(out, 441, None, None)
            time.sleep(0.02)
    threading.Thread(target=speaker, daemon=True).start()

    class Mic(FakeMic):
        def flush(self):
            rec.events.append("mic-flushed")

        def keep_recent(self, seconds):
            rec.events.append("mic-trimmed")
            rec.trimmed.append(seconds)
            return (0.08, 0.5)

    answers = []

    def fake_record(mic, vad, preroll=None, max_seconds=None, should_stop=None, stats=None, **kwargs):
        rec.events.append("listening")
        assert not player.is_open(), "the speaker must be closed while DAS listens"
        time.sleep(rec.answer_delay)
        if stats is not None:
            stats.update(peak=0.9, windows=20, speech_windows=6)
        if not answers:
            return None
        said = answers.pop(0)
        if said == "SILENCE":
            return None
        return np.zeros(1600, dtype=np.int16), 1.0

    heard = []

    def fake_stt(audio, short_answer=False):
        text = heard.pop(0)
        return text, "en-IN"

    monkeypatch.setattr(turn_module, "record_command", fake_record)
    monkeypatch.setattr(turn_module, "speech_to_text", fake_stt)

    ran, sent = [], []
    tools = [
        # The real AM/PM question, in front of a fake alarm that records the time it was given.
        Tool(name="alarm", group="reminders", risk="local", icon="pc",
             func=lambda at, repeat="once": ran.append(at) or "set", description="",
             parameters={"type": "object", "properties": {}},
             clarify=lambda a, ctx: clarify_alarm({"time": "7:00"}, ctx),
             describe=lambda a: "Set an alarm"),
        Tool(name="read_page", group="web", risk="read", icon="browser", func=lambda: "page text",
             description="", parameters={"type": "object", "properties": {}}, describe=lambda a: "Read",
             untrusted_output=True, source=lambda a: "page"),
        Tool(name="open_app", group="pc", risk="local", icon="pc", func=lambda: ran.append("open_app") or "opened",
             description="", parameters={"type": "object", "properties": {}},
             describe=lambda a: "Open Notepad"),
        Tool(name="send_mail", group="mail", risk="external", icon="mail",
             func=lambda: ran.append("send_mail") or "sent", description="",
             parameters={"type": "object", "properties": {}},
             describe=lambda a: "Send email to Rahul about the meeting"),
    ]

    class ToolAgent:
        """Says one sentence, then runs the listed tool calls like the real agent would."""
        def __init__(self, calls, intro=True):
            self.calls, self.history, self.results, self.intro = calls, [], [], intro

        def add_user(self, t):
            self.history.append(("user", t))

        def add_assistant(self, t):
            self.history.append(("assistant", t))

        def stream_sentences(self, cancel, on_token=None, on_first_answer_token=None, executor=None, ctx=None):
            on_first_answer_token()
            if self.intro:
                yield "Working on it."
            for name in self.calls:
                self.results.append(executor.run_call(name, "{}", ctx, cancel))
            yield "All finished."

    def run(calls, voice, buttons=None, intro=True, extra_tools=()):
        """voice: list of what the user says (or "SILENCE"). Returns (result, agent, gate, sent)."""
        answers.extend(voice)
        heard.extend(v for v in voice if v != "SILENCE")
        gate = ApprovalGate(sent.append)
        agent = ToolAgent(calls, intro)
        t, timer = make_turn(player, sent, agent, FakeWake(), tmp_path)
        t.mic = Mic()
        t.gate, t.executor = gate, Executor(tools + list(extra_tools))
        t.ctx = ToolContext(timer, sent.append, t._tool_state, t.ask_approval)
        t.ctx.ask_short = t.ask_short
        agent.ctx = t.ctx
        if buttons:
            def press():
                while not gate.waiting():
                    time.sleep(0.005)
                time.sleep(buttons[1])
                gate.resolve(gate.waiting()[0]["id"], buttons[0])
            threading.Thread(target=press, daemon=True).start()
        player.start()            # voice_loop opens the speaker before every turn
        result = t.run("do it")
        player.close()
        return result, agent, gate, timer

    def alert_turn(voice):
        """A turn with no LLM, as voice_loop makes it after a ring."""
        answers.extend(voice)
        heard.extend(v for v in voice if v != "SILENCE")
        t, _ = make_turn(player, sent, ToolAgent([]), FakeWake(), tmp_path)
        t.mic = Mic()
        return t

    yield SimpleNamespace(run=run, rec=rec, ran=ran, sent=sent, player=player, alert_turn=alert_turn)
    stop.set()


def test_external_action_says_what_it_will_do_then_listens_with_the_speaker_closed(world):
    result, agent, gate, timer = world.run(["send_mail"], ["ശരി"])
    assert world.ran == ["send_mail"]
    events = world.rec.events
    question = "say:Send email to Rahul about the meeting?"
    # order: DAS finishes its own sentence, asks the question, THEN the speaker closes, the audio
    # captured while DAS was talking is dropped, and only then does it listen
    assert events.index("say:Working on it.") < events.index(question)
    asked = events.index(question)
    closed = events.index("speaker-closed", asked)
    trimmed = events.index("mic-trimmed", closed)
    listening = events.index("listening", trimmed)
    assert asked < closed < trimmed < listening
    assert "mic-flushed" not in events[closed:listening]        # an early answer is NOT thrown away
    assert agent.results == ["sent"]
    assert result.spoken.startswith("Working on it. Send email to Rahul about the meeting?")
    assert timer.counts["stt_calls"] == 1 and timer.values["approval_wait"] > 0


@pytest.mark.parametrize("voice", [["yes"], ["no"], ["what", "yes"]])
def test_approval_questions_are_not_kept_as_das_words_in_history(world, voice):
    result, agent, *_ = world.run(["send_mail"], list(voice))
    question = "Send email to Rahul about the meeting?"
    assert question in result.spoken                      # still said and shown
    remembered = [text for role, text in agent.history if role == "assistant"]
    assert remembered == ["Working on it. All finished."]


def test_cancel_alarm_question_and_say_yes_or_no_are_not_kept_in_history(world):
    # the real wording of cancel_reminder's question, in front of a fake action
    cancel_tool = next(t for t in reminders.TOOLS if t.name == "cancel_reminder")
    fake = Tool(name="cancel", group="reminders", risk="external", icon="pc", func=lambda: "Cancelled.",
                description="", parameters={"type": "object", "properties": {}},
                describe=lambda a: cancel_tool.describe({"what": "alarm at 7:00 AM"}))
    result, agent, *_ = world.run(["cancel"], ["what", "yes"], extra_tools=[fake])
    assert "Cancel the alarm at 7:00 AM?" in result.spoken and "Please say yes or no." in result.spoken
    remembered = [text for role, text in agent.history if role == "assistant"]
    assert remembered == ["Working on it. All finished."]


def test_spoken_no_cancels_and_the_model_hears_it(world):
    result, agent, *_ = world.run(["send_mail"], ["venda"])
    assert world.ran == []
    assert agent.results[0].startswith("The user said no")


def test_unclear_answer_asks_again_once_then_yes_works(world):
    world.run(["send_mail"], ["hmm"])
    assert world.ran == [] and world.rec.events.count("say:Please say yes or no.") == 1


def test_unclear_then_yes(world):
    # the fake STT returns the queued sentences in order: first unclear, then a yes
    world.run(["send_mail"], ["what", "yes"])
    assert world.ran == ["send_mail"]
    assert world.rec.events.count("say:Please say yes or no.") == 1


def test_unclear_twice_means_no(world):
    result, agent, *_ = world.run(["send_mail"], ["maybe", "hmm"])
    assert world.ran == []
    assert world.rec.events.count("say:Please say yes or no.") == 1       # asked again only ONCE
    assert agent.results[0].startswith("The user said no")


def test_silence_counts_as_unclear(world):
    world.run(["send_mail"], ["SILENCE", "SILENCE"])
    assert world.ran == [] and world.rec.events.count("listening") == 2


def test_button_answers_while_the_question_is_still_being_spoken(world):
    result, agent, gate, _ = world.run(["send_mail"], [], buttons=(True, 0.0))
    assert world.ran == ["send_mail"]
    assert "listening" not in world.rec.events or gate.waiting() == []


def test_button_cancel_wins_over_voice(world):
    world.run(["send_mail"], ["yes"], buttons=(False, 0.0))
    assert world.ran == []


def test_no_question_for_a_clean_local_action(world):
    world.run(["open_app"], [])
    assert world.ran == ["open_app"]
    assert not any(e.startswith("say:Open Notepad") for e in world.rec.events)
    assert "listening" not in world.rec.events


def test_local_action_after_reading_a_page_asks_first(world):
    world.run(["read_page", "open_app"], ["haan"])
    assert world.ran == ["open_app"]
    assert any(e.startswith("say:I read text from the web or a file earlier in this request. Open Notepad?")
               for e in world.rec.events)


def test_approval_state_is_shown_and_barge_in_is_off_during_it(world):
    world.run(["send_mail"], ["yes"])
    states = [m["state"] for m in world.sent if m["type"] == "state"]
    assert "approval" in states and states.index("approval") < states.index("thinking", states.index("approval"))
    assert any(m["type"] == "approval" and m["text"].startswith("Send email to Rahul") for m in world.sent)
    assert any(m["type"] == "approval_resolved" and m["ok"] is True for m in world.sent)


# ---------------------------------------------------------------- "morning or evening?"
ASK = "say:7 in the morning or the evening?"
GIVE_UP = "say:I didn't set the alarm."


@pytest.mark.parametrize("answer,at", [("morning", "2026-12-04T07:00"), ("evening", "2026-12-03T19:00"),
                                       ("രാത്രി", "2026-12-03T19:00")])
def test_asks_then_listens_at_once_and_sets_what_you_said(world, clock, answer, at):
    world.rec.answer_delay = 0.05          # an instant answer would round the waiting time to 0 ms
    result, agent, _, timer = world.run(["alarm"], [answer])
    assert [r[:16] for r in world.ran] == [at]
    events = world.rec.events
    asked = events.index(ASK)
    closed = events.index("speaker-closed", asked)
    listening = events.index("listening", closed)
    assert events.index("say:Working on it.") < asked < closed < listening   # no wake word in between
    assert GIVE_UP not in events and not agent.ctx.end_reply
    # said and shown, but NOT kept as DAS's words: the model copied the question from history
    remembered = " ".join(text for role, text in agent.history if role == "assistant")
    assert "morning or the evening" in result.spoken and "morning or the evening" not in remembered
    assert "All finished." in remembered
    states = [m["state"] for m in world.sent if m["type"] == "state"]
    assert "listening" in states and states[states.index("listening") + 1:].count("thinking")
    assert timer.counts["stt_calls"] == 1 and timer.values["approval_wait"] > 0


def test_an_unclear_answer_is_asked_once_more(world, clock):
    world.run(["alarm"], ["hmm", "p.m."])
    assert [r[:16] for r in world.ran] == ["2026-12-03T19:00"]
    assert world.rec.events.count("say:Please say morning or evening.") == 1


@pytest.mark.parametrize("answers", [["what", "seven"], ["SILENCE", "SILENCE"]])
def test_unclear_twice_sets_nothing_and_says_so(world, clock, answers):
    result, agent, *_ = world.run(["alarm"], answers)
    assert world.ran == [] and world.rec.events.count(GIVE_UP) == 1
    assert world.rec.events.count("listening") == 2
    assert agent.ctx.end_reply and "I didn't set the alarm." in result.spoken
    assert agent.results[0].startswith("Error: there was no clear answer")


# ---------------------------------------------------------------- stop or snooze after a ring
def hear_after_ring(world, voice):
    turn = world.alert_turn(voice)
    answer, _ = turn.listen_for_alert_answer(time.perf_counter(), alert_text.parse_answer,
                                             "Stop or snooze?", "en-IN")
    return answer, world.rec.events


def test_after_a_ring_it_listens_first_without_saying_anything(world):
    answer, events = hear_after_ring(world, ["snooze 2 minutes"])
    assert answer == ("snooze", 2)
    assert events.index("mic-trimmed") < events.index("listening")
    assert not any(e.startswith("say:") for e in events)


@pytest.mark.parametrize("voice,answer", [(["News for 2 minutes.", "stop"], ("stop", None)),
                                          (["SILENCE", "SILENCE"], None)])
def test_after_a_ring_an_unclear_answer_is_asked_once(world, voice, answer):
    got, events = hear_after_ring(world, voice)
    assert got == answer
    assert events.count("say:Stop or snooze?") == 1 and events.count("listening") == 2
    asked = events.index("say:Stop or snooze?")
    assert events.index("speaker-closed", asked) < events.index("listening", asked)


# ---------------------------------------------------------------- the agent's tool loop
def chunk(content=None, calls=None, reasoning=None):
    delta = SimpleNamespace(content=content, reasoning=reasoning, tool_calls=calls)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


def piece(index, id=None, name=None, arguments=None):
    return SimpleNamespace(index=index, id=id, function=SimpleNamespace(name=name, arguments=arguments))


class Stream(list):
    closed = False

    def close(self):
        self.closed = True


def make_agent(rounds):
    agent = Agent.__new__(Agent)
    agent.history = [{"role": "user", "content": "open notepad"}]
    agent.requests = []

    def create(**kwargs):
        agent.requests.append(json.loads(json.dumps(kwargs["messages"])) and kwargs)
        return Stream(rounds[len(agent.requests) - 1])
    agent.groq = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    return agent


def echo_tool(log):
    return Tool(name="echo", group="t", risk="read", icon="pc", func=lambda text="": log.append(text) or f"got {text}",
                description="", parameters={"type": "object", "properties": {"text": {"type": "string"}}},
                describe=lambda a: "Echo")


def test_tool_call_pieces_are_put_together_and_the_result_goes_back_to_the_model():
    log = []
    agent = make_agent([
        [chunk(reasoning="thinking"), chunk("Opening it. "),
         chunk(calls=[piece(0, "call_1", "ec", '{"te')]), chunk(calls=[piece(0, None, "ho", 'xt": "hi')]),
         chunk(calls=[piece(0, None, None, '"}')])],
        [chunk("Done.")],
    ])
    ctx = ToolContext()
    sentences = list(agent.stream_sentences(threading.Event(), executor=Executor([echo_tool(log)]), ctx=ctx))
    assert sentences == ["Opening it.", "Done."]
    assert log == ["hi"]
    second = agent.requests[1]["messages"]
    assert second[-2]["role"] == "assistant" and second[-2]["tool_calls"][0]["function"] == {
        "name": "echo", "arguments": '{"text": "hi"}'}
    assert second[-1] == {"role": "tool", "tool_call_id": "call_1", "content": "got hi"}
    assert agent.requests[0]["tools"][0]["function"]["name"] == "echo"
    assert agent.history == [{"role": "user", "content": "open notepad"}]      # tool messages are not kept


def test_system_prompt_has_the_date_and_data_rule_and_reasoning_is_never_spoken():
    agent = make_agent([[chunk(reasoning="SECRET"), chunk("Hello there.")]])
    out = list(agent.stream_sentences(threading.Event(), executor=Executor([]), ctx=ToolContext()))
    assert out == ["Hello there."]
    system = agent.requests[0]["messages"][0]["content"]
    assert "<<<DATA" in system
    assert any("The local time now is" in m["content"] for m in agent.requests[0]["messages"][1:] if m["role"] == "system")


def test_stops_at_the_tool_limit_and_forces_a_last_answer_without_tools():
    log = []
    always_call = [chunk(calls=[piece(0, f"c{i}", "echo", '{"text": "x"}')]) for i in range(1)]
    rounds = [list(always_call) for _ in range(config.MAX_TOOL_CALLS + 1)]
    rounds.append([chunk("I stopped because of the limit.")])
    agent = make_agent(rounds)
    log = []
    ctx = ToolContext()
    out = list(agent.stream_sentences(threading.Event(), executor=Executor([echo_tool(log)]), ctx=ctx))
    assert len(log) == config.MAX_TOOL_CALLS                  # the fifth call was NOT run
    assert ctx.limit_hit
    assert out == ["I stopped because of the limit."]
    last = agent.requests[-1]
    assert "tools" not in last                                 # no tools in the final round
    assert "limit" in last["messages"][-1]["content"] and last["messages"][-1]["role"] == "system"
    assert len(agent.requests) == config.MAX_TOOL_CALLS + 2


def test_nothing_more_is_asked_of_the_model_once_das_has_said_it_all():
    def give_up(args, ctx):
        ctx.end_reply = True
        return None
    tool = echo_tool([])
    tool.clarify = give_up
    agent = make_agent([[chunk(calls=[piece(0, "c1", "echo", "{}")])]])
    assert list(agent.stream_sentences(threading.Event(), executor=Executor([tool]), ctx=ToolContext())) == []
    assert len(agent.requests) == 1


def test_cancel_stops_before_running_more_tools():
    log = []
    cancel = threading.Event()
    agent = make_agent([[chunk(calls=[piece(0, "c1", "echo", '{"text": "a"}'),
                                      piece(1, "c2", "echo", '{"text": "b"}')])]])
    executor = Executor([echo_tool(log)])
    real = executor.run_call

    def run_call(*args, **kwargs):
        cancel.set()                      # the user interrupted while the first tool ran
        return real(*args, **kwargs)
    executor.run_call = run_call
    list(agent.stream_sentences(cancel, executor=executor, ctx=ToolContext()))
    assert log == ["a"]

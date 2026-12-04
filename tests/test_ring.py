"""Ringing with a fake speaker, mic and wake model, the stop/snooze words, and the voice
loop's handling of each way a ring can end."""

import queue

import numpy as np
import pytest

from backend import alert_text, config, ring, voice_loop
from backend.storage import everyday_db as db
from backend.turn import TurnResult


class FakePlayer:
    """Every added clip is "played" after two reads."""

    def __init__(self):
        self.added, self.open, self.busy, self.level = [], False, 0, 0.0

    def start(self):
        self.open = True

    def output_latency(self):
        return 0.0

    def close(self):
        self.open = False

    def stop(self):
        self.busy = 0

    def new_turn(self):
        self.added = []

    def add(self, text, clips):
        self.added.append(text)
        self.busy += 2

    def is_idle(self):
        self.busy = max(0, self.busy - 1)
        return self.busy == 0


class FakeMic:
    def __init__(self, on_read=None):
        self.reads, self.on_read = 0, on_read

    def read(self):
        self.reads += 1
        if self.on_read:
            self.on_read(self.reads)
        return np.zeros(config.FRAME, dtype=np.int16)

    def flush(self):
        pass


class FakeWake:
    def __init__(self, fire_at=None):
        self.fire_at, self.frames = fire_at, 0

    def reset(self):
        self.frames = 0

    def predict(self, frame):
        self.frames += 1
        return {"hey": 1.0 if self.fire_at and self.frames >= self.fire_at else 0.0}


@pytest.fixture(autouse=True)
def fake_speech(monkeypatch):
    monkeypatch.setattr(ring, "synthesize", lambda text, lang: [(np.zeros(10), 22050)])
    monkeypatch.setattr(config, "ALARM_RING_SECONDS", 0.2)
    monkeypatch.setattr(config, "TIMER_RING_SECONDS", 0.1)


def row(kind, text="", lang="en-IN"):
    return {"id": 1, "kind": kind, "text": text, "lang": lang, "seconds": 600,
            "due_at": "2026-12-04T07:00:00+05:30"}


def ring_it(rows, wake=None, actions=None, mic=None):
    player = FakePlayer()
    ended = ring.ring(rows, player, mic or FakeMic(), wake or FakeWake(), actions or queue.Queue())
    assert not player.open                      # the speaker is closed however it ends
    return ended, player


def test_the_wake_word_stops_the_ringing_while_it_plays():
    ended, player = ring_it([row("alarm")], wake=FakeWake(fire_at=3))
    assert ended == "wake" and "It's 7:00 AM. This is your alarm." in player.added


@pytest.mark.parametrize("action", ["stop", "snooze"])
def test_buttons(action):
    actions = queue.Queue()
    actions.put(action)
    assert ring_it([row("timer")], actions=actions)[0] == action


def test_an_unanswered_timer_stops_by_itself_and_repeats_until_then():
    ended, player = ring_it([row("timer")])
    assert ended == "timeout" and len(player.added) > 2
    assert player.added[0] == "Your 10 minute timer is done."


def test_a_reminder_is_said_once():
    ended, player = ring_it([row("reminder", "call Amma")])
    assert ended == "spoken" and player.added == ["", "Reminder: call Amma."]


@pytest.mark.parametrize("percent,muted", [(10.0, False), (80.0, True), (5.0, True)])
def test_alarm_raises_a_quiet_pc_and_puts_it_back_exactly(speakers, percent, muted):
    speakers.percent, speakers.muted = percent, muted
    seen = []
    mic = FakeMic(on_read=lambda n: seen.append((speakers.percent, speakers.muted)))
    ring_it([row("alarm")], mic=mic, wake=FakeWake(fire_at=2))
    assert seen[0] == (max(percent, 30), False)
    assert (speakers.percent, speakers.muted) == (percent, muted)


def test_volume_is_restored_even_if_the_ring_crashes(speakers):
    speakers.percent = 12.5

    def broken(n):
        raise RuntimeError("mic gone")
    with pytest.raises(RuntimeError):
        ring_it([row("timer")], mic=FakeMic(on_read=broken))
    assert (speakers.percent, speakers.muted) == (12.5, False)


def test_reminders_and_loud_enough_pcs_keep_their_volume(speakers):
    speakers.percent = 10.0
    ring_it([row("reminder", "x")])
    speakers.percent = 55.0
    ring_it([row("alarm")], wake=FakeWake(fire_at=2))
    assert speakers.changes == []


def test_malayalam_announcement():
    assert alert_text.announcement(row("reminder", "അമ്മയെ വിളിക്കുക", "ml-IN"), "ml-IN").startswith("ഓർമ്മപ്പെടുത്തൽ")


@pytest.mark.parametrize("text,expected", [
    ("Stop.", ("stop", None)), ("stop the alarm please", ("stop", None)), ("Turn it off", ("stop", None)),
    ("Hey Jarvis, stop", ("stop", None)), ("നിർത്തൂ", ("stop", None)), ("നിര്‍ത്തൂ.", ("stop", None)),
    ("Snooze", ("snooze", 10)), ("snooze 10 minutes", ("snooze", 10)), ("snooze for five minutes", ("snooze", 5)),
    ("പിന്നെ", ("snooze", 10)), ("പിന്നെ", ("snooze", 10)), ("അഞ്ച് മിനിറ്റ് കഴിഞ്ഞ് പിന്നെ", ("snooze", 5)),
    ("snooze 900", ("snooze", 180)),
    ("stop the music and open Chrome", None), ("what's the weather", None), ("", None), ("10 minutes", None)])
def test_the_words_after_a_ring(text, expected):
    assert alert_text.parse_answer(text) == expected


# ---------- the voice loop ----------
@pytest.fixture
def loop(monkeypatch, clock):
    """An Assistant with everything outside it faked. loop.heard: what you say next."""
    assistant = voice_loop.Assistant()
    assistant.scheduler.clock = clock
    assistant.mic, assistant.player = FakeMic(), FakePlayer()
    assistant.agent = assistant.wake = assistant.vad = None
    assistant.conversation_on = False      # conversation mode has its own tests
    assistant.said, assistant.sent, assistant.heard = [], [], ["hello"]
    assistant.send = assistant.sent.append

    class FakeTurn:
        def __init__(self, *args, **kwargs):
            self.ctx = type("Ctx", (), {"private": False})()

        def run(self, user_text=None, fixed_reply=None):
            assistant.said.append(fixed_reply or f"LLM:{user_text}")
            return TurnResult(False, fixed_reply or "Hi.", None)

    monkeypatch.setattr(voice_loop, "Turn", FakeTurn)
    monkeypatch.setattr(voice_loop, "record_command",
                        lambda mic, vad, preroll=None: (np.zeros(1), 1.2) if assistant.heard else None)
    monkeypatch.setattr(voice_loop, "speech_to_text", lambda audio: (assistant.heard.pop(0), "en-IN"))
    monkeypatch.setattr(voice_loop, "wait_for_wake_word", lambda model, mic, interrupt=None: 5.0)
    monkeypatch.setattr(voice_loop, "WAKING_SECONDS", 0)
    monkeypatch.setattr(voice_loop.TurnTimer, "finish", lambda self: None)
    assistant.asked = []

    def hear_alert_answer(self, woke_at, understand, question, lang):
        """The real two-tries order, with typed words instead of a mic."""
        for attempt in (1, 2):
            if attempt == 2:
                assistant.asked.append(question)
            words = assistant.heard.pop(0) if assistant.heard else None
            if isinstance(words, BaseException):
                raise words
            answer = understand(words) if words else None
            if answer is not None:
                break
        return answer, "en-IN"
    FakeTurn.listen_for_alert_answer = hear_alert_answer
    FakeTurn.__init__ = lambda self, *args, **kwargs: setattr(
        self, "ctx", type("Ctx", (), {"private": False})())
    assistant.player.close = lambda: None
    return assistant


def due(loop, clock, kind="alarm"):
    db.add_alert(kind, "", "2026-12-03T15:00:00+05:30", "once", "en-IN", "2026-12-03T14:00:00+05:30")
    loop.scheduler.check()


def ring_ends(monkeypatch, how):
    monkeypatch.setattr(voice_loop.ring, "ring", lambda *args: how)


def statuses():
    return [r["status"] for r in db.alerts("pending", "ringing", "done", "missed", "told")]


def test_a_due_alarm_rings_instead_of_waiting_for_the_wake_word(loop, clock, monkeypatch):
    due(loop, clock)
    ring_ends(monkeypatch, "stop")
    loop.one_round(False, None)
    assert statuses() == ["done"] and loop.said == []
    kinds = [m["type"] for m in loop.sent]
    assert "alert" in kinds and "alert_end" in kinds and loop.current_alert is None


def test_an_alarm_due_while_waiting_interrupts_the_wait(loop, clock, monkeypatch):
    def wait(model, mic, interrupt=None):
        due(loop, clock)
        assert interrupt.is_set()
        return None
    monkeypatch.setattr(voice_loop, "wait_for_wake_word", wait)
    ring_ends(monkeypatch, "snooze")
    loop.one_round(False, None)
    assert [r["due_at"][11:16] for r in db.alerts("pending")] == ["15:10"]


def snoozed_to():
    return [r["due_at"][11:16] for r in db.alerts("pending")]


def after_wake(loop, clock, monkeypatch, heard, kind="alarm"):
    due(loop, clock, kind)
    ring_ends(monkeypatch, "wake")
    loop.heard = heard
    return loop.one_round(False, None)


def test_stop_after_the_wake_word(loop, clock, monkeypatch):
    after_wake(loop, clock, monkeypatch, ["stop"])
    assert statuses() == ["done"] and loop.said == ["Stopped."] and loop.asked == []


@pytest.mark.parametrize("words,until,said", [
    ("snooze 2 minutes", "15:02", "Snoozed for 2 minutes."), ("snooze", "15:10", "Snoozed for 10 minutes.")])
def test_snooze_after_the_wake_word(loop, clock, monkeypatch, words, until, said):
    after_wake(loop, clock, monkeypatch, [words])
    assert snoozed_to() == [until] and loop.said == [said] and loop.asked == []


@pytest.mark.parametrize("kind", ["alarm", "timer"])
@pytest.mark.parametrize("first", ["News for 2 minutes.", "what's the weather", None])
def test_unclear_asks_once_and_never_reaches_the_llm(loop, clock, monkeypatch, kind, first):
    after_wake(loop, clock, monkeypatch, [first, "stop"], kind)
    assert loop.asked == ["Stop or snooze?"] and statuses() == ["done"]
    assert loop.said == ["Stopped."]                      # no "LLM:..." anywhere


@pytest.mark.parametrize("heard", [["News for 2 minutes.", "hmm"], [], [None, None]])
def test_still_unclear_means_snooze_ten_minutes(loop, clock, monkeypatch, heard):
    after_wake(loop, clock, monkeypatch, heard)
    assert snoozed_to() == ["15:10"] and loop.said == ["Snoozed for 10 minutes."]


def test_a_failure_while_listening_snoozes(loop, clock, monkeypatch):
    after_wake(loop, clock, monkeypatch, [RuntimeError("speech service down")])
    assert snoozed_to() == ["15:10"]


def test_even_shutting_down_while_listening_keeps_the_alarm(loop, clock, monkeypatch):
    with pytest.raises(KeyboardInterrupt):
        after_wake(loop, clock, monkeypatch, [KeyboardInterrupt()])
    assert snoozed_to() == ["15:10"]


def test_a_reminder_cut_off_by_the_wake_word_is_a_normal_request(loop, clock, monkeypatch):
    after_wake(loop, clock, monkeypatch, ["what's the weather"], "reminder")
    assert statuses() == ["done"] and loop.said == ["LLM:what's the weather"] and loop.asked == []


def test_the_wake_word_time_is_reported():
    info = {}
    ring.ring([row("alarm")], FakePlayer(), FakeMic(), FakeWake(fire_at=2), queue.Queue(), info)
    assert info["woke_at"] > 0


@pytest.mark.parametrize("state,mic,speech", [
    ("speaking", 0.0, 0.7), ("approval", 0.4, 0.7), ("listening", 0.4, 0.0), ("thinking", 0.0, 0.0)])
def test_the_orb_gets_levels_in_the_states_a_turn_sends(state, mic, speech):
    from types import SimpleNamespace
    assistant = voice_loop.Assistant()
    assistant.mic, assistant.player = SimpleNamespace(level=0.4), SimpleNamespace(level=0.7)
    assistant.set_state("thinking")
    assistant.send({"type": "state", "state": state, "tool": None})      # as Turn does
    assert assistant.levels() == (mic, speech)


def test_timeout_is_told_once_at_the_next_request(loop, clock, monkeypatch):
    due(loop, clock, "timer")
    ring_ends(monkeypatch, "timeout")
    loop.one_round(False, None)
    assert statuses() == ["missed"]
    loop.heard = ["open notepad", "hello"]
    loop.one_round(False, None)
    assert loop.said[0].startswith("You missed: a timer today at 3:00 PM")
    assert loop.said[1] == "LLM:open notepad" and statuses() == ["told"]
    loop.one_round(False, None)
    assert loop.said[2:] == ["LLM:hello"]


def test_a_ring_that_crashes_is_not_lost(loop, clock, monkeypatch):
    due(loop, clock)

    def broken(*args):
        raise RuntimeError("no speaker")
    monkeypatch.setattr(voice_loop.ring, "ring", broken)
    with pytest.raises(RuntimeError):
        loop.one_round(False, None)
    assert statuses() == ["missed"] and loop.current_alert is None


def test_buttons_only_work_for_the_current_ring(loop):
    loop.alert_action("abc", "stop")
    loop.current_alert = {"type": "alert", "id": "abc"}
    loop.alert_action("old", "stop")
    loop.alert_action("abc", "explode")
    assert loop.alert_actions.empty()
    loop.alert_action("abc", "snooze")
    assert loop.alert_actions.get_nowait() == "snooze"


def test_the_wake_wait_gives_up_when_something_is_due():
    import threading

    from backend.audio import wake

    class Mic(FakeMic):
        idle = False

        def enter_idle(self):
            self.idle = True

        def leave_idle(self):
            self.idle = False

    interrupt = threading.Event()
    mic = Mic(on_read=lambda n: n == 3 and interrupt.set())
    assert wake.wait_for_wake_word(FakeWake(), mic, interrupt=interrupt) is None
    assert mic.reads == 3 and not mic.idle


@pytest.mark.parametrize("text,stt_lang,expected", [
    ("remind me", "en-IN", "en-IN"), ("remind me", "ml-IN", "ml-IN"), ("ഓർമ്മിപ്പിക്കൂ", "en-IN", "ml-IN")])
def test_a_reminder_remembers_the_language_you_spoke(monkeypatch, tmp_path, text, stt_lang, expected):
    from backend.observability.latency import TurnTimer
    from backend.turn import Turn

    class Stop(Exception):
        pass

    class Agent:
        def add_user(self, text):
            raise Stop                  # we only need what happens before the LLM starts

    turn = Turn(Agent(), None, None, None, None, lambda m: None, TurnTimer(tmp_path / "l.jsonl"), stt_lang)
    with pytest.raises(Stop):
        turn.run(user_text=text)
    assert turn.ctx.lang == expected


def test_the_missed_notice_is_logged_without_your_words(loop, clock, monkeypatch, capsys):
    db.add_alert("reminder", "call the doctor", "2026-12-03T14:00:00+05:30", "once", "en-IN",
                 "2026-12-03T13:00:00+05:30")
    loop.scheduler.check()
    loop.heard = ["hello"]
    loop.one_round(False, None)
    assert "call the doctor" in loop.said[0]                      # still said out loud
    log = capsys.readouterr().out
    assert "[DAS] Missed notice (said): You missed: a reminder, (text hidden), today at 2:00 PM." in log
    assert "call the doctor" not in log

"""Conversation mode. Fake mic, speech, model and speaker: no audio device, no network."""

import json
import time

import numpy as np
import pytest

from backend import config, conversation as talk, voice_loop
from backend.audio import chime, record
from backend.audio.record import FRAME_SECONDS, FollowUp, Microphone, wait_for_speech
from backend.conversation import is_end, why_ignore
from backend.turn import TurnResult
from backend.ui_server import UiServer
from tests.test_turn import FakeAgent, FakeWake, make_turn, setup  # noqa: F401 (setup: fixture)


# ---------- end phrases ----------
@pytest.mark.parametrize("text", [
    "Thank you.", "Thanks!", "Thank you so much.", "That's all.", "That is all", "That’s it.",
    "Bye.", "Bye bye", "Goodbye", "Leave it.", "Nothing.", "Nothing else.", "No, thanks.",
    "No thank you", "Stop listening.", "Go to sleep.", "I'm done.", "That'll do.",
    "Okay, thanks, bye.", "Thank you Jarvis.", "Hey Jarvis, thank you.", "Hi, bye!",
    "Please stop listening.", "Okay then, that's all.",
    "നന്ദി.", "വളരെ നന്ദി", "താങ്ക്സ്", "താങ്ക് യൂ", "മതി", "മതിയായി", "ഇത്ര മതി", "ഇനി ഒന്നും വേണ്ട",
    "ഒന്നും വേണ്ട", "വേണ്ട", "വിട്ടേക്ക്", "വിട്ടോ", "പോട്ടെ", "ശരി, മതി", "ബൈ", "പിന്നെ കാണാം",
    "ഹേയ് ജാർവിസ്, നന്ദി",
    "Nandi", "Nanni.", "nandhi", "Mathi", "mathiyayi", "Venda", "onnum venda", "Vittekku",
    "pinne kaanam"])
def test_these_end_the_conversation(text):
    assert is_end(text)


@pytest.mark.parametrize("text", [
    "Thank you, now open YouTube.", "Thanks, and what's the weather?", "ശബ്ദം കൂട്ടിയത് മതി",
    "No, set it for 8", "Done with my to-dos? Show them", "Say thank you to Priya",
    "What does nandi mean?", "Okay.", "Hey Jarvis", "Hi", "please", "", None, "...",
    "thank", "you"])
def test_these_do_not(text):
    assert not is_end(text)


def test_every_listed_phrase_works():
    for phrase in talk._END_ENGLISH + talk._END_MALAYALAM + talk._END_IN_ENGLISH_LETTERS:
        assert is_end(phrase), phrase


@pytest.mark.parametrize("text, lang, why", [
    ("", "en-IN", "nothing understood"), ("a", "en-IN", "nothing understood"),
    ("Hmm.", "en-IN", "only a filler sound"), ("Uh, okay", "en-IN", "only a filler sound"),
    ("ഉം", "ml-IN", "only a filler sound"), ("आज क्या है", "hi-IN", "not English or Malayalam (hi-IN)")])
def test_what_is_ignored(text, lang, why):
    assert why_ignore(text, lang) == why


@pytest.mark.parametrize("text, lang", [("And the weather?", "en-IN"), ("സമയം എത്ര?", "ml-IN"),
                                        ("Yes", "en-IN"), ("Hi", "en-IN")])
def test_what_is_a_request(text, lang):
    assert why_ignore(text, lang) is None


# ---------- waiting without recording ----------
QUIET, SPEECH, TV = 20, 3000, 1500        # frame loudness


def sound(seconds, level, speech):
    """Frames of a given loudness. The first sample says whether the fake VAD calls it speech."""
    frame = np.full(config.FRAME, level, dtype=np.int16)
    frame[0] = int(speech)
    return [frame] * int(round(seconds / FRAME_SECONDS))


class ScriptMic:
    def __init__(self, frames, then=QUIET):
        self.frames, self.read_count = list(frames), 0
        self.rest = sound(FRAME_SECONDS, then, False)[0]

    def read(self, timeout=2.0):
        self.read_count += 1
        return self.frames.pop(0) if self.frames else self.rest


class ScriptVad:
    def reset(self):
        pass

    def probabilities(self, frame):
        return [1.0, 1.0] if frame[0] == 1 else [0.0, 0.0]


def wait(frames, seconds=20, **kwargs):
    kwargs.setdefault("should_stop", lambda: False)
    mic = ScriptMic(frames)
    return wait_for_speech(mic, ScriptVad(), seconds, **kwargs), mic


def test_two_minutes_of_silence_times_out_and_keeps_nothing():
    heard, mic = wait([], seconds=config.CONVERSATION_IDLE_SECONDS)
    assert heard.kind == "timeout" and heard.preroll is None
    assert heard.waited == pytest.approx(120, abs=0.1) and mic.read_count == 1500


def test_speech_is_picked_up_with_only_half_a_second_from_before():
    heard, _ = wait(sound(10, QUIET, False) + sound(2, SPEECH, True))
    assert heard.kind == "speech" and heard.ratio > 3
    quiet_kept = [f for f in heard.preroll if f[0] == 0]
    assert len(quiet_kept) * FRAME_SECONDS <= 0.6
    assert len(heard.preroll) * FRAME_SECONDS <= 1.3
    assert heard.waited == pytest.approx(10.24, abs=0.1)


def test_talking_at_once_after_a_reply_works_in_a_quiet_room():
    heard, _ = wait(sound(1, SPEECH, True), room=0.001)
    assert heard.kind == "speech"


def test_a_one_syllable_word_is_long_enough():
    # Measured: "bye" 0.38 s of speech, "നന്ദി" 0.32 s, "മതി" 0.22 s. All were lost at 0.4 s.
    assert config.CONVERSATION_START_SECONDS == 0.2
    heard, _ = wait(sound(1, QUIET, False) + sound(0.32, SPEECH, True), seconds=5)
    assert heard.kind == "speech"


def test_a_short_sound_is_rejected_and_logged(capsys):
    heard, _ = wait(sound(1, QUIET, False) + sound(0.16, SPEECH, True), seconds=5)
    assert heard.kind == "timeout"
    out = capsys.readouterr().out
    assert "Follow-up rejected: too short" in out and "x the room" in out


def test_a_tv_that_was_already_on_is_too_quiet_to_count(capsys):
    room = TV / 32768
    heard, _ = wait(sound(2, TV, True) + sound(1, TV, False), seconds=4, room=room)
    assert heard.kind == "timeout"
    out = capsys.readouterr().out
    assert "Follow-up rejected: too quiet" in out and "loudness 1.0x the room" in out


def test_a_voice_over_the_tv_counts():
    heard, _ = wait(sound(1, TV, False) + sound(1, 6000, True), room=TV / 32768)
    assert heard.kind == "speech" and heard.ratio >= 3


def test_a_tv_that_never_pauses_is_logged_now_and_then(capsys):
    heard, _ = wait(sound(16, TV, True), seconds=16, room=TV / 32768)
    assert heard.kind == "timeout"
    assert 2 <= capsys.readouterr().out.count("Follow-up rejected") <= 8


def test_stopping_ends_the_wait():
    heard, mic = wait([], should_stop=lambda: True)
    assert heard.kind == "stopped" and mic.read_count == 0


def test_while_other_sound_plays_only_the_wake_word_counts():
    said_wake = iter([False] * 40 + [True])
    heard, _ = wait(sound(4, SPEECH, True), other_playing=lambda: True,
                    heard_wake=lambda frame: next(said_wake, False))
    assert heard.kind == "wake"
    heard, _ = wait(sound(4, SPEECH, True), seconds=4, other_playing=lambda: True)
    assert heard.kind == "timeout"


def test_listening_comes_back_when_the_other_sound_stops():
    checks = iter([True, True])
    heard, _ = wait(sound(3, QUIET, False) + sound(1, SPEECH, True),
                    other_playing=lambda: next(checks, False))
    assert heard.kind == "speech"


def test_the_room_level_comes_only_from_waiting_for_the_wake_word():
    mic = Microphone(probe=lambda: None)
    block = np.full((config.FRAME, 1), 1000, dtype=np.int16)
    mic._on_audio(block, config.FRAME, None, None)        # not idle: DAS may be talking
    assert mic.room_level() == 0.0
    mic.idle = True
    for _ in range(10):
        mic._on_audio(block, config.FRAME, None, None)
    mic._on_audio(block * 30, config.FRAME, None, None)   # one bang does not change it
    assert mic.room_level() == pytest.approx(1000 / 32768, rel=0.01)


# ---------- the voice loop ----------
class LoopMic:
    level = 0.0

    def __init__(self):
        self.kept = []

    def keep_recent(self, seconds):
        self.kept.append(seconds)
        return 0.0, 0.0

    def room_level(self):
        return 0.01

    def recent(self):
        return []


class LoopPlayer:
    level = 0.0

    def start(self):
        pass

    def close(self):
        pass


class Loop:
    """An Assistant with everything outside it faked."""

    def __init__(self, monkeypatch):
        self.assistant = a = voice_loop.Assistant()
        a.mic, a.player, a.wake, a.vad, a.agent = LoopMic(), LoopPlayer(), FakeWake(), None, None
        self.sent, self.asked, self.chimes, self.woke, self.waits = [], [], 0, 0, []
        self.heard = []                      # what speech-to-text returns, in order
        self.follow = []                     # what the wait for a follow-up finds, in order
        self.result = {}                     # request text -> (end_conversation, error, barge_in)
        a.send = self.sent.append
        loop = self

        class FakeTurn:
            def __init__(self, *args, **kwargs):
                self.ctx = type("Ctx", (), {"private": False, "end_conversation": False})()

            def run(self, user_text=None, fixed_reply=None, script_tool=None):
                loop.asked.append(user_text or fixed_reply)
                media, error, barge = loop.result.get(user_text, (False, None, False))
                self.ctx.end_conversation = media
                return TurnResult(barge, "Hi.", error, sound_ended_at=time.perf_counter())

        def woke(model, mic, interrupt=None):
            loop.woke += 1
            return 5.0

        def waited(mic, vad, seconds, should_stop, **kwargs):
            loop.waits.append((seconds, kwargs))
            if should_stop():
                return FollowUp("stopped", 0.0)
            return loop.follow.pop(0) if loop.follow else FollowUp("timeout", seconds)

        def speech_to_text(audio):
            return loop.heard.pop(0)

        monkeypatch.setattr(voice_loop, "Turn", FakeTurn)
        monkeypatch.setattr(voice_loop, "wait_for_wake_word", woke)
        monkeypatch.setattr(voice_loop, "wait_for_speech", waited)
        monkeypatch.setattr(voice_loop, "record_command",
                            lambda mic, vad, preroll=None, should_stop=None:
                            (np.zeros(1), 1.2) if loop.heard else None)
        monkeypatch.setattr(voice_loop, "speech_to_text", speech_to_text)
        monkeypatch.setattr(voice_loop, "WAKING_SECONDS", 0)
        monkeypatch.setattr(voice_loop, "ERROR_SHOW_SECONDS", 0)
        monkeypatch.setattr(voice_loop.TurnTimer, "finish", lambda self: None)
        monkeypatch.setattr(a, "play_goodbye", lambda: setattr(loop, "chimes", loop.chimes + 1))

    def say(self, text, lang="en-IN"):
        """You say this as a follow-up."""
        self.follow.append(FollowUp("speech", 2.0, [np.zeros(1)], 7.5))
        self.heard.append((text, lang))

    def rounds(self, number):
        barged, preroll = False, None
        for _ in range(number):
            barged, preroll = self.assistant.one_round(barged, preroll)

    @property
    def talking(self):
        return self.assistant.conversation is not None


@pytest.fixture
def loop(monkeypatch):
    return Loop(monkeypatch)


def test_a_conversation_goes_on_without_the_wake_word_until_you_say_thanks(loop, capsys):
    loop.heard.append(("what's the time", "en-IN"))
    loop.rounds(1)
    assert loop.talking
    loop.say("and the weather?")
    loop.rounds(1)
    loop.say("Thank you.")
    loop.rounds(1)
    assert loop.asked == ["what's the time", "and the weather?"]     # no model for "thank you"
    assert loop.woke == 1 and loop.chimes == 1 and not loop.talking
    assert "Conversation ended: goodbye" in capsys.readouterr().out
    assert {"type": "follow_up", "on": True} in loop.sent
    assert loop.sent[-1] == {"type": "follow_up", "on": False}


def test_thank_you_followed_by_a_request_goes_on(loop):
    loop.heard.append(("what's the time", "en-IN"))
    loop.say("Thank you, now open YouTube.")
    loop.rounds(2)
    assert loop.asked[-1] == "Thank you, now open YouTube." and loop.talking and loop.chimes == 0


def test_the_first_request_can_already_be_goodbye(loop):
    loop.heard.append(("Thank you.", "en-IN"))
    loop.rounds(1)
    assert loop.asked == [] and loop.chimes == 1 and not loop.talking


def test_waking_and_saying_nothing_starts_no_conversation(loop):
    loop.rounds(2)
    assert loop.woke == 2 and not loop.talking and loop.waits == []


def test_two_quiet_minutes_end_it(loop):
    loop.heard.append(("hello", "en-IN"))
    loop.rounds(2)
    assert loop.waits[0][0] == config.CONVERSATION_IDLE_SECONDS
    assert loop.waits[0][1]["room"] == 0.01
    assert not loop.talking and loop.chimes == 1
    loop.rounds(1)
    assert loop.woke == 2                                     # back to the wake word


def test_the_quiet_time_starts_again_after_each_reply_but_not_after_noise(loop):
    loop.heard.append(("hello", "en-IN"))
    loop.say("hmm")
    loop.say("what's the date")
    loop.rounds(4)
    assert [seconds for seconds, _ in loop.waits] == [120, 118, 120]


def test_two_ignored_in_a_row_end_it_and_the_log_has_no_words(loop, capsys):
    loop.heard.append(("hello", "en-IN"))
    loop.say("hmm")
    loop.say("आज क्या है", "hi-IN")
    loop.rounds(3)
    assert loop.asked == ["hello"] and not loop.talking and loop.chimes == 1
    out = capsys.readouterr().out
    assert "Follow-up rejected: only a filler sound (loudness 7.5x the room)" in out
    assert "Follow-up rejected: not English or Malayalam (hi-IN) (loudness 7.5x the room)" in out
    assert "Conversation ended: ignored" in out and "आज" not in out and "hmm" not in out


def test_a_real_request_resets_the_ignored_count(loop):
    loop.heard.append(("hello", "en-IN"))
    for text in ("hmm", "what's the date", "uh"):
        loop.say(text)
    loop.rounds(4)
    assert loop.talking and loop.assistant.conversation.ignored == 1


def test_speech_that_cannot_be_written_down_is_ignored(loop):
    loop.heard.append(("hello", "en-IN"))
    loop.say("")
    loop.rounds(2)
    assert loop.talking and loop.asked == ["hello"] and loop.assistant.conversation.ignored == 1


@pytest.mark.parametrize("what, chimes", [("alarm", 0), ("typed", 0), ("closed", 1), ("off", 0)])
def test_other_things_end_it(loop, what, chimes):
    loop.heard.append(("hello", "en-IN"))
    loop.rounds(1)
    if what == "alarm":
        loop.assistant.scheduler.due_event.set()
    elif what == "typed":
        loop.assistant.typed_input("hi there", False)
    elif what == "closed":
        loop.assistant.close_conversation()
    else:
        loop.assistant.set_conversation(False)
    loop.rounds(1)
    assert not loop.talking and loop.chimes == chimes and loop.waits == []


def test_a_closed_window_does_not_stop_the_next_conversation(loop):
    loop.assistant.close_conversation()
    loop.heard.append(("hello", "en-IN"))
    loop.rounds(1)
    assert loop.talking and loop.assistant.why_stop_listening() is None


@pytest.mark.parametrize("result", [(True, None, False), (False, RuntimeError("x"), False)])
def test_a_video_or_an_error_ends_it(loop, result):
    loop.result["play some songs"] = result
    loop.heard.append(("play some songs", "en-IN"))
    loop.rounds(2)
    assert not loop.talking and loop.chimes == 0 and loop.waits == []


def test_with_the_setting_off_nothing_changes(loop):
    loop.assistant.set_conversation(False)
    loop.heard += [("Thank you.", "en-IN")]
    loop.rounds(1)
    assert loop.asked == ["Thank you."] and not loop.talking and loop.chimes == 0


def test_a_typed_request_never_starts_one(loop):
    loop.assistant.typed_input("what's the time", False)
    loop.rounds(1)
    assert loop.asked == ["what's the time"] and not loop.talking


def test_interrupting_a_reply_keeps_the_conversation(loop):
    loop.result["tell me a story"] = (False, None, True)
    loop.heard.append(("tell me a story", "en-IN"))
    barged, preroll = loop.assistant.one_round(False, None)
    assert barged and loop.talking
    loop.heard.append(("what's the time", "en-IN"))
    loop.assistant.one_round(barged, preroll)
    assert loop.talking and loop.woke == 1


def test_the_wake_word_during_a_conversation_is_a_normal_request(loop):
    loop.heard.append(("hello", "en-IN"))
    loop.rounds(1)
    loop.follow.append(FollowUp("wake", 3.0))
    loop.heard.append(("hmm", "en-IN"))                  # you called DAS: even this is answered
    loop.rounds(1)
    assert loop.asked == ["hello", "hmm"] and loop.talking


def test_what_the_mic_heard_while_das_talked_is_thrown_away_once(loop):
    loop.heard.append(("hello", "en-IN"))
    loop.say("hmm")
    loop.say("uh huh")
    loop.rounds(3)
    assert len(loop.assistant.mic.kept) == 1             # not again after an ignored sound
    assert 0.0 <= loop.assistant.mic.kept[0] < 0.5


def test_the_goodbye_sound_is_played_and_the_speaker_closed(monkeypatch):
    played = []

    class Player:
        open = False

        def new_turn(self):
            pass

        def start(self):
            self.open = True

        def add(self, text, clips):
            played.append(clips)

        def is_idle(self):
            return True

        def close(self):
            self.open = False

    assistant = voice_loop.Assistant()
    assistant.player = Player()
    assistant.play_goodbye()
    samples, rate = played[0][0]
    assert 0.2 < len(samples) / rate < 0.6 and not assistant.player.open
    assert len(chime.pattern("goodbye")[0][0]) == len(samples)


def test_a_reply_says_when_its_sound_ended(setup, tmp_path):  # noqa: F811
    player, sent = setup
    turn, _ = make_turn(player, sent, FakeAgent(["Hello there."]), FakeWake(), tmp_path)
    began = time.perf_counter()
    result = turn.run("hello")
    assert began < result.sound_ended_at <= time.perf_counter() + 0.2


# ---------- messages from the UI ----------
def test_the_ui_messages_are_checked():
    got = []
    server = UiServer(on_approve=None, waiting_approvals=list, get_levels=None,
                      on_conversation_end=lambda: got.append("end"),
                      on_conversation_setting=got.append)
    for message in ({"type": "conversation_end"}, {"type": "conversation", "on": False},
                    {"type": "conversation", "on": "yes"}, {"type": "conversation"}):
        server._handle_message(json.dumps(message))
    assert got == ["end", False]
    UiServer(on_approve=None, waiting_approvals=list, get_levels=None)._handle_message(
        json.dumps({"type": "conversation_end"}))

"""Alarms never guess AM or PM: when to ask, what answers count, and which time is saved."""

import pytest

from backend.storage import everyday_db as db
from backend.tools.alarm_time import hour_for, hours_said, is_24_hour, is_relative, parse_half
from backend.tools.executor import ToolContext
from backend.turn import _alarm_request_before


@pytest.mark.parametrize("words", [
    "Set an alarm for 7 AM", "alarm at 7am", "wake me at 7:30 a.m.", "seven am alarm", "7 PM alarm",
    "wake me at 6 tomorrow morning", "alarm at 9 tonight", "alarm for 7 in the evening", "wake me at noon",
    "രാവിലെ 7 മണിക്ക് അലാറം വെക്കൂ", "വൈകുന്നേരം 6 മണിക്ക് എന്നെ ഉണർത്തൂ", "രാത്രി 9 മണിക്ക് അലാറം",
    "alarm at 19:30", "set an alarm for 18", "wake me in 2 hours", "alarm in half an hour",
    "wake me after 20 minutes", "പത്ത് മിനിറ്റ് കഴിഞ്ഞ് അലാറം"])
def test_no_question_when_it_is_already_clear(words):
    assert hours_said(words) or is_relative(words) or is_24_hour(words)


@pytest.mark.parametrize("words", [
    "Set an alarm for 7", "Wake me up at 6 tomorrow", "alarm at 7:15", "set an alarm for 7 every day",
    "I am tired, set an alarm for 7", "Good morning, set an alarm for 7", "alarm for 12 o'clock",
    "ഏഴ് മണിക്ക് അലാറം വെക്കൂ", "നാളെ 7 മണിക്ക് എന്നെ ഉണർത്തൂ", ""])
def test_a_question_when_it_is_not(words):
    assert not (hours_said(words) or is_relative(words) or is_24_hour(words))


@pytest.mark.parametrize("answer,half", [
    ("Morning.", "morning"), ("in the morning please", "morning"), ("AM", "morning"), ("a.m.", "morning"),
    ("രാവിലെ", "morning"), ("രാവിലെയാണ്", "morning"), ("Evening", "evening"), ("PM", "evening"),
    ("7 p m", "evening"), ("വൈകുന്നേരം", "evening"),
    ("വൈകിട്ട്", "evening"), ("വൈകിട്ടാണ്", "evening"), ("വൈകീട്ട്", "evening"), ("night", "night"), ("at night", "night"),
    ("രാത്രി", "night"),
    ("yes", None), ("seven", None), ("morning or evening", None), ("not in the morning", None),
    ("I am not sure", None), ("", None), ("set another one for tomorrow morning at the usual time", None)])
def test_the_answers(answer, half):
    assert parse_half(answer) == half


@pytest.mark.parametrize("hour,half,result", [
    (7, "morning", 7), (19, "morning", 7), (7, "evening", 19), (19, "evening", 19), (9, "night", 21),
    (2, "night", 2), (12, "night", 0), (12, "morning", 0), (12, "evening", 12)])
def test_the_hour(hour, half, result):
    assert hour_for(hour, half) == result


def set_alarm(call, said, answer="morning", earlier="", lang="en-IN", **args):
    """The clock says Thursday 3 PM. args: what the model passes. Returns the questions asked."""
    asked = []
    ctx = ToolContext(lang=lang)
    ctx.earlier_text = earlier

    def ask(question, again, give_up, understand, language, choices=None):
        asked.append(question)
        return understand(answer)
    ctx.ask_short = ask
    call("set_alarm", args, ctx=ctx, said=said)
    return asked


def saved():
    return [r["due_at"][:16] for r in db.alerts("pending")]


# The model may say "unknown", leave ampm out, or guess: without your words it is always asked.
@pytest.mark.parametrize("ampm", ["unknown", "am", "pm", None])
@pytest.mark.parametrize("answer,due", [("morning", "2026-12-04T07:00"), ("evening", "2026-12-03T19:00")])
def test_without_your_am_or_pm_it_is_asked(call, ampm, answer, due):
    args = {"time": "7:00", **({"ampm": ampm} if ampm else {})}
    assert set_alarm(call, "set an alarm for 7", answer, **args) == ["7 in the morning or the evening?"]
    assert saved() == [due]


def test_a_named_day_is_kept(call):
    set_alarm(call, "wake me at 6 tomorrow", "evening", time="6:00", ampm="unknown", day="2026-12-04")
    assert saved() == ["2026-12-04T18:00"]


def test_a_date_days_ahead_is_kept(call):
    set_alarm(call, "wake me at 6 on the tenth", time="6:00", day="2026-12-10")
    assert saved() == ["2026-12-10T06:00"]


def test_a_day_the_model_made_up_is_ignored(call):
    set_alarm(call, "alarm for 7 PM", time="7:00", ampm="pm", day="2026-12-04")
    assert saved() == ["2026-12-03T19:00"]


def test_a_day_you_named_but_the_model_left_out_is_not_guessed(call):
    out = call("set_alarm", {"time": "6:00", "ampm": "pm"}, said="alarm tomorrow at 6 PM")[0]
    assert "day" in out and out.startswith("Error") and saved() == []


def test_repeating_alarms_ask_too(call):
    asked = set_alarm(call, "alarm at 7:30 every day", time="7:30", repeat="daily")
    assert asked == ["7:30 in the morning or the evening?"] and saved() == ["2026-12-04T07:30"]


@pytest.mark.parametrize("said,args,due", [
    ("alarm for 7 AM", {"time": "7:00", "ampm": "am"}, "2026-12-04T07:00"),
    ("alarm for 7 PM", {"time": "7:00", "ampm": "unknown"}, "2026-12-03T19:00"),   # your words decide
    ("alarm at 19:30", {"time": "19:30"}, "2026-12-03T19:30"),
    ("wake me at 9 tonight", {"time": "9:00"}, "2026-12-03T21:00"),
    ("wake me at 2 at night", {"time": "2:00"}, "2026-12-04T02:00"),
    ("alarm at 12 noon", {"time": "12:00", "ampm": "pm"}, "2026-12-04T12:00"),
    ("alarm at midnight", {"time": "12:00"}, "2026-12-04T00:00"),
    ("രാത്രി 9 മണിക്ക് അലാറം", {"time": "9:00"}, "2026-12-03T21:00"),
])
def test_clear_words_are_not_asked_about(call, said, args, due):
    assert set_alarm(call, said, **args) == []
    assert saved() == [due]


@pytest.mark.parametrize("said,ampm", [("set an alarm for 7 PM", "am"), ("7 in the evening alarm", "am"),
                                       ("alarm for 7 AM", "pm"), ("രാവിലെ 7 മണിക്ക് അലാറം", "pm")])
def test_the_model_disagreeing_with_your_words_is_asked(call, said, ampm):
    assert set_alarm(call, said, "evening", time="7:00", ampm=ampm) == ["7 in the morning or the evening?"]
    assert saved() == ["2026-12-03T19:00"]


# ---------- "in N minutes": code does the maths ----------
def test_the_16_16_case(call, clock):
    clock.moment = clock.moment.replace(hour=16, minute=16)
    assert set_alarm(call, "Set an alarm for 2 minutes from now, P.M.", in_minutes=2, ampm="pm") == []
    assert saved() == ["2026-12-03T16:18"]


def test_a_clock_time_for_a_length_of_time_is_sent_back(call):
    out = call("set_alarm", {"time": "4:18", "ampm": "am"},
               said="Set an alarm for 2 minutes from now, P.M.")[0]
    assert "in_minutes" in out and out.startswith("Error") and saved() == []


def test_minutes_the_model_worked_out_from_a_clock_time_are_sent_back(call):
    out = call("set_alarm", {"in_minutes": 960}, said="set an alarm for 7")[0]
    assert "'time'" in out and saved() == []


@pytest.mark.parametrize("said", ["alarm in 2 minutes, AM", "wake me in 2 minutes in the morning"])
def test_a_length_that_lands_in_the_other_half_is_asked(call, said):
    assert set_alarm(call, said, "morning", in_minutes=2) == ["3:02 in the morning or the evening?"]
    assert saved() == ["2026-12-04T03:02"]


@pytest.mark.parametrize("said", ["alarm in 20 minutes", "പത്ത് മിനിറ്റ് കഴിഞ്ഞ് അലാറം"])
def test_a_length_alone_needs_no_question(call, said):
    assert set_alarm(call, said, in_minutes=20) == [] and saved() == ["2026-12-03T15:20"]


@pytest.mark.parametrize("args", [{}, {"time": "7:00", "in_minutes": 5}, {"time": "soon"},
                                  {"time": "25:00"}, {"time": "2026-12-04T07:00"},
                                  {"time": "7:00", "day": "tomorrow"}])
def test_bad_arguments_save_nothing(call, args):
    assert call("set_alarm", args, said="alarm for 7 AM")[0].startswith("Error")
    assert saved() == []


def test_malayalam_question(call):
    asked = set_alarm(call, "7 മണിക്ക് അലാറം", "രാവിലെ", lang="ml-IN", time="7:00")
    assert asked == ["7 മണി രാവിലെയോ വൈകുന്നേരമോ?"] and saved() == ["2026-12-04T07:00"]


def test_no_clear_answer_saves_nothing(call):
    set_alarm(call, "set an alarm for 7", "banana", time="7:00")
    assert saved() == []


def test_without_a_way_to_ask_nothing_is_set(call):
    out = call("set_alarm", {"time": "7:00"}, said="alarm for 7")[0]
    assert out.startswith("Error") and saved() == []


def test_reminders_are_not_asked_about(call):
    asked = []
    ctx = ToolContext()
    ctx.ask_short = lambda *args: asked.append(args)
    call("set_reminder", {"text": "call Amma", "at": "2026-12-03T19:00"}, ctx=ctx, said="remind me at 7")
    assert asked == [] and saved() == ["2026-12-03T19:00"]


def test_what_you_said_before_das_asked_for_the_time_still_counts(call):
    def history(first, reply):
        return [{"role": "user", "content": first}, {"role": "assistant", "content": reply},
                {"role": "user", "content": "6"}]
    before = _alarm_request_before(history("set an alarm tomorrow morning", "What time?"))
    assert before == "set an alarm tomorrow morning"
    assert set_alarm(call, "6", earlier=before, time="6:00", day="2026-12-04") == []
    # not after a statement, and not for a question about something else
    assert _alarm_request_before(history("set an alarm tomorrow morning", "Done.")) == ""
    assert _alarm_request_before(history("weather this evening?", "Tomorrow too?")) == ""

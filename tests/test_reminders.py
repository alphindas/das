"""The reminder, alarm, timer and stopwatch tools, through the executor."""

import pytest

from backend.storage import everyday_db as db
from backend.tools import reminders
from backend.tools.executor import ToolContext


def active():
    return db.alerts("pending")


def test_timer_in_minutes_and_seconds(call):
    out, asked, _ = call("set_timer", {"minutes": 10, "label": "rice"})
    assert "10 minutes" in out and asked == []
    row = active()[0]
    assert (row["kind"], row["seconds"], row["text"]) == ("timer", 600, "rice")
    assert row["due_at"] == "2026-12-03T15:10:00+05:30"


def test_timer_needs_a_length(call):
    assert call("set_timer", {})[0].startswith("Error")
    assert call("set_timer", {"minutes": 0, "seconds": 0})[0].startswith("Error")
    assert active() == []


def test_reminder_with_a_time_reads_it_back_and_keeps_the_language(call):
    out, _, _ = call("set_reminder", {"text": "അമ്മയെ വിളിക്കാൻ", "at": "2026-12-04T07:00"}, lang="ml-IN")
    assert "tomorrow at 7:00 AM" in out
    row = active()[0]
    assert (row["lang"], row["due_at"], row["repeat"]) == ("ml-IN", "2026-12-04T07:00:00+05:30", "once")


def test_reminder_in_minutes(call):
    call("set_reminder", {"text": "stretch", "in_minutes": 25})
    assert active()[0]["due_at"] == "2026-12-03T15:25:00+05:30"


@pytest.mark.parametrize("args", [{"text": "x"}, {"text": "x", "at": "2026-12-04T07:00", "in_minutes": 5},
                                  {"text": " ", "in_minutes": 5}, {"text": "x", "at": "2026-12-01T07:00"}])
def test_bad_reminders_save_nothing(call, args):
    assert call("set_reminder", args)[0].startswith("Error")
    assert active() == []


def test_alarm_repeats_and_list(call):
    call("set_alarm", {"time": "7:00", "ampm": "am", "repeat": "weekdays"})
    call("set_timer", {"minutes": 5})
    listed = call("list_reminders")[0]
    assert "alarm, tomorrow at 7:00 AM, every weekday" in listed
    assert "timer with 5 minutes left" in listed


def test_cancelling_a_reminder_asks_first(call):
    call("set_reminder", {"text": "call Amma", "at": "2026-12-04T07:00"})
    out, asked, _ = call("cancel_reminder", {"which": "call amma"}, answer=False)
    assert asked == ["Cancel the reminder 'call Amma', tomorrow at 7:00 AM?"]
    assert out.startswith("The user said no") and len(active()) == 1
    call("cancel_reminder", {"which": "call amma"})
    assert active() == [] and len(db.alerts("cancelled")) == 1


def test_cancelling_an_alarm_asks_but_a_timer_does_not(call):
    call("set_alarm", {"time": "7:00", "ampm": "am"})
    call("set_timer", {"minutes": 5})
    assert call("cancel_reminder", {"which": "timer"})[1] == []
    assert len(call("cancel_reminder", {"which": "the alarm"})[1]) == 1
    assert active() == []


def test_two_matches_cancel_nothing(call):
    call("set_alarm", {"time": "7:00", "ampm": "am"})
    call("set_alarm", {"time": "8:00", "ampm": "am"})
    out, asked, _ = call("cancel_reminder", {"which": "alarm"})
    assert "Several match" in out and asked == [] and len(active()) == 2
    call("cancel_reminder", {"which": str(active()[1]["id"])})
    assert [r["due_at"][11:16] for r in active()] == ["07:00"]


def test_setting_asks_after_web_text(call):
    ctx = ToolContext()
    ctx.untrusted = True
    out, asked, _ = call("set_timer", {"minutes": 1}, answer=False, ctx=ctx)
    assert asked and "Start a timer for 1 minute" in asked[0] and active() == []


def test_stopwatch_counts_across_a_restart(clock, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(reminders.time, "time", lambda: now[0])
    assert reminders.stopwatch("start") == "Stopwatch started."
    now[0] += 90                                   # (a restart changes nothing: it is all in the file)
    assert "1 minute 30 seconds" in reminders.stopwatch("read")
    assert "stopped at 1 minute 30 seconds" in reminders.stopwatch("stop")
    now[0] += 500
    assert "1 minute 30 seconds" in reminders.stopwatch("read")
    reminders.stopwatch("start")
    now[0] += 30
    assert "stopped at 2 minutes" in reminders.stopwatch("stop")
    assert reminders.stopwatch("reset") == "Stopwatch reset."
    assert "0 seconds" in reminders.stopwatch("read")

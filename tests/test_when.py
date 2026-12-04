"""Checking the model's times, repeats, and how a time is said."""

from datetime import timedelta

import pytest

from backend.tools import when
from backend.tools.base import ToolError


def test_a_good_time_is_local(clock):
    due = when.check_when("2026-12-04T07:00")
    assert due.isoformat() == "2026-12-04T07:00:00+05:30"


@pytest.mark.parametrize("bad", ["tomorrow", "7:00", "2026-12-04", "2026-13-04T07:00", ""])
def test_not_a_time(clock, bad):
    with pytest.raises(ToolError):
        when.check_when(bad)


def test_the_past_is_refused_but_a_few_seconds_are_fine(clock):
    with pytest.raises(ToolError, match="already passed"):
        when.check_when("2026-12-03T07:00")
    assert when.check_when("2026-12-03T14:59:30")


def test_more_than_a_year_ahead_is_refused(clock):
    with pytest.raises(ToolError, match="year"):
        when.check_when("2028-01-01T07:00")


def test_a_repeating_time_that_passed_moves_on(clock):
    assert when.check_when("2026-12-03T07:00", "daily").day == 4
    assert when.check_when("2026-12-03T07:00", "weekly").day == 10


def test_weekdays_skip_the_weekend(clock):
    friday = when.from_iso("2026-12-04T09:00")
    assert when.next_repeat(friday, "weekdays").strftime("%a %d %H:%M") == "Mon 07 09:00"
    assert when.next_repeat(friday, "daily").day == 5
    assert when.next_repeat(friday, "weekly").day == 11
    assert when.check_when("2026-12-05T09:00", "weekdays").day == 7      # asked on a Saturday


def test_spoken_when(clock):
    say = lambda text, lang="en-IN": when.spoken_when(when.from_iso(text), lang=lang)
    assert say("2026-12-03T19:00") == "today at 7:00 PM"
    assert say("2026-12-04T07:00") == "tomorrow at 7:00 AM"
    assert say("2026-12-07T09:00") == "on Monday at 9:00 AM"
    assert say("2027-01-12T09:00") == "on 12 January at 9:00 AM"
    assert say("2026-12-04T07:00", "ml-IN") == "നാളെ രാവിലെ 7:00"


def test_spoken_duration():
    assert when.spoken_duration(90) == "1 minute 30 seconds"
    assert when.spoken_duration(timedelta(hours=2).total_seconds()) == "2 hours"

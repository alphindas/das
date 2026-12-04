"""Times for reminders and alarms: checking what the model wrote, repeats, and saying a time.

The model writes local ISO times ("2026-12-04T07:00") in tool arguments. Code checks them
here; the model is not trusted to be right.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from backend import config
from backend.brain.prompts import spoken_time, spoken_time_malayalam
from backend.tools.base import ToolError

REPEATS = ("once", "daily", "weekdays", "weekly")
PAST_ALLOWED = timedelta(minutes=1)      # "now" may be a few seconds old
MAX_AHEAD = timedelta(days=366)


def now():
    return datetime.now(ZoneInfo(config.TIMEZONE))


def from_iso(text):
    """A saved or given ISO time as a local, timezone-aware datetime."""
    moment = datetime.fromisoformat(text)
    zone = ZoneInfo(config.TIMEZONE)
    return moment.replace(tzinfo=zone) if moment.tzinfo is None else moment.astimezone(zone)


def next_repeat(due, repeat):
    """The next time after `due`. Adding days to a local time keeps the clock time."""
    if repeat == "weekly":
        return due + timedelta(days=7)
    following = due + timedelta(days=1)
    while repeat == "weekdays" and following.weekday() >= 5:      # 5, 6 = Saturday, Sunday
        following += timedelta(days=1)
    return following


def check_when(text, repeat="once", moment_now=None):
    """The model's ISO time -> the first time the item is due. Raises ToolError.
    A repeating item whose first time already passed moves on to the next one."""
    moment_now = moment_now or now()
    if "T" not in text and " " not in text.strip():
        raise ToolError("Give both date and time, like 2026-12-04T07:00.")
    try:
        due = from_iso(text.strip())
    except ValueError:
        raise ToolError(f"'{text}' is not a time. Use local ISO like 2026-12-04T07:00.") from None
    if repeat == "weekdays" and due.weekday() >= 5:
        due = next_repeat(due, repeat)
    if due < moment_now - PAST_ALLOWED:
        if repeat == "once":
            raise ToolError("That time has already passed. Ask the user whether they meant tomorrow.")
        while due <= moment_now:
            due = next_repeat(due, repeat)
    if due > moment_now + MAX_AHEAD:
        raise ToolError("That is more than a year ahead.")
    return due


def spoken_when(moment, moment_now=None, lang="en-IN"):
    """"today at 7:00 PM", "tomorrow at 7:00 AM", "Monday at 9:00 AM"."""
    moment_now = moment_now or now()
    days = (moment.date() - moment_now.date()).days
    if lang == "ml-IN":
        day = {-1: "ഇന്നലെ", 0: "ഇന്ന്", 1: "നാളെ"}.get(days, f"{moment.day}/{moment.month}")
        return f"{day} {spoken_time_malayalam(moment)}"
    day = {-1: "yesterday", 0: "today", 1: "tomorrow"}.get(days)
    if day is None:
        day = f"on {moment:%A}" if 1 < days < 7 else f"on {moment.day} {moment:%B}"
    return f"{day} at {spoken_time(moment)}"


def spoken_duration(seconds):
    """90 -> "1 minute 30 seconds"."""
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    parts = [f"{n} {unit}{'' if n == 1 else 's'}"
             for n, unit in ((hours, "hour"), (minutes, "minute"), (seconds, "second")) if n]
    return " ".join(parts) or "0 seconds"

"""Reminders, timers, alarms and the stopwatch. This file only SAVES them;
backend/scheduler.py notices when one is due and backend/ring.py rings it.

The prepare_* functions run before any approval question: they check the time and turn it
into the exact moment, so what you approve is exactly what is saved.
"""

import time
from datetime import timedelta

from backend.storage import everyday_db as db
from backend.tools import when
from backend.tools.alarm_time import clarify_alarm
from backend.tools.base import Tool, ToolError
from backend.tools.pick import pick_one

MAX_TIMER_SECONDS = 24 * 3600
_REPEAT_WORDS = {"once": "", "daily": ", every day", "weekdays": ", every weekday", "weekly": ", every week"}
_KIND_WORDS = {"timer": "timer ടൈമർ", "alarm": "alarm അലാറം", "reminder": "reminder ഓർമ്മ"}


def _stamp(moment):
    return moment.isoformat(timespec="seconds")


def _quote(text):
    return f" '{text}'" if text else ""


def describe_alert(row, moment_now=None):
    """"reminder 'call Amma', tomorrow at 7:00 AM, every day"."""
    moment_now = moment_now or when.now()
    due = when.from_iso(row["due_at"])
    if row["kind"] == "timer":
        left = max(0, (due - moment_now).total_seconds())
        return f"timer{_quote(row['text'])} with {when.spoken_duration(left)} left"
    return (f"{row['kind']}{_quote(row['text'])}, {when.spoken_when(due, moment_now)}"
            f"{_REPEAT_WORDS[row['repeat']]}")


# ---------- setting ----------
def prepare_timer(args):
    total = args.get("minutes", 0) * 60 + args.get("seconds", 0)
    if not 1 <= total <= MAX_TIMER_SECONDS:
        raise ToolError("A timer is from 1 second to 24 hours. Give minutes and/or seconds.")
    return {"total": total, "label": args.get("label", "").strip()}


def set_timer(total, label, lang="en-IN"):
    moment = when.now()
    number = db.add_alert("timer", label, _stamp(moment + timedelta(seconds=total)), "once", lang,
                          _stamp(moment), seconds=total)
    return f"Timer set (number {number}) for {when.spoken_duration(total)}{_quote(label)}."


def _due_from(args):
    """The first moment from either "at" (ISO) or "in_minutes"."""
    at, minutes = args.get("at", "").strip(), args.get("in_minutes")
    if bool(at) == (minutes is not None):
        raise ToolError("Give exactly one of 'at' or 'in_minutes'.")
    if minutes is not None:
        return when.now() + timedelta(minutes=minutes)
    return when.check_when(at, args.get("repeat", "once"))


def prepare_reminder(args):
    text = args["text"].strip()
    if not text:
        raise ToolError("What should the reminder say?")
    return {"text": text, "due": _stamp(_due_from(args)), "repeat": args.get("repeat", "once")}


def set_reminder(text, due, repeat, lang="en-IN"):
    number = db.add_alert("reminder", text, due, repeat, lang, _stamp(when.now()))
    return (f"Reminder set (number {number}): '{text}', {when.spoken_when(when.from_iso(due))}"
            f"{_REPEAT_WORDS[repeat]}.")


def prepare_alarm(args):
    repeat = args.get("repeat", "once")
    return {"due": _stamp(when.check_when(args["at"], repeat)), "repeat": repeat}


def set_alarm(due, repeat, lang="en-IN"):
    number = db.add_alert("alarm", "", due, repeat, lang, _stamp(when.now()))
    return f"Alarm set (number {number}) for {when.spoken_when(when.from_iso(due))}{_REPEAT_WORDS[repeat]}."


# ---------- listing and cancelling ----------
def _active():
    return db.alerts("pending", "ringing")


def list_reminders():
    rows = sorted(_active(), key=lambda r: when.from_iso(r["due_at"]))
    if not rows:
        return "No reminders, alarms or timers are set."
    return "\n".join(f"{r['id']}: {describe_alert(r)}" for r in rows[:30])


def next_pending_alert():
    """The next alarm, timer or reminder, however far away, or None (for the dashboard)."""
    rows = db.alerts("pending")
    return min(rows, key=lambda r: when.from_iso(r["due_at"])) if rows else None


def prepare_cancel(args):
    row = pick_one(args["which"], _active(), describe_alert,
                   lambda r: f"{_KIND_WORDS[r['kind']]} {r['text']} {describe_alert(r)}")
    return {"alert_id": row["id"], "kind": row["kind"], "what": describe_alert(row)}


def cancel_reminder(alert_id, kind, what):
    db.set_status([alert_id], "cancelled")
    return f"Cancelled the {what}."


# ---------- stopwatch ----------
def stopwatch(action):
    """Uses the wall clock, so it keeps counting across a restart."""
    started, before = db.stopwatch()
    total = before + (time.time() - started if started else 0)
    shown = when.spoken_duration(total)
    if action == "start":
        if started:
            return f"The stopwatch is already running: {shown}."
        db.save_stopwatch(time.time(), before)
        return f"Stopwatch started again at {shown}." if before else "Stopwatch started."
    if action == "stop":
        if not started:
            return f"The stopwatch is not running. It shows {shown}."
        db.save_stopwatch(None, total)
        return f"Stopwatch stopped at {shown}."
    if action == "reset":
        db.save_stopwatch(None, 0)
        return "Stopwatch reset."
    return f"The stopwatch shows {shown}" + (" and is running." if started else " and is stopped.")


# ---------- registration ----------
_REPEAT = {"type": "string", "enum": list(when.REPEATS)}
_AT = {"type": "string", "description": "local ISO, e.g. 2026-12-04T07:00"}

TOOLS = [
    Tool(
        name="set_timer", group="reminders", risk="local", icon="pc", func=set_timer,
        description="Start a countdown timer for a length of time ('timer for 10 minutes').",
        parameters={"type": "object", "properties": {
            "minutes": {"type": "integer", "minimum": 0, "maximum": 1440},
            "seconds": {"type": "integer", "minimum": 0, "maximum": 3600},
            "label": {"type": "string", "maxLength": 80}}},
        prepare=prepare_timer, wants_lang=True,
        describe=lambda a: f"Start a timer for {when.spoken_duration(a['total'])}",
    ),
    Tool(
        name="set_reminder", group="reminders", risk="local", icon="pc", func=set_reminder,
        description=("Remind the user of something. Give 'at' OR 'in_minutes'. text: what to remind, in "
                     "the user's language."),
        parameters={"type": "object", "properties": {
            "text": {"type": "string", "maxLength": 300}, "at": _AT,
            "in_minutes": {"type": "integer", "minimum": 1, "maximum": 10080},
            "repeat": _REPEAT}, "required": ["text"]},
        prepare=prepare_reminder, wants_lang=True,
        describe=lambda a: f"Set a reminder {a['text']!r} for {when.spoken_when(when.from_iso(a['due']))}",
    ),
    Tool(
        name="set_alarm", group="reminders", risk="local", icon="pc", func=set_alarm,
        description=("Set an alarm ('wake me at 7'). Give 'time' OR 'in_minutes'. Call it at once even "
                     "without AM or PM (ampm 'unknown'): this tool asks the user itself, so never ask."),
        parameters={"type": "object", "properties": {
            "time": {"type": ["string", "null"], "description": "as said, e.g. '7:00'"},
            "ampm": {"type": "string", "enum": ["am", "pm", "unknown"],
                     "description": "'unknown' if the user did not say"},
            "in_minutes": {"type": ["integer", "null"], "minimum": 1, "maximum": 1440,
                           "description": "'in N minutes': do not work out the time"},
            "day": {"type": ["string", "null"], "description": "YYYY-MM-DD, only if the user named a day"},
            "repeat": _REPEAT}},
        clarify=clarify_alarm, prepare=prepare_alarm, wants_lang=True,
        describe=lambda a: f"Set an alarm for {when.spoken_when(when.from_iso(a['due']))}",
    ),
    Tool(
        name="list_reminders", group="reminders", risk="read", icon="pc", func=list_reminders,
        description="List the set reminders, alarms and timers, with their numbers and time left.",
        parameters={"type": "object", "properties": {}},
        describe=lambda a: "List reminders",
    ),
    Tool(
        name="cancel_reminder", group="reminders", risk="local", icon="pc", func=cancel_reminder,
        description=("Cancel a reminder, alarm or timer. which: its number, or words from it such as "
                     "'timer' or 'call Amma'. No need to list first."),
        parameters={"type": "object", "properties": {
            "which": {"type": "string", "maxLength": 100}}, "required": ["which"]},
        prepare=prepare_cancel, must_ask=lambda a: a.get("kind") != "timer",
        describe=lambda a: f"Cancel the {a['what']}",
    ),
    Tool(
        name="stopwatch", group="reminders", risk="local", icon="pc", func=stopwatch,
        description="Control the stopwatch.",
        parameters={"type": "object", "properties": {
            "action": {"type": "string", "enum": ["start", "stop", "reset", "read"]}},
            "required": ["action"]},
        describe=lambda a: f"{a['action'].title()} the stopwatch",
    ),
]

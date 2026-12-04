"""Reminders, timers, alarms, notes, to-dos and the stopwatch, in one SQLite file
(data/everyday.db, gitignored). Plain SQL. Every call opens its own connection and closes
it again, so the scheduler thread and the voice threads never share one.

ALERTS
  kind    reminder / timer / alarm
  due_at  local time as ISO text with offset, e.g. 2026-12-04T07:00:00+05:30
  repeat  once / daily / weekdays / weekly
  status  pending -> ringing -> done, or missed -> told. Also cancelled.
A repeating item is the SERIES: it stays pending and its due_at moves on. Each time it
comes due, a one-off copy (the occurrence) is made; that copy is rung, snoozed or missed.

Notes are separate from Block 3's memory: only what you explicitly ask DAS to save.
"""

import sqlite3
from contextlib import contextmanager

from backend import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    due_at TEXT NOT NULL,
    repeat TEXT NOT NULL DEFAULT 'once',
    lang TEXT NOT NULL DEFAULT 'en-IN',
    seconds INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    done_at TEXT
);
CREATE TABLE IF NOT EXISTS stopwatch (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    started_at REAL,
    elapsed REAL NOT NULL DEFAULT 0
);
"""


@contextmanager
def connect():
    """A connection for one job: commits if the block succeeds, always closes."""
    config.EVERYDAY_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.EVERYDAY_DB, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.executescript(_SCHEMA)
        with db:
            yield db
    finally:
        db.close()


def _rows(sql, args=()):
    with connect() as db:
        return [dict(row) for row in db.execute(sql, args)]


def _run(sql, args=()):
    with connect() as db:
        return db.execute(sql, args).lastrowid


def _marks(values):
    return ",".join("?" * len(values))


# ---------- alerts ----------
def add_alert(kind, text, due_at, repeat, lang, created_at, status="pending", seconds=0):
    """seconds: a timer's length, so DAS can say "your 10 minute timer"."""
    return _run("INSERT INTO alerts (kind, text, due_at, repeat, lang, status, created_at, seconds) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, text, due_at, repeat, lang, status, created_at, seconds))


def alerts(*statuses):
    """All alerts with one of these statuses, in the order they were made."""
    return _rows(f"SELECT * FROM alerts WHERE status IN ({_marks(statuses)}) ORDER BY id", statuses)


def set_status(ids, status):
    if ids:
        _run(f"UPDATE alerts SET status = ? WHERE id IN ({_marks(ids)})", (status, *ids))


def move_alert(alert_id, due_at, status="pending"):
    _run("UPDATE alerts SET due_at = ?, status = ? WHERE id = ?", (due_at, status, alert_id))


# ---------- notes and to-dos ----------
def add_note(kind, text, created_at):
    return _run("INSERT INTO notes (kind, text, created_at) VALUES (?, ?, ?)", (kind, text, created_at))


def notes(kind=None):
    """Notes and open or finished to-dos, oldest first. kind None = both."""
    if kind is None:
        return _rows("SELECT * FROM notes ORDER BY id")
    return _rows("SELECT * FROM notes WHERE kind = ? ORDER BY id", (kind,))


def finish_todo(note_id, done_at):
    _run("UPDATE notes SET done = 1, done_at = ? WHERE id = ?", (done_at, note_id))


def delete_note(note_id):
    _run("DELETE FROM notes WHERE id = ?", (note_id,))


# ---------- stopwatch ----------
def stopwatch():
    """(started_at epoch seconds or None when stopped, seconds counted before that)."""
    rows = _rows("SELECT started_at, elapsed FROM stopwatch WHERE id = 1")
    return (rows[0]["started_at"], rows[0]["elapsed"]) if rows else (None, 0.0)


def save_stopwatch(started_at, elapsed):
    _run("INSERT OR REPLACE INTO stopwatch (id, started_at, elapsed) VALUES (1, ?, ?)",
         (started_at, elapsed))

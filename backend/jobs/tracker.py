"""The application tracker: data/jobs.db (SQLite) and jobs/tracker.csv.

"job 2" always means item 2 of the LAST LIST SHOWN. That list is saved as job ids in the
table "shown" and never re-sorted; only showing a new list replaces it.
"""

import csv
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

from backend import config
from backend.storage import everyday_db

STATUSES = ("found", "applied", "replied", "interview", "rejected", "follow-up")
FOLLOW_UP_DAYS = 5
CSV_COLUMNS = ("status", "score", "company", "title", "location", "source", "url", "found_at", "applied_at",
               "folder")
_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, company TEXT, title TEXT, location TEXT, url TEXT, source TEXT,
    description TEXT, score INTEGER, reasons TEXT, missing TEXT, status TEXT NOT NULL DEFAULT 'found',
    found_at TEXT, applied_at TEXT, folder TEXT, energy INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS shown (number INTEGER PRIMARY KEY, job_id TEXT NOT NULL);
"""


@contextmanager
def connect():
    config.JOBS_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.JOBS_DB, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.executescript(_SCHEMA)
        with db:
            yield db
    finally:
        db.close()


def _row(row):
    row = dict(row)
    row["reasons"] = json.loads(row["reasons"] or "[]")
    row["missing"] = json.loads(row["missing"] or "[]")
    return row


def save(scored, now=None):
    """scored: job dicts with id, score, reasons, missing. A job seen before keeps its status."""
    now = (now or datetime.now()).isoformat(timespec="seconds")
    with connect() as db:
        for one in scored:
            db.execute(
                "INSERT INTO jobs (id, company, title, location, url, source, description, score, reasons, "
                "missing, found_at, energy) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "score=excluded.score, reasons=excluded.reasons, missing=excluded.missing, "
                "description=excluded.description, energy=excluded.energy",
                (one["id"], one["company"], one["title"], one["location"], one["url"], one["source"],
                 one["description"], one["score"], json.dumps(one["reasons"]), json.dumps(one["missing"]), now, int(bool(one.get("energy")))))


def get(job_id):
    with connect() as db:
        row = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return _row(row) if row else None


def with_status(status=""):
    """Best score first."""
    sql = "SELECT * FROM jobs" + (" WHERE status = ?" if status else "") + " ORDER BY score DESC, found_at DESC"
    with connect() as db:
        return [_row(row) for row in db.execute(sql, (status,) if status else ())]


def counts():
    """{"found": every job ever tracked, "applied": the ones you applied to}. Numbers only
    (for the dashboard). Does not create the database."""
    if not config.JOBS_DB.exists():
        return {"found": 0, "applied": 0}
    with connect() as db:
        row = db.execute("SELECT COUNT(*) AS found, COUNT(applied_at) AS applied FROM jobs").fetchone()
    return {"found": row["found"], "applied": row["applied"]}


def show(job_ids):
    """This list is now what "job N" refers to."""
    with connect() as db:
        db.execute("DELETE FROM shown")
        db.executemany("INSERT INTO shown (number, job_id) VALUES (?, ?)", enumerate(job_ids, start=1))


def shown_job(number):
    with connect() as db:
        row = db.execute("SELECT jobs.* FROM shown JOIN jobs ON jobs.id = shown.job_id WHERE number = ?",
                         (number,)).fetchone()
    return _row(row) if row else None


def set_status(job_id, status, lang="en-IN", now=None):
    """Returns the follow-up time if a reminder was made, else None."""
    assert status in STATUSES, status
    now = now or datetime.now().astimezone()
    one = get(job_id)
    due = None
    with connect() as db:
        db.execute("UPDATE jobs SET status = ? WHERE id = ?", (status, job_id))
        if status == "applied" and not one["applied_at"]:        # only the first time
            db.execute("UPDATE jobs SET applied_at = ? WHERE id = ?", (now.isoformat(timespec="seconds"), job_id))
            due = (now + timedelta(days=FOLLOW_UP_DAYS)).replace(hour=10, minute=0, second=0, microsecond=0)
    if due:
        everyday_db.add_alert("reminder", f"follow up on your application to {one['company']}",
                              due.isoformat(), "once", lang, now.isoformat(timespec="seconds"))
    export_csv()
    return due


def set_folder(job_id, folder):
    with connect() as db:
        db.execute("UPDATE jobs SET folder = ? WHERE id = ?", (str(folder), job_id))
    export_csv()


def _safe_cell(value):
    """A cell starting with = + - @ would run as a formula in Excel, and job text is outside text."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def export_csv():
    config.JOBS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.JOBS_DIR / "tracker.csv"
    try:
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(CSV_COLUMNS)
            for one in with_status():
                writer.writerow([_safe_cell(one[column]) for column in CSV_COLUMNS])
    except OSError as e:                          # usually: the file is open in Excel
        print(f"[DAS] Could not write tracker.csv ({type(e).__name__}). Is it open?")
    return path

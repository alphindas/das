"""Notices when a reminder, timer or alarm is due.

A small thread looks at the database once a second. It never makes a sound: it queues what
is due and sets `due_event`, which wakes the voice loop; backend/ring.py does the ringing.
So an alarm never talks over DAS: it waits until the current reply is finished.

MISSED = found more than 2 minutes late (PC off or asleep, DAS not running), or rung until
it stopped by itself. A missed item is never rung late. It is said once, the next time you
talk to DAS, and then marked "told".
"""

import threading
from datetime import timedelta

from backend import config
from backend.storage import everyday_db as db
from backend.tools import when

CHECK_SECONDS = 1.0


class Scheduler:
    def __init__(self, on_missed=None, clock=when.now):
        self.on_missed = on_missed or (lambda: None)     # something new was missed
        self.clock = clock
        self.due_event = threading.Event()               # something is waiting to ring
        self._queue = []                                 # ids of occurrences waiting to ring
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    # ---------- the thread ----------
    def start(self):
        self.recover()
        self.check()
        self._thread = threading.Thread(target=self._run, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.wait(CHECK_SECONDS):
            try:
                self.check()
            except Exception as e:      # a locked file must not end the alarms for good
                print(f"[DAS] Scheduler error: {type(e).__name__}")

    def recover(self):
        """DAS stopped while something was ringing or waiting to ring: it was missed."""
        db.set_status([row["id"] for row in db.alerts("ringing")], "missed")

    # ---------- what is due ----------
    def check(self):
        moment = self.clock()
        newly_missed = False
        for row in db.alerts("pending"):
            due = when.from_iso(row["due_at"])
            if due > moment:
                continue
            if row["repeat"] != "once":
                due = self._advance(row, due, moment)
            late = (moment - due).total_seconds() > config.MISSED_GRACE_SECONDS
            status = "missed" if late else "ringing"
            alert_id = self._occurrence(row, due, status)
            print(f"[DAS] {row['kind']} {alert_id} is due" + (" (missed)." if late else "."))
            if late:
                newly_missed = True
            else:
                with self._lock:
                    self._queue.append(alert_id)
                self.due_event.set()
        if newly_missed:
            self.on_missed()

    def _advance(self, row, due, moment):
        """A repeating series: move it to its next future time. Returns the latest time that
        has come (if the PC was off for days, only one miss is reported)."""
        following = when.next_repeat(due, row["repeat"])
        while following <= moment:
            due, following = following, when.next_repeat(following, row["repeat"])
        db.move_alert(row["id"], following.isoformat(timespec="seconds"))
        return due

    def _occurrence(self, row, due, status):
        """The one-off item that is rung or missed. For a one-off, that is the row itself."""
        if row["repeat"] == "once":
            db.set_status([row["id"]], status)
            return row["id"]
        return db.add_alert(row["kind"], row["text"], due.isoformat(timespec="seconds"), "once",
                            row["lang"], row["created_at"], status, row["seconds"])

    # ---------- for the voice loop ----------
    def take(self):
        """Everything waiting to ring (it is rung together: one "stop" stops all)."""
        with self._lock:
            ids, self._queue = set(self._queue), []
            self.due_event.clear()
        return [row for row in db.alerts("ringing") if row["id"] in ids]

    def done(self, rows):
        db.set_status([row["id"] for row in rows], "done")

    def miss(self, rows):
        db.set_status([row["id"] for row in rows], "missed")
        if rows:
            self.on_missed()

    def snooze(self, rows, minutes):
        later = (self.clock() + timedelta(minutes=minutes)).isoformat(timespec="seconds")
        for row in rows:
            db.move_alert(row["id"], later)

    def missed(self):
        """Missed and not yet told, oldest first."""
        return sorted(db.alerts("missed"), key=lambda r: when.from_iso(r["due_at"]))

    def told(self, rows):
        db.set_status([row["id"] for row in rows], "told")

"""What rings, what is missed, repeats, snooze, and restarts. A fake clock; no thread."""

from backend.scheduler import Scheduler
from backend.storage import everyday_db as db


def make(clock):
    told = []
    return Scheduler(on_missed=lambda: told.append(True), clock=clock), told


def add(due="2026-12-03T15:05:00+05:30", kind="reminder", repeat="once", text="call Amma"):
    return db.add_alert(kind, text, due, repeat, "en-IN", "2026-12-03T15:00:00+05:30")


def test_not_yet_due(clock):
    scheduler, _ = make(clock)
    add()
    scheduler.check()
    assert not scheduler.due_event.is_set() and scheduler.take() == []


def test_due_is_queued_and_wakes_the_loop(clock):
    scheduler, missed = make(clock)
    number = add()
    clock.forward(minutes=5, seconds=1)
    scheduler.check()
    assert scheduler.due_event.is_set() and missed == []
    rows = scheduler.take()
    assert [r["id"] for r in rows] == [number] and not scheduler.due_event.is_set()
    scheduler.done(rows)
    assert db.alerts("pending", "ringing", "missed") == []


def test_more_than_two_minutes_late_is_missed_not_rung(clock):
    scheduler, missed = make(clock)
    add()
    clock.forward(minutes=8)
    scheduler.check()
    assert missed == [True] and not scheduler.due_event.is_set()
    assert [r["text"] for r in scheduler.missed()] == ["call Amma"]
    scheduler.told(scheduler.missed())
    scheduler.check()
    assert scheduler.missed() == []                         # told once, never again


def test_a_repeating_item_stays_and_moves_on(clock):
    scheduler, _ = make(clock)
    series = add(repeat="daily")
    clock.forward(minutes=5)
    scheduler.check()
    rows = scheduler.take()
    assert rows[0]["id"] != series and rows[0]["repeat"] == "once"
    pending = db.alerts("pending")
    assert [(r["id"], r["due_at"][:16]) for r in pending] == [(series, "2026-12-04T15:05")]
    scheduler.done(rows)
    scheduler.check()
    assert len(db.alerts("pending")) == 1


def test_pc_off_for_days_reports_one_miss(clock):
    scheduler, _ = make(clock)
    add(repeat="daily")
    clock.forward(days=3, hours=1)
    scheduler.check()
    assert [r["due_at"][:10] for r in scheduler.missed()] == ["2026-12-06"]
    assert [r["due_at"][:10] for r in db.alerts("pending")] == ["2026-12-07"]


def test_a_repeating_item_found_on_time_after_days_off_rings(clock):
    scheduler, _ = make(clock)
    add(repeat="daily")
    clock.forward(days=2, minutes=5)
    scheduler.check()
    assert scheduler.take()[0]["due_at"][:16] == "2026-12-05T15:05"


def test_snooze(clock):
    scheduler, _ = make(clock)
    add(kind="alarm")
    clock.forward(minutes=5)
    scheduler.check()
    rows = scheduler.take()
    scheduler.done(rows)
    scheduler.snooze(rows, 10)
    clock.forward(minutes=9)
    scheduler.check()
    assert scheduler.take() == []
    clock.forward(minutes=1)
    scheduler.check()
    assert [r["id"] for r in scheduler.take()] == [rows[0]["id"]]


def test_unanswered_counts_as_missed(clock):
    scheduler, missed = make(clock)
    add(kind="timer")
    clock.forward(minutes=5)
    scheduler.check()
    scheduler.miss(scheduler.take())
    assert missed == [True] and len(scheduler.missed()) == 1


def test_restart_while_ringing_is_missed(clock):
    scheduler, _ = make(clock)
    add(kind="alarm")
    clock.forward(minutes=5)
    scheduler.check()                       # "ringing", then DAS stops
    fresh, _ = make(clock)
    fresh.recover()
    fresh.check()
    assert len(fresh.missed()) == 1 and not fresh.due_event.is_set()


def test_cancelled_while_waiting_does_not_ring(clock):
    scheduler, _ = make(clock)
    number = add()
    clock.forward(minutes=5)
    scheduler.check()
    db.set_status([number], "cancelled")
    assert scheduler.take() == []

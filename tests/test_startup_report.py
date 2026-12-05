"""The loading screen's list of startup steps. No real network, no real models."""

from types import SimpleNamespace

import pytest

from backend import startup, voice_loop
from backend.startup import STEPS, StartupReport


def status_of(report, step):
    return next(row for row in report.message()["steps"] if row["id"] == step)


def finish_all(report, except_=()):
    for step, _, _ in STEPS:
        if step not in except_:
            report.ok(step)


def test_percent_is_the_share_of_finished_steps_and_every_change_is_sent():
    sent = []
    report = StartupReport(send=sent.append)
    assert report.message()["percent"] == 0

    report.begin("core")
    assert sent[-1]["percent"] == 0                 # running is not finished
    report.ok("core")
    report.warn("network", "Offline: local voice only")
    assert sent[-1]["percent"] == 25                # 2 of 8, a warning counts as finished
    assert [row["id"] for row in sent[-1]["steps"]] == [step for step, _, _ in STEPS]

    before = len(sent)
    report.ok("core")                               # nothing changed: nothing sent
    assert len(sent) == before


def test_done_only_when_every_essential_step_is_ok():
    report = StartupReport()
    finish_all(report, except_=("tools",))
    assert report.message()["done"] is False
    report.ok("tools")
    assert report.message()["done"] is True
    assert report.message()["percent"] == 100


def test_a_failed_optional_step_does_not_block_startup():
    report = StartupReport()
    finish_all(report, except_=("google", "groq"))
    report.warn("google", "Not connected: no mail or calendar")
    report.fail("groq", "Can't reach Groq")
    assert report.message()["done"] is True


def test_a_failed_essential_step_is_never_done_and_the_error_goes_on():
    report = StartupReport()
    finish_all(report, except_=("wake",))
    with pytest.raises(FileNotFoundError):
        with report.step("wake", "The wake word model could not load"):
            raise FileNotFoundError(r"C:\Users\someone\secret\hey.onnx")
    row = status_of(report, "wake")
    assert row["status"] == "failed"
    assert row["reason"] == "The wake word model could not load (FileNotFoundError)"
    assert "Users" not in row["reason"]
    assert report.message()["done"] is False


def test_a_step_that_is_still_running_becomes_a_warning_after_its_time():
    report = StartupReport()
    finish_all(report, except_=("memory",))
    report.begin("memory")
    assert report.message()["done"] is False
    report.warn_if_running("memory", "Still loading in the background")
    assert report.message()["done"] is True
    report.ok("memory")                             # it can still finish later
    report.warn_if_running("memory", "Still loading in the background")
    assert status_of(report, "memory")["status"] == "ok"


def test_offline_pc_is_a_warning(monkeypatch):
    monkeypatch.setattr(startup, "_adapter_is_up", lambda: False)
    report = StartupReport()
    startup.check_network(report)
    assert status_of(report, "network")["status"] == "warn"


def test_groq_check_only_connects(monkeypatch):
    def refused(host, seconds):
        assert host == "api.groq.com"
        raise ConnectionRefusedError("10.0.0.1 refused")

    monkeypatch.setattr(startup, "_tls_connects", refused)
    report = StartupReport()
    startup.check_groq(report)
    row = status_of(report, "groq")
    assert row["status"] == "warn" and "10.0.0.1" not in row["reason"]

    monkeypatch.setattr(startup, "_tls_connects", lambda host, seconds: True)
    startup.check_groq(report)
    assert status_of(report, "groq")["status"] == "ok"


@pytest.mark.parametrize("connected,notice,age,status,reason", [
    (False, None, None, "warn", "Not connected: no mail or calendar"),
    (True, None, 1, "ok", None),
    (True, "ends in about 1 day", 6, "warn", "Login ends soon"),
    (True, "has probably ended", 9, "warn", "Login has probably ended"),
])
def test_google_check(monkeypatch, connected, notice, age, status, reason):
    monkeypatch.setattr(startup.google_auth, "is_connected", lambda: connected)
    monkeypatch.setattr(startup.google_auth, "login_notice", lambda: notice)
    monkeypatch.setattr(startup.google_auth, "login_age_days", lambda: age)
    report = StartupReport()
    startup.check_google(report)
    row = status_of(report, "google")
    assert (row["status"], row["reason"]) == (status, reason)


def test_memory_model_not_downloaded(memory_model):
    memory_model.installed = False
    report = StartupReport()
    startup.load_memory_model(report, then=lambda: None)
    row = status_of(report, "memory")
    assert row["status"] == "warn" and "not downloaded" in row["reason"]


@pytest.mark.parametrize("loads", [True, False])
def test_memory_model_loading(monkeypatch, memory_model, loads):
    memory_model.installed = True
    called = []

    def load_now(then=None, failed=None):
        (then if loads else failed)()

    monkeypatch.setattr(startup.embed, "load_in_background", load_now)
    report = StartupReport()
    startup.load_memory_model(report, then=lambda: called.append("backfill"))
    assert status_of(report, "memory")["status"] == ("ok" if loads else "warn")
    assert called == (["backfill"] if loads else [])


def test_a_microphone_that_is_not_ready_shows_red_then_green(monkeypatch):
    monkeypatch.setattr(voice_loop.time, "sleep", lambda seconds: None)
    seen = []
    report = StartupReport(send=lambda message: seen.append(
        next(row["status"] for row in message["steps"] if row["id"] == "speech")))
    attempts = [OSError("no device"), None]

    def start():
        error = attempts.pop(0)
        if error:
            raise error

    assistant = SimpleNamespace(startup=report, show_error=lambda e: None,
                                mic=SimpleNamespace(start=start, _refresh=lambda: None))
    with report.step("speech", "Speech could not start"):
        voice_loop.Assistant.open_microphone_when_ready(assistant)
    report.ok("speech")
    assert seen == ["running", "failed", "ok"]

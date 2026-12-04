"""Let the tests import the backend package from the project folder."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def no_real_state_files(monkeypatch, tmp_path):
    """Tests never read or write the real data/ files (usage counts, rate-limit marks,
    reminders and notes)."""
    from backend import config
    from backend.audio import failover
    from backend.observability.usage import SarvamUsage

    monkeypatch.setattr(config, "GROQ_LIMITS_FILE", tmp_path / "groq_limits.json")
    monkeypatch.setattr(config, "SARVAM_USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(config, "EVERYDAY_DB", tmp_path / "everyday.db")
    monkeypatch.setattr(config, "FX_CACHE_FILE", tmp_path / "fx_rates.json")
    monkeypatch.setattr(failover, "_health", failover.SarvamHealth(SarvamUsage()))


class FakeSpeakers:
    """Stands in for the Windows volume."""

    def __init__(self):
        self.percent, self.muted = 80.0, False
        self.changes = []

    def get(self):
        return self.percent, self.muted

    def put(self, percent=None, muted=None):
        self.changes.append((percent, muted))
        if percent is not None:
            self.percent = percent
        if muted is not None:
            self.muted = muted


@pytest.fixture(autouse=True)
def speakers(monkeypatch):
    """Tests never change the real volume."""
    from backend.audio import system_volume

    fake = FakeSpeakers()
    monkeypatch.setattr(system_volume, "get", fake.get)
    monkeypatch.setattr(system_volume, "put", fake.put)
    return fake


@pytest.fixture(autouse=True)
def no_real_windows(monkeypatch):
    """Tests never close a real window."""
    from backend.tools import system

    monkeypatch.setattr(system, "list_windows", lambda: [])
    monkeypatch.setattr(system, "ask_to_close", lambda hwnd: None)


class Clock:
    def __init__(self, moment):
        self.moment = moment

    def __call__(self):
        return self.moment

    def forward(self, **kwargs):
        from datetime import timedelta
        self.moment += timedelta(**kwargs)


@pytest.fixture
def clock(monkeypatch):
    """Thursday 3 December 2026, 3:00 PM in Kerala."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from backend import config
    from backend.tools import when

    monkeypatch.setattr(config, "TIMEZONE", "Asia/Kolkata")
    fake = Clock(datetime(2026, 12, 3, 15, 0, tzinfo=ZoneInfo("Asia/Kolkata")))
    monkeypatch.setattr(when, "now", fake)
    return fake


@pytest.fixture
def call(clock):
    """Run a tool the way the LLM does, through the real executor.
    call(name, args, answer=True) -> (result, questions asked, context). said: your words."""
    import json

    from backend.tools.executor import Executor, ToolContext

    executor = Executor()

    def run(name, args=None, answer=True, ctx=None, lang="en-IN", said="set it for 7 AM"):
        asked = []
        ctx = ctx or ToolContext(lang=lang)
        ctx.user_text = ctx.user_text or said
        ctx.ask_approval = lambda question, details=None: asked.append(question) or answer
        return executor.run_call(name, json.dumps(args or {}), ctx), asked, ctx

    return run

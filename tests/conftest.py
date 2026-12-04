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


class FakeWindows:
    """Stands in for the radios, brightness, dark mode, lock and sleep."""

    def __init__(self):
        self.radios = {"wifi": True, "bluetooth": True}
        self.brightness = 60
        self.dark = False
        self.cable = False
        self.done = []               # everything that would have changed the PC

    def set_radio(self, name, on):
        self.radios[name] = on
        self.done.append((name, on))

    def powershell(self, script):
        import re
        from types import SimpleNamespace

        found = re.search(r"Brightness=(\d+)", script)
        if found:
            self.brightness = int(found.group(1))
            self.done.append(("brightness", self.brightness))
        return SimpleNamespace(returncode=0, stdout=f"{self.brightness}\n", stderr="")

    def put_dark_mode(self, on):
        self.dark = on
        self.done.append(("dark_mode", on))


@pytest.fixture(autouse=True)
def windows(monkeypatch):
    """Tests never switch a radio off, lock the PC, put it to sleep or open Settings."""
    import os

    from backend.tools import windows_settings as ws

    fake = FakeWindows()
    monkeypatch.setattr(ws, "set_radio", fake.set_radio)
    monkeypatch.setattr(ws, "radio_is_on", lambda name: fake.radios[name])
    monkeypatch.setattr(ws, "cable_is_connected", lambda: fake.cable)
    monkeypatch.setattr(ws, "_powershell", fake.powershell)
    monkeypatch.setattr(ws, "dark_mode_is_on", lambda: fake.dark)
    monkeypatch.setattr(ws, "put_dark_mode", fake.put_dark_mode)
    monkeypatch.setattr(ws, "lock_pc", lambda: fake.done.append(("lock", True)))
    monkeypatch.setattr(ws, "sleep_pc", lambda: fake.done.append(("sleep", True)))
    monkeypatch.setattr(os, "startfile", lambda target: fake.done.append(("open", str(target))), raising=False)
    return fake


class FakeMedia:
    """Stands in for the browser, YouTube, the media controls, media keys and the audio meters."""

    def __init__(self):
        self.opened = []             # web addresses that would have been opened
        self.controls = []           # play / pause / next / previous asked of Windows
        self.keys = []               # media and volume keys that would have been pressed
        self.session = True          # what Windows' media controls answer: True, False or None
        self.other_playing = False
        self.searches = []           # (query, key) sent to YouTube
        self.answer = None           # the FakeResponse (or exception) the search gives


@pytest.fixture(autouse=True)
def no_real_media(monkeypatch):
    """Tests never open a browser, call YouTube, press a media key or read real sound."""
    from backend.audio import other_audio
    from backend.tools import media, pc

    fake = FakeMedia()

    def search(query, key):
        fake.searches.append((query, key))
        if isinstance(fake.answer, Exception):
            raise fake.answer
        assert fake.answer is not None, "this test did not expect a YouTube search"
        return fake.answer

    monkeypatch.setattr(pc.webbrowser, "open", lambda url: fake.opened.append(url) or True)
    monkeypatch.setattr(pc, "_press", lambda vk, times: fake.keys.append((vk, times)))
    monkeypatch.setattr(media, "control_session", lambda action: fake.controls.append(action) or fake.session)
    monkeypatch.setattr(media, "_search", search)
    monkeypatch.setattr(media, "_used_up_until", None)
    monkeypatch.setattr(other_audio, "other_app_playing", lambda: fake.other_playing)
    return fake

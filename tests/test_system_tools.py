"""Battery, exact volume and polite closing. No real windows or volume (see conftest)."""

import inspect
from types import SimpleNamespace

import pytest

from backend.tools import pc, system
from backend.tools.base import ToolError


def windows(monkeypatch, rows, closes=True):
    """rows: (handle, title, program). A close request removes the window if `closes`."""
    open_now, asked = list(rows), []

    def ask(hwnd):
        asked.append(hwnd)
        if closes:
            open_now[:] = [r for r in open_now if r[0] != hwnd]
    monkeypatch.setattr(system, "list_windows", lambda: list(open_now))
    monkeypatch.setattr(system, "ask_to_close", ask)
    return asked


def test_close_only_that_apps_windows(monkeypatch):
    asked = windows(monkeypatch, [(1, "a - Notepad", "notepad.exe"), (2, "b - Notepad", "notepad.exe"),
                                  (3, "Inbox - Chrome", "chrome.exe")])
    assert system.close_app("notepad") == "Closed Notepad."
    assert asked == [1, 2]


def test_store_apps_are_found_by_title(monkeypatch):
    asked = windows(monkeypatch, [(7, "Calculator", "applicationframehost.exe"),
                                  (8, "Settings", "applicationframehost.exe")])
    assert system.close_app("calculator") == "Closed Calculator."
    assert asked == [7]


def test_a_window_that_stays_open_is_not_called_closed(monkeypatch):
    windows(monkeypatch, [(1, "*a - Notepad", "notepad.exe")], closes=False)
    monkeypatch.setattr(system, "CLOSE_WAIT_SECONDS", 0.1)
    out = system.close_app("notepad")
    assert "still open" in out and "Nothing was forced" in out


def test_not_open_and_explorer(monkeypatch):
    windows(monkeypatch, [])
    assert system.close_app("chrome") == "Chrome has no open window."
    with pytest.raises(ToolError, match="taskbar"):
        system.close_app("explorer")


def test_there_is_no_force_kill_anywhere():
    source = inspect.getsource(system).lower()
    for forbidden in ("taskkill", "terminateprocess", ".kill(", ".terminate(", "wm_destroy"):
        assert forbidden not in source


def test_exact_volume(speakers):
    speakers.muted = True
    assert pc.volume("set", percent=30) == "Volume set to 30 percent."
    assert (speakers.percent, speakers.muted) == (30, False)
    with pytest.raises(ToolError):
        pc.volume("set")


def test_battery(monkeypatch):
    monkeypatch.setattr(system.psutil, "sensors_battery",
                        lambda: SimpleNamespace(percent=64.4, power_plugged=False, secsleft=5400))
    assert system.system_info("battery") == "Battery 64 percent, on battery, about 1 hour 30 minutes left."
    monkeypatch.setattr(system.psutil, "sensors_battery",
                        lambda: SimpleNamespace(percent=100, power_plugged=True, secsleft=-2))
    assert system.system_info("battery") == "Battery 100 percent, plugged in."
    monkeypatch.setattr(system.psutil, "sensors_battery",
                        lambda: SimpleNamespace(percent=78, power_plugged=False, secsleft=4294967295))
    assert system.system_info("battery") == "Battery 78 percent, on battery."
    monkeypatch.setattr(system.psutil, "sensors_battery", lambda: None)
    assert "no battery" in system.system_info("battery")


def test_all_system_figures_use_the_real_pc():
    out = system.system_info("all")
    assert "CPU" in out and "Memory" in out and "Drive C:" in out

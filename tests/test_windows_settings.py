"""windows_setting and power. Everything that would change the PC is faked in conftest.py."""

import json
from datetime import timedelta

import pytest

from backend import config
from backend.storage import everyday_db
from backend.tools import windows_settings as ws
from backend.tools.executor import Executor, ToolContext
from backend.ui_server import UiServer
from backend.voice_loop import Assistant


def run(name, args, answer=True, lang="en-IN"):
    asked, said = [], []
    ctx = ToolContext(lang=lang)
    ctx.ask_approval = lambda question, details=None: asked.append(question) or answer
    ctx.speak = said.append
    out = Executor().run_call(name, json.dumps(args), ctx)
    return out, asked, said, ctx


# ---------- asking ----------
@pytest.mark.parametrize("args", [{"setting": "wifi", "action": "off"}, {"setting": "bluetooth", "action": "off"}])
def test_turning_a_radio_off_asks_and_no_means_nothing_changes(windows, args):
    out, asked, _, _ = run("windows_setting", args, answer=False)
    assert len(asked) == 1 and asked[0].endswith("off?") and "NOT done" in out
    assert windows.done == []


@pytest.mark.parametrize("args", [
    {"setting": "wifi", "action": "on"}, {"setting": "bluetooth", "action": "on"},
    {"setting": "wifi", "action": "status"}, {"setting": "bluetooth", "action": "status"},
    {"setting": "brightness", "action": "set", "percent": 40}, {"setting": "dark_mode", "action": "on"},
])
def test_everything_else_does_not_ask(args):
    _, asked, _, _ = run("windows_setting", args)
    assert asked == []


@pytest.mark.parametrize("action", ["lock", "sleep"])
def test_lock_and_sleep_always_ask(windows, action, monkeypatch):
    monkeypatch.setattr(ws, "SLEEP_DELAY_SECONDS", 0)
    out, asked, _, _ = run("power", {"action": action}, answer=False)
    assert len(asked) == 1 and windows.done == [] and "NOT done" in out


def test_lock_after_yes(windows):
    out, asked, _, _ = run("power", {"action": "lock"})
    assert out == "The PC is locked." and asked == ["Lock the PC?"] and windows.done == [("lock", True)]


def test_sleep_waits_so_the_reply_can_be_said(monkeypatch, windows):
    timers = []

    class FakeTimer:
        def __init__(self, seconds, job):
            timers.append((seconds, job))

        def start(self):
            pass

    monkeypatch.setattr(ws.threading, "Timer", FakeTimer)
    out, _, _, _ = run("power", {"action": "sleep"})
    assert "in 6 seconds" in out and windows.done == [] and timers == [(6, ws.sleep_pc)]


def test_the_sleep_question_mentions_an_alarm_of_the_next_day():
    from datetime import datetime
    now = datetime.now().astimezone()
    everyday_db.add_alert("alarm", "", (now + timedelta(days=3)).isoformat(), "once", "en-IN", now.isoformat())
    assert ws.describe_power({"action": "sleep"}) == "Put the PC to sleep"
    everyday_db.add_alert("alarm", "", (now + timedelta(hours=5)).isoformat(), "once", "en-IN", now.isoformat())
    question = ws.describe_power({"action": "sleep"})
    assert question.startswith("I can't ring while the PC sleeps, and you have: Alarm ")
    assert question.endswith("Put the PC to sleep")


def test_the_wifi_question_warns_unless_there_is_a_cable(windows):
    _, asked, _, _ = run("windows_setting", {"setting": "wifi", "action": "off"}, answer=False)
    assert asked == ["I think online, so without Wi-Fi I can't understand most requests. Turn Wi-Fi off?"]
    windows.cable = True
    _, asked, _, _ = run("windows_setting", {"setting": "wifi", "action": "off"}, answer=False)
    assert asked[0].startswith("The network cable is connected")


# ---------- Wi-Fi off: DAS says the last word itself ----------
def test_after_wifi_off_the_model_is_not_asked_again(windows):
    _, _, said, ctx = run("windows_setting", {"setting": "wifi", "action": "off"})
    assert windows.done == [("wifi", False)] and ctx.end_reply and "Wi-Fi on" in said[0]
    _, _, said, ctx = run("windows_setting", {"setting": "wifi", "action": "off"}, lang="ml-IN")
    assert said[0].startswith("വൈഫൈ ഓഫ് ആക്കി")


def test_with_a_cable_the_model_answers_as_usual(windows):
    windows.cable = True
    out, _, said, ctx = run("windows_setting", {"setting": "wifi", "action": "off"})
    assert out == "Wi-Fi is now off." and said == [] and not ctx.end_reply


# ---------- the settings ----------
def test_status_and_on(windows):
    windows.radios["bluetooth"] = False
    assert run("windows_setting", {"setting": "bluetooth", "action": "status"})[0] == "Bluetooth is off."
    assert run("windows_setting", {"setting": "bluetooth", "action": "on"})[0] == "Bluetooth is now on."
    assert windows.done == [("bluetooth", True)]


def test_brightness(windows):
    assert run("windows_setting", {"setting": "brightness", "action": "set", "percent": 40})[0] \
        == "Brightness set to 40 percent."
    assert run("windows_setting", {"setting": "brightness", "action": "up"})[0] == "Brightness set to 50 percent."
    assert run("windows_setting", {"setting": "brightness", "action": "status"})[0] == "Brightness is 50 percent."
    windows.brightness = 5
    assert run("windows_setting", {"setting": "brightness", "action": "down"})[0] == "Brightness set to 0 percent."
    assert run("windows_setting", {"setting": "brightness", "action": "set"})[0].startswith("Error")
    assert run("windows_setting", {"setting": "brightness", "action": "off"})[0].startswith("Error")


@pytest.mark.parametrize("percent", ["40; Stop-Computer", 40.5, 101, -1, True])
def test_only_a_whole_number_reaches_powershell(windows, percent):
    out = run("windows_setting", {"setting": "brightness", "action": "set", "percent": percent})[0]
    assert out.startswith("Error") and windows.done == []


def test_a_screen_without_software_brightness(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(ws, "_powershell", lambda s: SimpleNamespace(returncode=1, stdout="", stderr="no"))
    for action in ("status", "up"):
        out = run("windows_setting", {"setting": "brightness", "action": action})[0]
        assert "external monitor" in out


def test_dark_mode(windows):
    assert run("windows_setting", {"setting": "dark_mode", "action": "on"})[0] == "Dark mode is now on."
    assert run("windows_setting", {"setting": "dark_mode", "action": "status"})[0] == "Dark mode is on."
    assert run("windows_setting", {"setting": "dark_mode", "action": "set"})[0].startswith("Error")


def test_do_not_disturb_only_opens_settings(windows):
    out = run("windows_setting", {"setting": "do_not_disturb", "action": "on"})[0]
    assert "nothing was changed" in out and windows.done == [("open", "ms-settings:notifications")]


# ---------- "wifi on" without the model ----------
@pytest.mark.parametrize("text", ["Wi-Fi on.", "wifi on", "Turn on the Wi-Fi.", "turn wi fi on", "വൈഫൈ ഓൺ ആക്കൂ"])
def test_wifi_on_is_recognised(text):
    assert ws.is_wifi_on_request(text)


@pytest.mark.parametrize("text", ["Wi-Fi off", "is the wifi on", "turn on wifi and open YouTube",
                                  "add 'turn on wifi' to my to-dos", "", "turn on bluetooth"])
def test_other_requests_go_to_the_model(text):
    assert not ws.is_wifi_on_request(text)


def offline_assistant():
    assistant = Assistant.__new__(Assistant)      # no microphone, no model
    assistant.sent, assistant.said = [], []
    assistant.send = assistant.sent.append

    class Said:
        barge_in = False
        sound_ended_at = None

    assistant.say = lambda line, lang: assistant.said.append((line, lang)) or Said()
    return assistant


def test_a_spoken_wifi_on_never_reaches_the_model(windows):
    assistant = offline_assistant()
    assert assistant.respond(None, "Wi-Fi on.", "en-IN", None) == (False, None)
    assert windows.done == [("wifi", True)] and assistant.said == [("Wi-Fi is on.", "en-IN")]


def test_a_typed_silent_one_is_shown(windows):
    assistant = offline_assistant()
    assistant.respond(None, "wifi on", "en-IN", None, typed=True, silent=True)
    assert assistant.said == [] and assistant.sent[-1]["text"] == "Wi-Fi is on."


def test_a_failure_is_said(monkeypatch):
    def broken(name, on):
        raise OSError("no")

    monkeypatch.setattr(ws, "set_radio", broken)
    assistant = offline_assistant()
    assistant.respond(None, "wifi on", "ml-IN", None)
    assert assistant.said == [(ws.WIFI_ON_FAILED["ml-IN"], "ml-IN")]


def test_the_tray_message():
    got = []
    server = UiServer(on_approve=None, waiting_approvals=list, get_levels=None,
                      on_wifi_on=lambda: got.append(True))
    server._handle_message(json.dumps({"type": "wifi_on"}))
    assert got == [True]


def test_the_settings_tools_are_in_both_bundles(monkeypatch):
    monkeypatch.setattr(config, "DEV", False)
    for route in ("small", "big"):
        names = [s["function"]["name"] for s in Executor().schemas(route)]
        assert {"windows_setting", "power", "find_file", "read_screen"} <= set(names)

"""The dashboard panels: real data only, nothing private. Windows, weather and Groq are faked."""

import json
from types import SimpleNamespace

import pytest

from backend import config, dashboard
from backend.coding import job as coding
from backend.jobs import tracker
from backend.storage import everyday_db
from backend.tools import weather


class FakeAssistant:
    def __init__(self):
        self.sent, self.state = [], "sleeping"
        self.limits = dashboard.router.Limits()
        self.agent = SimpleNamespace(last_turn=None)
        self.conversation_on, self.conversation = True, None

    def send(self, message):
        self.sent.append(message)


@pytest.fixture
def board(monkeypatch):
    monkeypatch.setattr(coding.manager, "_job", None)
    monkeypatch.setattr(coding.manager, "last", None)
    assistant = FakeAssistant()
    return dashboard.Dashboard(assistant, client_count=lambda: 1)


def test_a_snapshot_has_every_section_and_no_made_up_numbers(board):
    shot = board.snapshot()
    assert set(shot) == {"type", "system", "next", "coding", "brain", "chips", "weather"}
    assert shot["weather"] is None                      # not read yet: a dash, not a guess
    assert shot["next"] == {"kind": None, "due_at": None}
    assert shot["coding"] == {"state": "idle"}
    assert shot["brain"]["cache_hit"] is None and shot["brain"]["latency"] is None
    assert shot["brain"]["sarvam"] is None              # no balance in .env
    assert shot["system"]["net"] is None                # a speed needs two samples
    assert shot["chips"]["jobs"] == {"found": 0, "applied": 0}
    assert not config.JOBS_DB.exists()                  # looking does not create it
    json.dumps(shot)


def test_nothing_private_is_sent(board, monkeypatch):
    everyday_db.add_alert("reminder", "SECRET dentist", "2030-01-01T07:00:00+05:30", "once", "en-IN",
                          "2026-01-01T00:00:00+05:30")
    tracker.save([{"id": "1", "company": "SECRET Co", "title": "SECRET role", "location": "x", "url": "u",
                   "source": "s", "description": "d", "score": 1, "reasons": [], "missing": []}])
    monkeypatch.setattr(coding.manager, "last",
                        {"project": "SECRET project", "outcome": "ok", "seconds": 3, "text": "SECRET answer"})
    shot = board.snapshot()
    assert "SECRET" not in json.dumps(shot)
    assert shot["next"] == {"kind": "reminder", "due_at": "2030-01-01T07:00:00+05:30"}
    assert shot["chips"]["jobs"] == {"found": 1, "applied": 0}
    assert shot["coding"]["state"] == "last" and shot["coding"]["outcome"] == "ok"


def test_a_pc_without_a_battery_or_wifi(board, monkeypatch):
    monkeypatch.setattr(dashboard.psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(dashboard.psutil, "net_if_stats", lambda: {"Ethernet": SimpleNamespace(isup=True)})
    system = board.system()
    assert system["battery"] is None and system["wifi_connected"] is None


def test_cpu_is_measured_between_samples_from_any_thread(board, monkeypatch):
    times = iter([(10, 10, 80), (40, 20, 140)])

    def sample():
        user, system, idle = next(times)
        return SimpleNamespace(user=user, system=system, idle=idle)
    monkeypatch.setattr(dashboard.psutil, "cpu_times", sample)
    board._cpu_times, board._cpu_at = sample(), 100.0
    assert board._cpu(100.1) is None                       # too soon: a dash, not 0%
    assert board._cpu(102.0) == 40                         # 40 busy of 100


def test_one_broken_source_does_not_take_the_others(board, monkeypatch):
    def broken():
        raise OSError("no")
    monkeypatch.setattr(dashboard.reminders, "next_pending_alert", broken)
    shot = board.snapshot()
    assert shot["next"] is None and shot["system"] is not None


def test_only_changed_sections_are_sent(board):
    board.tick(now=100.0)
    first = {name for message in board.assistant.sent for name in message if name != "type"}
    assert first == {"system", "next", "coding", "brain", "chips"}
    board.assistant.sent.clear()
    board.tick(now=101.0)
    assert not any("coding" in m or "next" in m or "chips" in m for m in board.assistant.sent)


def test_system_is_sampled_less_often_while_asleep(board, monkeypatch):
    calls = []
    monkeypatch.setattr(board, "system", lambda: calls.append(1) or {"n": len(calls)})
    for second in range(20):
        board.tick(now=100.0 + second)
    asleep = len(calls)
    calls.clear()
    board.assistant.state = "listening"
    for second in range(20):
        board.tick(now=200.0 + second)
    assert asleep == 4 and len(calls) == 10


def test_latency_is_split_into_listen_think_speak():
    split = dashboard.latency_split({"vad": 1200, "stt": 600, "llm_first_token": 300, "tools": 200,
                                     "tts_first_audio": 400, "total": 2900})
    assert split == {"listen": 1800, "think": 500, "speak": 400, "total": 2900}
    typed = dashboard.latency_split({"llm_first_token": 300})
    assert typed == {"listen": None, "think": 300, "speak": None, "total": None}


def test_the_brain_shows_the_last_turn(board):
    board.assistant.agent.last_turn = {"model": "openai/gpt-oss-120b", "route": "big",
                                       "prompt_tokens": 4000, "cached_tokens": 3000}
    dashboard.groq_usage.add("openai/gpt-oss-120b", 4000, 3000, 100)
    board.turn_done({"stt": 500, "total": 900})
    brain = board.assistant.sent[-1]["brain"]
    assert brain["cache_hit"] == 0.75 and brain["tokens"]["used"] == 1100
    assert brain["tokens"]["limit"] == 200_000 and brain["latency"]["listen"] == 500


def test_weather_keeps_the_last_answer_for_three_hours(board, monkeypatch):
    numbers = {"place": "Ernakulam", "now": 29, "code": 3, "high": 32, "rain": 20}
    monkeypatch.setattr(weather, "today_numbers", lambda place="": numbers)
    assert board.read_weather() and board.weather()["condition"] == "cloudy"

    def down(place=""):
        raise OSError("down")
    monkeypatch.setattr(weather, "today_numbers", down)
    assert not board.read_weather() and board.weather()["temp"] == 29
    board._weather["read_at"] -= 3600
    assert board.weather()["stale"]
    board._weather["read_at"] -= 3 * 3600
    assert board.weather() is None


def test_nothing_is_read_without_a_ui():
    assistant = FakeAssistant()
    board = dashboard.Dashboard(assistant, client_count=lambda: 0)
    board.refresh()
    assert assistant.sent == []

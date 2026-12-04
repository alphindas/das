"""Open-Meteo with a fake network: the cache, other places, and being offline."""

import pytest
import requests

from backend.tools import weather
from backend.tools.base import ToolError

FORECAST = {
    "current": {"temperature_2m": 29.4, "apparent_temperature": 33.6, "weather_code": 3},
    "daily": {"time": ["2026-12-03", "2026-12-04"], "weather_code": [61, 0],
              "temperature_2m_max": [31.2, 32.0], "temperature_2m_min": [24.1, 23.0],
              "precipitation_probability_max": [70, 10]},
}


class Net:
    def __init__(self):
        self.calls, self.down, self.places = [], False, [{"name": "Bengaluru", "latitude": 13, "longitude": 77}]
        self.now = 10_000.0

    def get(self, url, params):
        if self.down:
            raise requests.ConnectionError("offline")
        self.calls.append((url, params))
        return {"results": self.places} if url == weather.PLACE_URL else FORECAST


@pytest.fixture
def net(monkeypatch, clock):
    fake = Net()
    monkeypatch.setattr(weather, "_get", fake.get)
    monkeypatch.setattr(weather, "_cache", {})
    monkeypatch.setattr(weather.time, "time", lambda: fake.now)
    return fake


def test_home_town_today_without_a_place_lookup(net):
    out = weather.weather()
    assert out == ("Ernakulam now: 29 degrees, feels like 34, cloudy. Today: rain, 24 to 31 degrees, "
                   "rain chance 70 percent.")
    assert [url for url, _ in net.calls] == [weather.FORECAST_URL]
    assert net.calls[0][1]["latitude"] == 9.98


def test_tomorrow_in_another_place(net):
    assert weather.weather("Bangalore", "tomorrow") == (
        "Bengaluru tomorrow: clear, 23 to 32 degrees, rain chance 10 percent.")
    assert net.calls[0] == (weather.PLACE_URL, {"name": "Bangalore", "count": 1})


def test_unknown_place(net):
    net.places = []
    with pytest.raises(ToolError, match="don't know"):
        weather.weather("Qwxz")


def test_cached_for_15_minutes(net):
    weather.weather()
    weather.weather(day="tomorrow")
    assert len(net.calls) == 1
    net.now += 16 * 60
    weather.weather()
    assert len(net.calls) == 2


def test_offline_gives_an_old_answer_with_its_time(net):
    weather.weather()
    net.down, net.now = True, net.now + 3600
    out = weather.weather()
    assert out.startswith("I can't reach the weather service. This was read at 2:00 PM: Ernakulam")


def test_offline_with_nothing_recent_says_so(net):
    net.down = True
    with pytest.raises(ToolError, match="can't get the weather"):
        weather.weather()
    net.down = False
    weather.weather()
    net.down, net.now = True, net.now + 4 * 3600
    with pytest.raises(ToolError, match="can't get the weather"):
        weather.weather()

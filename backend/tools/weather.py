"""Weather from Open-Meteo (free, no key). Only a place name or its coordinates are sent.

An answer is cached for 15 minutes. If the service cannot be reached, an answer up to 3 hours
old is given WITH its time; otherwise DAS says it cannot get the weather. Never a guess.
"""

import time
from datetime import timedelta

import requests

from backend import config
from backend.brain.prompts import spoken_time
from backend.tools import when
from backend.tools.base import Tool, ToolError

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
PLACE_URL = "https://geocoding-api.open-meteo.com/v1/search"
TIMEOUT_SECONDS = 5
FRESH_SECONDS = 15 * 60
STALE_SECONDS = 3 * 3600
OFFLINE_TEXT = "I can't get the weather right now; the internet or the weather service seems to be down."

# WMO weather codes, as Open-Meteo uses them: (highest code of the group, words).
_CODES = ((0, "clear"), (2, "partly cloudy"), (3, "cloudy"), (48, "foggy"), (57, "drizzle"),
          (67, "rain"), (77, "snow"), (82, "rain showers"), (86, "snow showers"), (99, "thunderstorms"))

_cache = {}      # place in lower case -> (fetched at, shown name, the service's JSON)


def condition(code):
    return next((words for limit, words in _CODES if code <= limit), "unknown conditions")


def _get(url, params):
    response = requests.get(url, params=params, timeout=TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def _locate(place):
    """(name, latitude, longitude)."""
    if place.casefold() == "ernakulam":
        return ("Ernakulam", *config.ERNAKULAM)
    found = _get(PLACE_URL, {"name": place, "count": 1}).get("results")
    if not found:
        raise ToolError(f"I don't know a place called {place}.")
    return str(found[0]["name"])[:60], found[0]["latitude"], found[0]["longitude"]


def _fetch(place):
    name, latitude, longitude = _locate(place)
    data = _get(FORECAST_URL, {
        "latitude": latitude, "longitude": longitude, "timezone": "auto", "forecast_days": 2,
        "current": "temperature_2m,apparent_temperature,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    })
    return time.time(), name, data


def _tell(name, data, day):
    daily = data["daily"]
    target = when.now().date() + timedelta(days=1 if day == "tomorrow" else 0)
    i = daily["time"].index(target.isoformat())      # ValueError: the saved answer is too old
    forecast = (f"{condition(daily['weather_code'][i])}, {round(daily['temperature_2m_min'][i])} to "
                f"{round(daily['temperature_2m_max'][i])} degrees, rain chance "
                f"{daily['precipitation_probability_max'][i]} percent")
    if day == "tomorrow":
        return f"{name} tomorrow: {forecast}."
    current = data["current"]
    now_part = (f"{round(current['temperature_2m'])} degrees, feels like "
                f"{round(current['apparent_temperature'])}, {condition(current['weather_code'])}. ")
    return f"{name} now: {now_part}Today: {forecast}."


def weather(place="", day="today"):
    place = place.strip() or config.WEATHER_PLACE
    key = place.casefold()
    saved = _cache.get(key)
    try:
        if saved is None or time.time() - saved[0] > FRESH_SECONDS:
            saved = _cache[key] = _fetch(place)
        return _tell(saved[1], saved[2], day)
    except (requests.RequestException, ValueError, KeyError, TypeError, IndexError):
        if saved is None or time.time() - saved[0] > STALE_SECONDS:
            raise ToolError(OFFLINE_TEXT) from None
    # The service could not be reached, but there is an answer from the last 3 hours.
    read_at = when.now() - timedelta(seconds=time.time() - saved[0])
    try:
        old = _tell(saved[1], saved[2], day)
    except (ValueError, KeyError, TypeError, IndexError):
        raise ToolError(OFFLINE_TEXT) from None
    return f"I can't reach the weather service. This was read at {spoken_time(read_at)}: {old}"


def today_numbers(place=""):
    """For the morning briefing, which words it itself (also in Malayalam)."""
    place = place.strip() or config.WEATHER_PLACE
    key = place.casefold()
    saved = _cache.get(key)
    if saved is None or time.time() - saved[0] > FRESH_SECONDS:
        saved = _cache[key] = _fetch(place)
    _, name, data = saved
    daily = data["daily"]
    i = daily["time"].index(when.now().date().isoformat())
    return {"place": name, "now": round(data["current"]["temperature_2m"]),
            "code": daily["weather_code"][i], "high": round(daily["temperature_2m_max"][i]),
            "rain": daily["precipitation_probability_max"][i]}


TOOLS = [
    Tool(
        name="weather", group="weather", risk="read", icon="browser", func=weather, sends_out=True,
        description=("Current weather and the forecast for today or tomorrow. Leave place out for the "
                     "user's home town; otherwise the place name in English."),
        parameters={"type": "object", "properties": {
            "place": {"type": "string", "maxLength": 80},
            "day": {"type": "string", "enum": ["today", "tomorrow"]}}},
        describe=lambda a: f"Get the weather for {a.get('place') or config.WEATHER_PLACE}",
    ),
]

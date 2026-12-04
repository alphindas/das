"""play_youtube and media. YouTube, the browser, Windows' media controls and keys are fakes
(see no_real_media in conftest.py)."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import requests

from backend.audio import other_audio
from backend.brain.agent import QUIET_GROUPS
from backend.brain.prompts import build_system_prompt
from backend.tools import media
from backend.tools.executor import Executor, ToolContext


class FakeResponse:
    def __init__(self, items=None, status=200, reason=None):
        self.status_code = status
        self.body = {"items": items or []}
        if reason:
            self.body = {"error": {"errors": [{"reason": reason}]}}

    def json(self):
        return self.body


def item(video_id="dQw4w9WgXcQ", title="A song", channel="A channel", live="none"):
    return {"id": {"videoId": video_id},
            "snippet": {"title": title, "channelTitle": channel, "liveBroadcastContent": live}}


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "SECRET-KEY")


def play(query="Arijit Singh songs", ctx=None):
    ctx = ctx or ToolContext()
    return Executor().run_call("play_youtube", json.dumps({"query": query}), ctx), ctx


def test_the_first_video_that_is_not_upcoming_is_opened(no_real_media):
    no_real_media.answer = FakeResponse([
        item("UPCOMING111", live="upcoming"), {"id": {"channelId": "x"}, "snippet": {}},
        item("abcDEF12_-9", title="Tum Hi Ho &amp; more", channel="T-Series"), item("ZZZZZZZZZZZ")])
    result, ctx = play()
    assert no_real_media.opened == ["https://www.youtube.com/watch?v=abcDEF12_-9"]
    assert "Opened 'Tum Hi Ho & more' by T-Series on YouTube." in result
    assert ctx.end_conversation and ctx.untrusted and "DATA" in result      # titles are outside text
    assert no_real_media.searches == [("Arijit Singh songs", "SECRET-KEY")]


@pytest.mark.parametrize("bad", ["x" * 12, "short", "abc&list=123", "../../abcde", ""])
def test_a_strange_video_id_is_never_opened(no_real_media, bad):
    no_real_media.answer = FakeResponse([item(bad)])
    result, ctx = play()
    assert result.startswith("Error") and no_real_media.opened == [] and not ctx.end_conversation


def test_nothing_found(no_real_media):
    no_real_media.answer = FakeResponse([])
    result, _ = play()
    assert "found no video" in result and no_real_media.opened == []


def test_without_a_key_the_search_page_is_opened(no_real_media, monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    result, ctx = play("മലയാളം പാട്ട് & more")
    assert no_real_media.searches == []
    assert no_real_media.opened == ["https://www.youtube.com/results?search_query="
                                    "%E0%B4%AE%E0%B4%B2%E0%B4%AF%E0%B4%BE%E0%B4%B3%E0%B4%82+"
                                    "%E0%B4%AA%E0%B4%BE%E0%B4%9F%E0%B5%8D%E0%B4%9F%E0%B5%8D+%26+more"]
    assert "No YouTube key" in result and not ctx.end_conversation


def test_a_used_up_quota_is_remembered_until_midnight_in_california(no_real_media, monkeypatch):
    zone = ZoneInfo("America/Los_Angeles")
    now = [datetime(2026, 12, 4, 15, 0, tzinfo=zone)]
    monkeypatch.setattr(media, "_now", lambda: now[0])
    no_real_media.answer = FakeResponse(status=403, reason="quotaExceeded")
    result, ctx = play("one")
    assert "limit is used up" in result and not ctx.end_conversation
    assert no_real_media.opened == ["https://www.youtube.com/results?search_query=one"]
    play("two")
    assert len(no_real_media.searches) == 1 and len(no_real_media.opened) == 2     # not asked again
    now[0] = datetime(2026, 12, 5, 0, 1, tzinfo=zone)
    no_real_media.answer = FakeResponse([item()])
    play("three")
    assert len(no_real_media.searches) == 2 and "watch?v=" in no_real_media.opened[-1]
    assert media.next_quota_day(now[0]) == datetime(2026, 12, 6, 0, 0, tzinfo=zone)


@pytest.mark.parametrize("answer", [
    requests.ConnectionError("https://www.googleapis.com/...&key=SECRET-KEY"),
    requests.Timeout("key=SECRET-KEY"), FakeResponse(status=403, reason="forbidden"),
    FakeResponse(status=500)])
def test_a_failure_opens_nothing_and_never_shows_the_key(no_real_media, capsys, answer):
    no_real_media.answer = answer
    result, ctx = play()
    assert result.startswith("Error") and "Nothing was opened" in result
    assert no_real_media.opened == [] and not ctx.end_conversation
    assert "SECRET-KEY" not in result + capsys.readouterr().out


def test_after_private_mail_text_a_search_asks_first(no_real_media):
    asked = []
    ctx = ToolContext()
    ctx.private = True
    ctx.ask_approval = lambda question, details=None: asked.append(question) or False
    result, _ = play("secret words", ctx)
    assert asked and "said no" in result and no_real_media.searches == []


# ---------- play, pause, next, previous ----------
def control(action):
    ctx = ToolContext()
    return Executor().run_call("media", json.dumps({"action": action}), ctx), ctx


@pytest.mark.parametrize("action, said", [("play", "Playing."), ("pause", "Paused."),
                                          ("next", "next one"), ("previous", "previous one")])
def test_windows_media_controls_are_used(no_real_media, action, said):
    result, ctx = control(action)
    assert said in result and no_real_media.controls == [action] and no_real_media.keys == []
    assert ctx.end_conversation == (action == "play")


@pytest.mark.parametrize("action, key_code", [("pause", 0xB3), ("play", 0xB3), ("next", 0xB0),
                                              ("previous", 0xB1)])
def test_without_a_media_session_the_key_is_pressed(no_real_media, action, key_code):
    no_real_media.session = None
    result, _ = control(action)
    assert no_real_media.keys == [(key_code, 1)] and "may have done nothing" in result


def test_broken_media_controls_fall_back_to_the_key(no_real_media, monkeypatch):
    def broken(action):
        raise OSError("no winrt")

    monkeypatch.setattr(media, "control_session", broken)
    control("next")
    assert no_real_media.keys == [(0xB0, 1)]


def test_a_refusal_is_said(no_real_media):
    no_real_media.session = False
    result, ctx = control("play")
    assert result.startswith("Error") and not ctx.end_conversation and no_real_media.keys == []


def test_only_the_four_actions_exist(no_real_media):
    assert control("stop")[0].startswith("Error") and no_real_media.controls == []


# ---------- what the model is told ----------
@pytest.mark.parametrize("route", ["small", "big"])
def test_both_bundles_have_the_media_tools(route):
    names = [s["function"]["name"] for s in Executor().schemas(route)]
    assert {"play_youtube", "media", "volume"} <= set(names)
    prompt = build_system_prompt(route)
    assert "call play_youtube" in prompt and "never promise" in prompt


def test_media_says_one_confirmation():
    assert "media" in QUIET_GROUPS


# ---------- other programs' sound ----------
def test_not_being_able_to_tell_means_listen_as_usual(monkeypatch, capsys):
    monkeypatch.undo()                                  # the real function, with a broken meter

    def broken():
        raise OSError("no audio service")

    monkeypatch.setattr(other_audio, "_playing", broken)
    assert other_audio.other_app_playing() is False
    assert "Could not check" in capsys.readouterr().out

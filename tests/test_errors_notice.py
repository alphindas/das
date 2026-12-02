"""Friendly error captions, and the day-6 Google login warning."""

import asyncio
import json
from datetime import date

import httpx
from groq import APIConnectionError, AuthenticationError, RateLimitError

from backend import errors
from backend.tools import google_auth
from backend.ui_server import APP_ORIGIN, UiServer
from websockets.asyncio.client import connect

SECRET = "org_01abcSECRETORGID"


def groq_error(cls, status):
    response = httpx.Response(status, request=httpx.Request("POST", "http://x"))
    return cls(f"Error code: {status} - organization {SECRET} tokens per day (TPD) limit reached",
               response=response, body=None)


# ---------- friendly errors ----------
def test_rate_limit_is_friendly_and_hides_details():
    message = errors.friendly_message(groq_error(RateLimitError, 429))
    assert message == "I've hit today's usage limit, try again later."
    assert SECRET not in message


def test_other_errors_never_show_raw_text():
    for error in (groq_error(AuthenticationError, 401),
                  APIConnectionError(request=httpx.Request("POST", "http://x")),
                  ValueError(f"boom {SECRET}"), RuntimeError("x")):
        assert SECRET not in errors.friendly_message(error) and "boom" not in errors.friendly_message(error)
    assert errors.friendly_message(groq_error(AuthenticationError, 401)) == errors.KEY_TEXT
    assert errors.friendly_message(RuntimeError("x")) == errors.GENERIC_TEXT


def test_a_429_from_requests_style_errors_is_a_rate_limit():
    class HTTPError(Exception):
        response = type("R", (), {"status_code": 429})()
    assert errors.friendly_message(HTTPError()) == errors.RATE_LIMIT_TEXT


def test_console_keeps_the_details_except_for_private_turns():
    error = groq_error(RateLimitError, 429)
    assert SECRET in errors.console_line(error)
    assert SECRET not in errors.console_line(error, private=True)


def test_turn_sends_the_friendly_text_and_prints_the_details(capsys):
    from backend.turn import Turn
    sent = []
    turn = Turn.__new__(Turn)                        # only _report_error is needed
    turn.send = sent.append
    turn.ctx = type("C", (), {"private": False})()
    turn._report_error(groq_error(RateLimitError, 429))
    assert sent[-1] == {"type": "error", "message": "I've hit today's usage limit, try again later."}
    assert SECRET in capsys.readouterr().out
    assert SECRET not in json.dumps(sent)


# ---------- day-6 login warning ----------
def stored(monkeypatch, saved_at):
    value = {"refresh_token": "r", "scopes": []}
    if saved_at:
        value["saved_at"] = saved_at
    monkeypatch.setattr(google_auth, "_read_stored", lambda: value)


def test_no_warning_before_day_6(monkeypatch):
    stored(monkeypatch, "2026-12-01")
    assert google_auth.login_notice(today=date(2026, 12, 6)) is None          # day 5


def test_warning_from_day_6_and_after_expiry(monkeypatch):
    stored(monkeypatch, "2026-12-01")
    day6 = google_auth.login_notice(today=date(2026, 12, 7))
    assert "ends in about 1 day" in day6 and "backend.tools.google_auth" in day6
    day9 = google_auth.login_notice(today=date(2026, 12, 10))
    assert "9 days old" in day9 and "probably ended" in day9


def test_no_login_or_no_date_means_no_warning(monkeypatch):
    monkeypatch.setattr(google_auth, "_read_stored", lambda: None)
    assert google_auth.login_notice() is None
    stored(monkeypatch, None)
    assert google_auth.login_notice() is None


def test_a_keyring_failure_never_stops_startup(monkeypatch):
    def broken():
        raise OSError("credential manager is locked")
    monkeypatch.setattr(google_auth, "_read_stored", broken)
    assert google_auth.login_notice() is None


def test_login_stores_the_date(monkeypatch):
    saved = {}
    monkeypatch.setattr(google_auth.keyring, "set_password", lambda s, n, v: saved.update(json.loads(v)))
    google_auth._save_stored("r", ["a"])
    assert saved["saved_at"] == date.today().isoformat() and saved["refresh_token"] == "r"


def test_a_connecting_ui_gets_the_notice(tmp_path):
    srv = UiServer(on_approve=lambda i, ok: None, waiting_approvals=lambda: [], get_levels=lambda: (0, 0),
                   dev=False, token_path=tmp_path / "t", port=0, get_notice=lambda: "Login ends soon")
    srv.start()
    try:
        async def go():
            ws = await connect(f"ws://127.0.0.1:{srv.port}/ws", origin=APP_ORIGIN)
            await ws.send(json.dumps({"type": "auth", "token": srv.token}))
            got = [json.loads(await ws.recv()) for _ in range(3)]
            await ws.close()
            return got
        got = asyncio.run(go())
    finally:
        srv.stop()
    assert got[0] == {"type": "auth_ok"} and got[1]["type"] == "state"
    assert got[2] == {"type": "notice", "text": "Login ends soon"}

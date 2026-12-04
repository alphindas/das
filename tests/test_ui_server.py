"""Tests for the WebSocket server and the approval gate. Real sockets on 127.0.0.1."""

import asyncio
import json
import threading
import time

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from backend import config
from backend.safety.approve import ApprovalGate
from backend.ui_server import APP_ORIGIN, DEV_ORIGIN, UiServer


@pytest.fixture
def server(tmp_path):
    answers = []
    waiting = [{"id": "w1", "text": "Waiting question?"}]
    srv = UiServer(
        on_approve=lambda i, ok: answers.append((i, ok)),
        waiting_approvals=lambda: waiting,
        get_levels=lambda: (0.5, 0.0),
        dev=False, token_path=tmp_path / "ws_token", port=0,
    )
    srv.answers = answers
    srv.start()
    yield srv
    srv.stop()


def url(srv):
    return f"ws://127.0.0.1:{srv.port}/ws"


def run(coro):
    return asyncio.run(coro)


async def login(srv, origin=APP_ORIGIN, token=None):
    ws = await connect(url(srv), origin=origin)
    await ws.send(json.dumps({"type": "auth", "token": token or srv.token}))
    return ws


def test_token_file_written_and_removed(server, tmp_path):
    path = tmp_path / "ws_token"
    assert path.read_text() == server.token and len(server.token) >= 40
    server.stop()
    assert not path.exists()


def test_good_login_gets_auth_ok_then_state_and_waiting_approvals(server):
    async def go():
        ws = await login(server)
        got = [json.loads(await ws.recv()) for _ in range(3)]
        await ws.close()
        return got
    assert run(go()) == [
        {"type": "auth_ok"},
        {"type": "state", "state": "sleeping", "tool": None},
        {"type": "approval", "id": "w1", "text": "Waiting question?"},
    ]


@pytest.mark.parametrize("origin", [None, "null", "file://", "http://evil.example",
                                    "http://localhost:5173"])
def test_bad_origins_are_refused_with_403(server, origin):
    async def go():
        with pytest.raises(InvalidStatus) as info:
            await connect(url(server), origin=origin)
        return info.value.response.status_code
    assert run(go()) == 403


def test_dev_origin_only_allowed_in_dev_mode(tmp_path):
    srv = UiServer(lambda i, ok: None, lambda: [], lambda: (0, 0),
                   dev=True, token_path=tmp_path / "t", port=0)
    srv.start()
    try:
        async def go():
            ws = await login(srv, origin=DEV_ORIGIN)
            first = json.loads(await ws.recv())
            await ws.close()
            return first
        assert run(go()) == {"type": "auth_ok"}
    finally:
        srv.stop()


def test_wrong_token_closes_with_4401(server):
    async def go():
        ws = await login(server, token="wrong")
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
        return info.value.rcvd.code
    assert run(go()) == 4401


def test_first_message_not_auth_closes_with_4401(server):
    async def go():
        ws = await connect(url(server), origin=APP_ORIGIN)
        await ws.send(json.dumps({"type": "approve", "id": "w1", "ok": True}))
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
        return info.value.rcvd.code
    assert run(go()) == 4401
    assert server.answers == []          # nothing was acted on before auth


def test_no_auth_within_3_seconds_closes_with_4401(server):
    async def go():
        ws = await connect(url(server), origin=APP_ORIGIN)
        start = time.time()
        with pytest.raises(ConnectionClosed) as info:
            await ws.recv()
        return info.value.rcvd.code, time.time() - start
    code, waited = run(go())
    assert code == 4401 and config.WS_AUTH_SECONDS - 0.5 < waited < config.WS_AUTH_SECONDS + 1.5


def test_wrong_path_is_404(server):
    async def go():
        with pytest.raises(InvalidStatus) as info:
            await connect(f"ws://127.0.0.1:{server.port}/other", origin=APP_ORIGIN)
        return info.value.response.status_code
    assert run(go()) == 404


def test_send_reaches_authenticated_clients_and_levels_flow(server):
    async def go():
        ws = await login(server)
        for _ in range(3):
            await ws.recv()
        server.send({"type": "caption", "who": "das", "text": "Hi", "lang": "en-IN", "final": True})
        seen = []
        while len(seen) < 4:
            seen.append(json.loads(await asyncio.wait_for(ws.recv(), 2)))
        await ws.close()
        return seen
    seen = run(go())
    assert any(m["type"] == "caption" and m["text"] == "Hi" for m in seen)
    assert any(m["type"] == "levels" and m["mic"] == 0.5 for m in seen)


def test_new_client_gets_the_latest_state(server):
    server.send({"type": "state", "state": "thinking", "tool": None})

    async def go():
        ws = await login(server)
        await ws.recv()
        state = json.loads(await ws.recv())
        await ws.close()
        return state
    assert run(go())["state"] == "thinking"


def test_approve_is_passed_on_only_after_login(server):
    async def go():
        ws = await login(server)
        for _ in range(3):
            await ws.recv()
        await ws.send(json.dumps({"type": "approve", "id": "w1", "ok": True}))
        await ws.send("not json")
        await ws.send(json.dumps([1, 2]))
        await ws.send(json.dumps({"type": "approve", "id": 5, "ok": True}))
        await asyncio.sleep(0.3)
        await ws.close()
    run(go())
    assert server.answers == [("w1", True)]


def test_port_in_use_fails_with_a_clear_message(server, tmp_path):
    other = UiServer(lambda i, ok: None, lambda: [], lambda: (0, 0),
                     token_path=tmp_path / "other_token", port=server.port)
    with pytest.raises(RuntimeError, match="already in use"):
        other.start()
    assert not (tmp_path / "other_token").exists()     # did not touch the token


# ---------- the approval gate ----------
def make_gate():
    sent = []
    return ApprovalGate(sent.append), sent


def ask_in_thread(gate, timeout=5):
    result = {}
    t = threading.Thread(target=lambda: result.update(ok=gate.request("Send it?", timeout)))
    t.start()
    while not gate.waiting():
        time.sleep(0.01)
    return t, result, gate.waiting()[0]["id"]


def test_gate_yes_only_for_json_true_and_only_once():
    gate, sent = make_gate()
    t, result, approval_id = ask_in_thread(gate)
    assert [m["type"] for m in sent] == ["state", "approval"]
    assert gate.resolve("some-other-id", True) is False
    assert gate.resolve(approval_id, True) is True
    t.join()
    assert result["ok"] is True
    assert gate.resolve(approval_id, False) is False        # second answer ignored
    assert sent[-1] == {"type": "approval_resolved", "id": approval_id, "ok": True}


@pytest.mark.parametrize("not_yes", ["true", 1, "yes", None, [True]])
def test_gate_anything_but_true_is_no(not_yes):
    gate, sent = make_gate()
    t, result, approval_id = ask_in_thread(gate)
    gate.resolve(approval_id, not_yes)
    t.join()
    assert result["ok"] is False
    assert sent[-1]["ok"] is False


def test_gate_timeout_means_no_and_still_sends_resolved():
    gate, sent = make_gate()
    assert gate.request("Delete it?", timeout=0.1) is False
    assert sent[-1]["type"] == "approval_resolved" and sent[-1]["ok"] is False
    assert gate.waiting() == []


def test_gate_ids_are_unique():
    gate, sent = make_gate()
    for _ in range(3):
        gate.request("x", timeout=0.01)
    ids = [m["id"] for m in sent if m["type"] == "approval"]
    assert len(set(ids)) == 3


def test_alert_buttons_and_what_a_new_window_is_told(tmp_path):
    pressed = []
    srv = UiServer(on_approve=lambda i, ok: None, waiting_approvals=lambda: [],
                   get_levels=lambda: (0.0, 0.0), dev=False, token_path=tmp_path / "ws_token", port=0,
                   on_alert_action=lambda i, action: pressed.append((i, action)),
                   get_alerts=lambda: [{"type": "missed", "items": []}])
    srv.start()

    async def go():
        ws = await login(srv)
        got = [json.loads(await ws.recv()) for _ in range(3)]
        for message in ({"id": "a1", "action": "stop"}, {"id": "a1", "action": "delete"},
                        {"id": 5, "action": "stop"}, {"id": "a1", "action": "snooze"}):
            await ws.send(json.dumps({"type": "alert_action", **message}))
        await asyncio.sleep(0.3)
        await ws.close()
        return got
    try:
        assert run(go())[2] == {"type": "missed", "items": []}
        assert pressed == [("a1", "stop"), ("a1", "snooze")]
    finally:
        srv.stop()

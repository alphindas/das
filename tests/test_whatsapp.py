"""WhatsApp draft tool and the contacts file. No network, no real browser."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from backend import config
from backend.observability.latency import TurnTimer
from backend.tools import contacts, mail_calendar, pc, whatsapp
from backend.tools.base import ToolError, validate_args
from backend.tools.executor import Executor, ToolContext


@pytest.fixture(autouse=True)
def contacts_file(tmp_path, monkeypatch):
    path = tmp_path / "contacts.json"
    monkeypatch.setattr(config, "CONTACTS_FILE", path)
    path.write_text(json.dumps({
        "Rahul": {"email": "rahul@example.com", "phone": "+91 98765-43210"},
        "priya": "priya@example.com",                      # the old form: an email only
        "nophone": {"email": "n@example.com"},
        "bad": {"phone": "9876543210"},                    # not international format: ignored
    }), encoding="utf-8")
    return path


@pytest.fixture
def opened(monkeypatch):
    """The addresses sent to the browser. The fake browser reports that the launch worked."""
    urls = []
    monkeypatch.setattr(pc.webbrowser, "open", lambda url: urls.append(url) or True)
    return urls


def run(name, args, tmp_path, answer=True, untrusted=False):
    asked = []

    def ask(question, details=None):
        asked.append((question, details))
        return answer

    ctx = ToolContext(TurnTimer(tmp_path / "l.jsonl"), ask_approval=ask)
    ctx.untrusted = untrusted
    return Executor().run_call(name, json.dumps(args), ctx), asked, ctx


# ---------- contacts ----------
def test_contacts_accept_old_and_new_forms_and_clean_phones():
    found = contacts.load_contacts()
    assert found["rahul"] == {"email": "rahul@example.com", "phone": "+919876543210"}
    assert found["priya"] == {"email": "priya@example.com", "phone": None}
    assert "bad" not in found


def test_email_still_resolves_from_the_new_contacts_format():
    assert mail_calendar.resolve_recipient("Rahul") == "rahul@example.com"
    assert mail_calendar.resolve_recipient("priya") == "priya@example.com"
    with pytest.raises(ToolError):
        mail_calendar.resolve_recipient("bad")           # no email on this contact


def test_missing_or_broken_contacts_file_means_no_contacts(contacts_file):
    contacts_file.write_text("{not json", encoding="utf-8")
    assert contacts.load_contacts() == {}
    contacts_file.unlink()
    assert contacts.load_contacts() == {}


# ---------- the draft ----------
def test_draft_opens_whatsapp_web_with_the_text_and_never_sends(opened, tmp_path):
    out, asked, _ = run("whatsapp_draft", {"contact": "rahul", "text": "I'm coming & late? ഉടനെ"}, tmp_path)
    assert not asked                                       # nothing untrusted: no question
    assert "NOTHING was sent" in out and "WhatsApp Web was opened" in out
    assert len(opened) == 1
    url = urlsplit(opened[0])
    assert (url.scheme, url.netloc, url.path) == ("https", "web.whatsapp.com", "/send")
    assert parse_qs(url.query) == {"phone": ["919876543210"], "text": ["I'm coming & late? ഉടനെ"]}
    assert not url.fragment


def test_never_the_desktop_app_or_wa_me(opened, tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(pc.os, "startfile", started.append)
    run("whatsapp_draft", {"contact": "rahul", "text": "hi"}, tmp_path)
    assert started == [] and "wa.me" not in opened[0] and not opened[0].startswith("whatsapp:")


def test_the_text_cannot_change_the_address(opened, tmp_path):
    hostile = "x&phone=1234567890#/evil.com?a=b"
    run("whatsapp_draft", {"contact": "rahul", "text": hostile}, tmp_path)
    url = urlsplit(opened[0])
    assert url.netloc == "web.whatsapp.com" and url.path == "/send" and not url.fragment
    # exactly one phone (the contact's) and the whole hostile text inside the text value:
    assert parse_qs(url.query) == {"phone": ["919876543210"], "text": [hostile]}


def test_a_browser_that_did_not_start_means_an_error_not_a_claim(tmp_path, monkeypatch):
    monkeypatch.setattr(pc.webbrowser, "open", lambda url: False)
    out, _, _ = run("whatsapp_draft", {"contact": "rahul", "text": "hi"}, tmp_path)
    assert out.startswith("Error") and "Nothing was opened" in out and "was opened in the browser" not in out


def test_a_number_from_the_model_is_never_used(opened, tmp_path):
    for contact in ("+919999999999", "9999999999", "call 99999 99999"):
        out, _, _ = run("whatsapp_draft", {"contact": contact, "text": "hi"}, tmp_path)
        assert out.startswith("Error") and not opened
    out, _, _ = run("whatsapp_draft", {"contact": "rahul", "text": "hi", "phone": "+911111111111"}, tmp_path)
    assert out.startswith("Error") and not opened         # an extra "phone" argument is refused


def test_unknown_contact_or_no_phone_is_an_error(opened, tmp_path):
    for name in ("nobody", "nophone", "priya", "bad"):
        out, _, _ = run("whatsapp_draft", {"contact": name, "text": "hi"}, tmp_path)
        assert out.startswith("Error") and not opened


def test_empty_text_is_refused(opened, tmp_path):
    out, _, _ = run("whatsapp_draft", {"contact": "rahul", "text": "   "}, tmp_path)
    assert out.startswith("Error") and not opened


def test_asks_first_when_untrusted_text_was_read_and_no_means_nothing_opens(opened, tmp_path):
    out, asked, _ = run("whatsapp_draft", {"contact": "rahul", "text": "hello there"}, tmp_path,
                        answer=False, untrusted=True)
    assert out.startswith("The user said no") and not opened
    question, details = asked[0]
    assert "+919876543210" in question and "rahul" in question
    assert "hello there" in details                        # the whole text is on the approval card


def test_yes_after_untrusted_opens_the_draft(opened, tmp_path):
    out, asked, _ = run("whatsapp_draft", {"contact": "rahul", "text": "hello"}, tmp_path,
                        answer=True, untrusted=True)
    assert asked and opened and "NOTHING was sent" in out


def test_it_is_a_local_private_tool_that_cannot_send():
    tool = next(t for t in whatsapp.TOOLS if t.name == "whatsapp_draft")
    assert tool.risk == "local" and tool.private
    assert set(tool.parameters["properties"]) == {"contact", "text"}
    with pytest.raises(ToolError):
        validate_args(tool.parameters, {"contact": "rahul", "text": "x", "phone": "+91"})


def test_private_turns_stay_off_the_console(opened, tmp_path):
    _, _, ctx = run("whatsapp_draft", {"contact": "rahul", "text": "secret words"}, tmp_path)
    assert ctx.private


# ---------- open_app / open_site ----------
def test_whatsapp_is_not_an_app_any_more():
    assert "whatsapp" not in pc.APPS
    with pytest.raises(ToolError):
        validate_args(next(t for t in pc.TOOLS if t.name == "open_app").parameters, {"app": "whatsapp"})


def test_open_whatsapp_goes_through_open_site(opened, tmp_path):
    out, asked, _ = run("open_site", {"site": "whatsapp"}, tmp_path)
    assert out == "Opened whatsapp in the browser." and opened == ["https://web.whatsapp.com"] and not asked

"""find_file: names only, with limits. Searches a folder made for the test."""

import ctypes
import json
import os

import pytest

from backend.tools import find_file as ff
from backend.tools import pc
from backend.tools.executor import Executor, ToolContext


def make(root, name, age_days=0, content="x"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    moment = 1_760_000_000 - age_days * 86400
    os.utime(path, (moment, moment))
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "user"
    root.mkdir()
    monkeypatch.setattr(ff, "search_folders", lambda: [root])
    monkeypatch.setattr(pc, "allowed_roots", lambda: [root.resolve()])
    ff._last.clear()
    return root


def find(**args):
    ctx = ToolContext()
    sent = []
    ctx.send = sent.append
    return Executor().run_call("find_file", json.dumps(args), ctx), ctx, sent


def names(root, words=(), kind="any", **limits):
    found, ran_out = ff.walk([root], list(words), ff.KINDS.get(kind), **limits)
    return sorted(os.path.basename(p) for _, p in found), ran_out


def test_every_word_must_be_in_the_name(home):
    make(home, "Resume Alphin 2026.pdf")
    make(home, "old/resume-draft.docx")
    make(home, "alphin photo.jpg", content="resume")           # contents are never read
    assert names(home, ["resume"])[0] == ["Resume Alphin 2026.pdf", "resume-draft.docx"]
    assert names(home, ["resume", "alphin"])[0] == ["Resume Alphin 2026.pdf"]
    assert names(home, ["resume"], "pdf")[0] == ["Resume Alphin 2026.pdf"]


def test_skipped_folders_and_hidden_files(home):
    for name in (".git/a.txt", "node_modules/a.txt", ".venv/a.txt", "__pycache__/a.txt", "AppData/a.txt",
                 ".env.txt", "ok/a.txt"):
        make(home, name)
    hidden = make(home, "secret.txt")
    ctypes.windll.kernel32.SetFileAttributesW(str(hidden), 2)        # FILE_ATTRIBUTE_HIDDEN
    assert names(home)[0] == ["a.txt"]


def test_limits(home):
    for i in range(30):
        make(home, f"file{i}.txt")
    found, ran_out = names(home, max_entries=10)
    assert len(found) == 10 and ran_out
    assert names(home, seconds=-1) == ([], True)


def test_newest_first_five_at_most_and_the_say_three_note(home):
    for i in range(8):
        make(home, f"bill {i}.pdf", age_days=i)
    out, ctx, sent = find(query="bill")
    assert "8 found, newest first. Say only the first three." in out
    assert [line for line in out.splitlines() if line[:2] in ("1.", "2.", "5.", "6.")][0].startswith("1. bill 0.pdf")
    assert "5. bill 4.pdf" in out and "bill 5.pdf" not in out
    assert [m["name"] for m in sent if m["name"].startswith("found")][:2] == ["found 1: bill 0.pdf", "found 2: bill 1.pdf"]
    # names are outside text, and personal
    assert out.count("<<<DATA") >= 1 and ctx.untrusted and ctx.private


def test_nothing_found_and_nothing_asked_for(home):
    assert "No file with that name" in find(query="zzz")[0]
    assert find()[0].startswith("Error")
    make(home, "a.pdf")
    assert "a.pdf" in find(kind="pdf")[0]                             # "my latest PDF"


def test_open_the_second_one(home, windows):
    make(home, "sub/report may.pdf", age_days=2)
    make(home, "report june.pdf", age_days=1)
    find(query="report")
    asked = []
    ctx = ToolContext()
    ctx.ask_approval = lambda q, d=None: asked.append(q) or True
    out = Executor().run_call("open_path", json.dumps({"path": "report may.pdf"}), ctx)
    assert out.startswith("Opened") and asked == []                   # a later request: no question
    assert windows.done == [("open", str((home / "sub" / "report may.pdf").resolve()))]


def test_find_and_open_in_one_request_asks_with_the_full_path(home, windows):
    make(home, "tax.pdf")
    _, ctx, _ = find(query="tax")
    asked = []
    ctx.ask_approval = lambda q, d=None: asked.append(q) or False
    Executor().run_call("open_path", json.dumps({"path": "tax.pdf"}), ctx)
    assert len(asked) == 1 and str(home / "tax.pdf") in asked[0] and windows.done == []


def test_opening_still_checks_the_file(home, windows):
    make(home, "setup.exe")
    find(query="setup")
    ctx = ToolContext()
    out = Executor().run_call("open_path", json.dumps({"path": "setup.exe"}), ctx)
    assert out.startswith("Error") and windows.done == []


def test_the_extra_allowed_folders_are_searched(tmp_path, monkeypatch):
    from pathlib import Path

    from backend import config
    monkeypatch.setattr(ff, "_known_folder", lambda i: None)
    extra = tmp_path / "projects"
    extra.mkdir()
    monkeypatch.setattr(config, "ALLOWED_FOLDERS", [Path.home(), config.PROJECT_DIR, extra])
    assert ff.search_folders() == [extra]           # not the whole user folder, not DAS's own

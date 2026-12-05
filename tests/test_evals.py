"""The eval data and report maths. (The real model is not called here.)"""

from collections import Counter

from backend.tools.registry import all_tools
from evals import run_evals


def test_commands_are_valid():
    commands = run_evals.load_commands()
    names = {t.name for t in all_tools() if not t.hidden} | {"none"}
    assert len(commands) >= 23
    assert [c["id"] for c in commands] == list(range(1, len(commands) + 1))
    for c in commands:
        assert c["expected"] in names and c["text"].strip() and c["lang"] in ("en", "ml")
    languages = Counter(c["lang"] for c in commands)
    assert languages["ml"] >= 8 and languages["en"] >= 8
    assert Counter(c["expected"] for c in commands)["none"] >= 4              # catches tool overuse
    assert Counter(c["expected"] for c in commands)["open_site"] >= 3


def test_summary_mean_min_max_and_misses():
    commands = [{"id": 1, "text": "a", "expected": "x"}, {"id": 2, "text": "b", "expected": "none"}]
    results = [["x", "none"], ["x", "y"], ["z", "y"]]
    report = run_evals.summarize(commands, results)
    assert report["per_run"] == [1.0, 0.5, 0.0]
    assert (report["accuracy_mean"], report["accuracy_min"], report["accuracy_max"]) == (0.5, 0.0, 1.0)
    assert [m["id"] for m in report["misses"]] == [1, 2]


def test_old_and_new_commands_are_scored_apart():
    commands = [{"id": 1, "text": "a", "expected": "x"}, {"id": 2, "text": "b", "expected": "y", "set": "block2"}]
    groups = run_evals.by_set(commands, [["x", "z"]])
    assert (groups["old"]["accuracy_mean"], groups["block2"]["accuracy_mean"]) == (1.0, 0.0)
    old = [c for c in run_evals.load_commands() if "set" not in c]
    assert [c["id"] for c in old] == list(range(1, 39))          # the earlier 38 are unchanged


# ---------- rate limits ----------
import httpx
import pytest
from groq import RateLimitError


def rate_limit_error(retry_after=None):
    headers = {"retry-after": str(retry_after)} if retry_after is not None else {}
    response = httpx.Response(429, headers=headers, request=httpx.Request("POST", "http://x"))
    return RateLimitError("rate limited", response=response, body=None)


class FakeClient:
    """chat.completions.create() plays back a list: an Exception is raised, anything else
    is the name of the tool the model "called" ("none" = no tool)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = 0
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        message = type("M", (), {"content": "Sure.", "tool_calls": None if item == "none" else [
            type("C", (), {"function": type("F", (), {"name": item, "arguments": "{}"})()})()]})()
        return type("R", (), {"choices": [type("Ch", (), {"message": message})()]})()


def test_waits_for_retry_after_then_succeeds():
    client, waits = FakeClient([rate_limit_error(7), "open_app"]), []
    assert run_evals.first_tool_choice(client, "check my mail", sleep=waits.append) == "open_app"
    assert waits == [7.5]                                   # the header, plus half a second


def test_without_header_waits_grow():
    client, waits = FakeClient([rate_limit_error(), rate_limit_error(), "none"]), []
    assert run_evals.first_tool_choice(client, "check my mail", sleep=waits.append) == "none"
    assert waits == [5.5, 10.5]


def test_still_rate_limited_is_not_measured_not_a_miss():
    client = FakeClient([rate_limit_error()] * 10)
    waits = []
    assert run_evals.first_tool_choice(client, "check my mail", sleep=waits.append) == run_evals.NOT_MEASURED
    assert client.calls == run_evals.MAX_RATE_RETRIES + 1


def test_a_long_retry_after_is_not_waited_for():
    client, waits = FakeClient([rate_limit_error(200)]), []
    assert run_evals.first_tool_choice(client, "check my mail", sleep=waits.append) == run_evals.NOT_MEASURED
    assert waits == []


def test_a_daily_limit_stops_at_once_without_trying_another_model(capsys):
    commands = [{"id": i, "text": "check my mail", "expected": "x"} for i in range(1, 11)]
    client = FakeClient(["x", "x", rate_limit_error(3 * 3600)])
    results, stopped = run_evals.collect(client, commands, 1, pause=0, sleep=lambda s: None)
    assert stopped and client.calls == 3 and results[0][:3] == ["x", "x", run_evals.NOT_MEASURED]
    out = capsys.readouterr().out
    assert "DAILY LIMIT" in out and "command #3" in out and "after 2 of 10" in out


def test_not_measured_is_never_a_miss_and_does_not_lower_accuracy():
    nm = run_evals.NOT_MEASURED
    commands = [{"id": 1, "text": "a", "expected": "x"}, {"id": 2, "text": "b", "expected": "none"}]
    report = run_evals.summarize(commands, [["x", nm], [nm, nm], ["x", "none"]])
    assert report["per_run"] == [1.0, None, 1.0]
    assert report["accuracy_mean"] == 1.0 and report["misses"] == []
    assert report["not_measured"] == 3 and report["calls"] == 6
    assert run_evals.is_invalid(report)                      # 50% not measured


def test_invalid_only_above_twenty_percent():
    nm = run_evals.NOT_MEASURED
    commands = [{"id": i, "text": "t", "expected": "x"} for i in range(1, 11)]
    one_in_ten = [["x"] * 9 + [nm]]
    three_in_ten = [["x"] * 7 + [nm] * 3]
    assert not run_evals.is_invalid(run_evals.summarize(commands, one_in_ten))
    assert run_evals.is_invalid(run_evals.summarize(commands, three_in_ten))


def test_collect_stops_when_the_quota_is_gone():
    commands = [{"id": i, "text": "check my mail", "expected": "x"} for i in range(1, 11)]
    client = FakeClient([rate_limit_error(200)] * 50)
    results, stopped = run_evals.collect(client, commands, 2, pause=0, sleep=lambda s: None)
    assert stopped and client.calls == run_evals.GIVE_UP_AFTER_IN_A_ROW
    assert all(g == run_evals.NOT_MEASURED for run in results for g in run)


def test_results_file_name_has_a_time_and_is_never_overwritten(tmp_path, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(run_evals, "EVALS_DIR", tmp_path)
    report = {"commands": 1}
    moment = datetime(2026, 12, 2, 14, 5, 9)
    first = run_evals.save_results(report, moment)
    second = run_evals.save_results(report, moment)
    assert first.name == "results-2026-12-02-140509.json"
    assert second.name == "results-2026-12-02-140509-2.json" and first != second
    assert first.exists() and second.exists()


# ---------- the router inside the evals ----------
def test_a_bad_first_reply_is_escalated_and_counted():
    client = FakeClient(["send_email", "send_email"])     # the small model has no mail tools
    info = {}
    assert run_evals.first_tool_choice(client, "tell Priya hi", sleep=lambda s: None, info=info) == "send_email"
    assert info["route"] == "small" and info["escalated"] == "needs the tool send_email"
    assert client.calls == 2
    report = run_evals.summarize([{"id": 1, "text": "a", "expected": "send_email"}], [["send_email"]], [[info]])
    assert report["escalations"] == 1 and report["routing"][0]["id"] == 1


def test_a_few_commands_can_be_run_again():
    commands = [{"id": i} for i in range(1, 6)]
    assert [c["id"] for c in run_evals.only(commands, "4,2")] == [2, 4]
    with pytest.raises(SystemExit):
        run_evals.only(commands, "9")


def test_the_prompt_size_of_the_first_call_is_noted(monkeypatch):
    monkeypatch.setattr(run_evals, "TOKENS", {})
    client = FakeClient(["none", "none"])
    reply = client.create

    def with_usage(**kwargs):
        response = reply(**kwargs)
        response.usage = type("U", (), {"prompt_tokens": 3500 + client.calls})()
        return response

    client.create = with_usage
    run_evals.first_tool_choice(client, "hello", sleep=lambda s: None)
    run_evals.first_tool_choice(client, "hi again", sleep=lambda s: None)
    assert run_evals.TOKENS == {"small": 3501}


def test_history_goes_before_the_time_note_and_a_miss_keeps_what_was_said():
    client, sent = FakeClient(["none"]), []
    reply = client.create

    def keep(**kwargs):
        sent.extend(kwargs["messages"])
        return reply(**kwargs)

    client.create = keep
    command = next(c for c in run_evals.load_commands() if c["id"] == 81)
    details = []
    results, _ = run_evals.collect(client, [command], 1, pause=0, sleep=lambda s: None, details=details)
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "system", "user"]
    assert sent[1] == command["history"][0] and sent[-1]["content"] == "Forget that"
    report = run_evals.summarize([command], results, details)
    assert report["misses"][0]["said"] == ["Sure."] and "said" not in report["routing"][0]

"""The 24-hour token count for the dashboard. Nothing is sent to Groq."""

import multiprocessing
from types import SimpleNamespace

from backend.brain import groq_usage, router

MODEL = "openai/gpt-oss-20b"


def usage(prompt, cached, completion):
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion,
                           prompt_tokens_details=SimpleNamespace(cached_tokens=cached))


def test_cached_tokens_are_not_counted(tmp_path):
    path = tmp_path / "usage.json"
    groq_usage.record(MODEL, usage(3500, 3328, 100), path=path)
    groq_usage.record(MODEL, SimpleNamespace(prompt_tokens=50, completion_tokens=5), path=path)  # no details
    groq_usage.record(MODEL, None, path=path)
    assert groq_usage.totals(path)[MODEL] == {"used": (3500 - 3328 + 100) + (50 + 5),
                                              "prompt": 3550, "cached": 3328}


def test_only_the_last_24_hours_count(tmp_path):
    path = tmp_path / "usage.json"
    start = 1_000 * 3600.0
    groq_usage.add(MODEL, 100, 0, 0, path=path, clock=lambda: start)
    groq_usage.add(MODEL, 10, 0, 0, path=path, clock=lambda: start + 20 * 3600)
    assert groq_usage.totals(path, clock=lambda: start + 24 * 3600)[MODEL]["used"] == 110
    assert groq_usage.totals(path, clock=lambda: start + 26 * 3600)[MODEL]["used"] == 10
    assert groq_usage.totals(path, clock=lambda: start + 60 * 3600) == {}


def test_a_broken_file_counts_as_empty(tmp_path):
    path = tmp_path / "usage.json"
    path.write_text("not json", encoding="utf-8")
    groq_usage.add(MODEL, 10, 0, 1, path=path)
    assert groq_usage.totals(path)[MODEL]["used"] == 11


def add_many(path):
    for _ in range(50):
        groq_usage.add(MODEL, 1, 0, 0, path=path)


def test_two_programs_adding_at_once_lose_nothing(tmp_path):
    path = tmp_path / "usage.json"
    workers = [multiprocessing.Process(target=add_many, args=(str(path),)) for _ in range(3)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
    assert all(worker.exitcode == 0 for worker in workers)
    assert groq_usage.totals(path)[MODEL]["used"] == 150


def test_limits_come_from_env_or_the_table(monkeypatch):
    monkeypatch.delenv("GROQ_TPD_gpt-oss-20b", raising=False)
    assert groq_usage.daily_limit(MODEL) == 200_000
    monkeypatch.setenv("GROQ_TPD_gpt-oss-20b", "8000")
    assert groq_usage.daily_limit(MODEL) == 8000
    monkeypatch.setenv("GROQ_TPD_gpt-oss-20b", "lots")
    assert groq_usage.daily_limit(MODEL) == 200_000
    assert groq_usage.daily_limit("qwen/qwen3.8-27b") is None


def test_a_daily_limit_is_used_up_whatever_the_counter_says(tmp_path):
    from backend import dashboard

    groq_usage.add(MODEL, 100, 0, 0)
    limits = router.Limits(clock=lambda: 1000.0)
    limits.mark_used_up(MODEL, 3 * 3600)
    row = dashboard.groq_row(MODEL, limits)
    assert row["used"] == 100 and row["used_up_until"] == 1000.0 + 3 * 3600

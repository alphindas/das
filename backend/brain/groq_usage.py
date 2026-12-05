"""How many tokens DAS has used on each Groq model in the last 24 hours (for the dashboard).

WHAT COUNTS
(prompt tokens - cached tokens) + completion tokens. Groq does not count cached tokens
towards its limits.

WHICH 24 HOURS
Groq's docs give a "tokens per day" limit but not whether the day rolls or resets at a fixed
time. We use a rolling 24 hours, kept as one bucket per hour. The oldest bucket is counted as
long as any part of it is inside the 24 hours, so the number can be a little high, never low.
It is shown with "~". Groq's own "daily limit reached" answer always wins over this count.

THE FILE
DAS and `python -m evals.run_evals` share one quota and may run at the same time, so every
change is: take a lock, read, change, write a new file, swap it in.
"""

import json
import msvcrt
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from backend import config

HOUR = 3600
WINDOW = 24 * HOUR
LOCK_TRIES_SECONDS = 5       # then give up: a count is not worth a stuck request

_thread_lock = threading.Lock()


@contextmanager
def _locked(path):
    """One writer at a time, across threads and across programs."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_lock, open(path.with_suffix(".lock"), "a+b") as handle:
        give_up = time.monotonic() + LOCK_TRIES_SECONDS
        while True:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > give_up:
                    raise
                time.sleep(0.02)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def _read(path):
    """{model: {hour: {"used", "prompt", "cached"}}}. A missing or broken file counts as empty."""
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        return {str(model): {int(hour): dict(row) for hour, row in hours.items()}
                for model, hours in saved.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def _recent(hours, now):
    """Only the buckets with some part inside the last 24 hours."""
    return {hour: row for hour, row in hours.items() if (hour + 1) * HOUR > now - WINDOW}


def add(model, prompt, cached, completion, path=None, clock=time.time):
    """Add one request's tokens. Never raises: counting must not break an answer."""
    path = Path(path or config.GROQ_USAGE_FILE)
    prompt, cached, completion = int(prompt or 0), int(cached or 0), int(completion or 0)
    if not model or prompt + completion <= 0:
        return
    now = clock()
    try:
        with _locked(path):
            data = _read(path)
            hours = data.setdefault(model, {})
            row = hours.setdefault(int(now // HOUR), {"used": 0, "prompt": 0, "cached": 0})
            row["used"] += max(0, prompt - cached) + completion
            row["prompt"] += prompt
            row["cached"] += cached
            data = {name: _recent(buckets, now) for name, buckets in data.items()}
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps({name: buckets for name, buckets in data.items() if buckets}),
                            encoding="utf-8")
            os.replace(temp, path)
    except OSError as e:
        print(f"[DAS] Could not save the token count ({type(e).__name__}).")


def record(model, usage, path=None):
    """The same, from the `usage` object of a Groq reply (or None)."""
    if usage is None:
        return
    details = getattr(usage, "prompt_tokens_details", None)
    add(model, getattr(usage, "prompt_tokens", 0), getattr(details, "cached_tokens", 0),
        getattr(usage, "completion_tokens", 0), path=path)


def totals(path=None, clock=time.time):
    """{model: {"used", "prompt", "cached"}} for the last 24 hours."""
    path = Path(path or config.GROQ_USAGE_FILE)
    now = clock()
    try:
        with _locked(path):
            data = _read(path)
    except OSError:
        return {}
    result = {}
    for model, hours in data.items():
        rows = _recent(hours, now).values()
        if rows:
            result[model] = {key: sum(row.get(key, 0) for row in rows)
                             for key in ("used", "prompt", "cached")}
    return result


def daily_limit(model):
    """The tokens-per-day limit for a model, or None if we do not know it.
    GROQ_TPD_<name after the slash> in .env, for example GROQ_TPD_gpt-oss-20b=200000."""
    name = model.rsplit("/", 1)[-1]
    value = os.getenv(f"GROQ_TPD_{name}", "").strip()
    if value:
        try:
            return int(float(value))
        except ValueError:
            print(f"[DAS] GROQ_TPD_{name} is not a number; ignoring it.")
    return config.GROQ_TPD_DEFAULTS.get(name)

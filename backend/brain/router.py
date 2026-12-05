"""Which Groq model answers a request, and what to do when it cannot.

THE IDEA
Groq's free limits are per model. So:
  - "small" route: chit-chat and one simple command -> the small model, with the "basic" tools
  - "big"   route: mail, calendar, WhatsApp, several steps, long requests -> the big model,
                   with all tools
Each route has a CHAIN of models. When one has used up its day, the next one is tried.

If the small model's first reply looks wrong, it is thrown away and the big model is asked
instead (check_first_reply). This only ever happens BEFORE a tool has run, so nothing is
done twice.

Everything here is plain word lists and small functions, so the choice is easy to explain.
"""

import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from backend import config
from backend.brain.prompts import is_translation
from backend.tools.base import ToolError, validate_args
from backend.tools.registry import ASK_BIGGER

SMALL, BIG = "small", "big"


def chain(route):
    """The models for a route, best first."""
    # The fallback model is LAST in both: its Malayalam is weak.
    if route == SMALL:
        return [config.MODEL_SMALL, config.MODEL_BIG, config.MODEL_FALLBACK]
    return [config.MODEL_BIG, config.MODEL_SMALL, config.MODEL_FALLBACK]


def all_models():
    return [config.MODEL_BIG, config.MODEL_SMALL, config.MODEL_FALLBACK]


def model_params(model):
    """Only send parameters the model understands."""
    params = {"max_tokens": 1024, "temperature": 0.6}
    if "gpt-oss" in model:
        params["reasoning_effort"] = "low"
    elif "qwen" in model:
        params["reasoning_format"] = "hidden"     # never send its thinking back
    return params


# ---------------------------------------------------------------- choosing the route
LONG_REQUEST_WORDS = 25

# English words are matched as whole words; Malayalam is matched anywhere in the text,
# because endings are glued to the word (കലണ്ടറിൽ, മെയിലുകൾ).
BIG_ENGLISH = {
    "mail/calendar word": r"e-?mails?|mails?|inbox|gmail|calendar|meetings?|schedule|"
                          r"appointments?|events?|reply|am i free",
    "message word": r"whats ?app|message|text (to )?\w+ (that|saying)",
    "job word": r"jobs?|resume|recruiter|cover letter",
    "coding word": r"claude|cloud code|clod code|coding job",
    "read aloud": r"read .{0,40}(?:aloud|out loud)|read (?:it|that|this) out",
    "several steps": r"and then|after that|then (open|send|search|read|add|copy|take)|"
                     r"and (also )?(open|send|search|read|add|copy|take|tell|email|mail)",
}
BIG_MALAYALAM = {
    "mail/calendar word": ("മെയിൽ", "മെയില", "കലണ്ട", "മീറ്റിംഗ്", "ഷെഡ്യൂൾ", "ഷെഡ്യൂള",
                           "അപ്പോയിന്റ്", "ഇൻബോക്സ്"),
    "message word": ("വാട്സ", "വാട്ട്സ", "മെസ്സേജ്", "മെസേജ്", "സന്ദേശം"),
    "job word": ("ജോലി", "റെസ്യൂമെ"),
    "coding word": ("ക്ലോഡ്", "ക്ലൗഡ് കോഡ്", "കോഡിംഗ്"),
    "several steps": ("എന്നിട്ട്", "അതിനു ശേഷം", "അതിന് ശേഷം"),
}


def pick_route(text):
    """Returns (route, reason). The reason never repeats the user's words."""
    lowered = (text or "").casefold()
    for reason, pattern in BIG_ENGLISH.items():
        if re.search(rf"\b(?:{pattern})\b", lowered):
            return BIG, reason
    for reason, stems in BIG_MALAYALAM.items():
        if any(stem in lowered for stem in stems):
            return BIG, reason
    if is_translation(text):
        return BIG, "translation"       # the big model's Malayalam is better
    if len(lowered.split()) > LONG_REQUEST_WORDS:
        return BIG, "long request"
    return SMALL, "simple request"


# ---------------------------------------------------------------- should the small reply be thrown away?
RAW_TOOL_CALL = re.compile(r"<\|[a-z_]+\|>|<function|</?tool_call>|\bfunctions\.\w+|\{\s*\"(name|arguments)\"\s*:")


def is_garbled(text):
    """Empty, mostly strange characters, or a tool call written out as words."""
    stripped = text.strip()
    if not stripped or RAW_TOOL_CALL.search(stripped):
        return True
    if not any(c.isalnum() for c in stripped):
        return True
    strange = sum(c == "�" or (ord(c) < 32 and c not in "\n\r\t") for c in stripped)
    return strange > len(stripped) * 0.2


def check_first_reply(text, calls, executor):
    """Look at the small model's first reply BEFORE anything runs.
    calls: list of {"name", "arguments"}. Returns None if it is fine, else why it is not."""
    if not calls:
        return "empty or garbled answer" if is_garbled(text) else None
    if len(calls) >= 3:
        return f"asked for {len(calls)} tool calls"
    basic = {s["function"]["name"] for s in executor.schemas(SMALL)}
    full = {s["function"]["name"] for s in executor.schemas(BIG)}
    for call in calls:
        name = call["name"]
        if name == ASK_BIGGER:
            return "asked for the bigger model"
        if name not in basic:
            return f"needs the tool {name}" if name in full else "called a tool that does not exist"
        try:
            args = json.loads(call.get("arguments") or "{}")
            validate_args(executor.tools[name].parameters, {} if args is None else args)
        except (ValueError, ToolError):
            return f"bad arguments for {name}"
    return None


def is_bad_tool_call_error(error):
    """Groq refuses a reply itself when the model wrote a broken tool call."""
    text = str(error).lower()
    return any(mark in text for mark in ("tool_use_failed", "failed to call a function",
                                          "failed to parse tool call", "tool call validation"))


# ---------------------------------------------------------------- rate limits
def classify_error(error):
    """What a Groq API error means for the chain. Returns (kind, seconds_to_wait):
      "daily"       the model's day is used up: remember it and use the next model
      "minute"      too fast right now: wait a moment, or use the next model
      "unavailable" this model cannot take the request: use the next model
      "other"       not something another model would fix"""
    status = getattr(error, "status_code", None)
    text = str(error).lower()
    try:
        wait = max(0.0, float(error.response.headers.get("retry-after")))
    except (AttributeError, TypeError, ValueError):
        wait = None
    if status == 429:
        daily = "per day" in text or "(tpd)" in text or "(rpd)" in text
        if daily or (wait is not None and wait > 300):
            return "daily", wait
        return "minute", wait
    if status == 413 or (status in (400, 404) and ("model_not_found" in text or "decommissioned" in text)):
        return "unavailable", wait
    if isinstance(status, int) and status >= 500:
        return "unavailable", wait
    return "other", wait


class Limits:
    """Which models have used up their day, and until when. Saved to a small file so a
    restart remembers it. path=None keeps it in memory only (tests, evals)."""

    UNKNOWN_WAIT = 3600      # Groq did not say: try again in an hour

    def __init__(self, path=None, clock=time.time):
        self.path = Path(path) if path else None
        self.clock = clock
        self._lock = threading.Lock()
        self._until = {}          # model -> epoch seconds
        if self.path:
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self._until = {str(m): float(t) for m, t in saved.items()}
            except (OSError, ValueError, AttributeError, TypeError):
                self._until = {}

    def mark_used_up(self, model, seconds=None):
        with self._lock:
            self._until[model] = self.clock() + (seconds or self.UNKNOWN_WAIT)
            data = json.dumps(self._until)
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(data, encoding="utf-8")
            except OSError as e:
                print(f"[DAS] Could not save the rate limit file: {e}")

    def until(self, model):
        """When this model is usable again (epoch seconds), or None if it is usable now."""
        with self._lock:
            end = self._until.get(model)
        return end if end and end > self.clock() else None

    def available(self, route):
        return [m for m in chain(route) if not self.until(m)]

    def when(self, epoch):
        moment = datetime.fromtimestamp(epoch)
        today = datetime.fromtimestamp(self.clock()).date()
        return f"{moment:%H:%M}" + ("" if moment.date() == today else " tomorrow")

    def status(self):
        """For the side panel: [{"model", "status"}]."""
        rows = []
        for model in all_models():
            end = self.until(model)
            rows.append({"model": model, "status": f"used up until {self.when(end)}" if end else "ok"})
        return rows

    def notice(self):
        """A banner sentence when some route has no model left, else None."""
        for route in (SMALL, BIG):
            if not self.available(route):
                first = min(self.until(m) for m in chain(route))
                return f"Groq's daily limit is used up. It starts to reset at {self.when(first)}."
        return None

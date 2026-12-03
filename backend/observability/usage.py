"""How much of Sarvam DAS has used, per day, and a guess of the credits left.

DAS does not ask Sarvam for the balance. You write the balance you saw, and the day you saw
it, into .env; DAS counts audio seconds (speech-to-text) and characters (text-to-speech) from
that day on, times the price. It is an ESTIMATE: the dashboard is the truth.
"""

import json
import threading
from datetime import date

from backend import config

LOW_SHARE = 0.20        # warn below this share of the balance
EMPTY_SHARE = 0.01      # "about zero": use the offline voice


class SarvamUsage:
    def __init__(self, path=None, credits=None, since="", stt_price=30.0, tts_price=30.0, today=date.today):
        """path=None keeps the counts in memory only."""
        self.path, self.credits, self.since = path, credits, since
        self.stt_price, self.tts_price, self.today = stt_price, tts_price, today
        self._lock = threading.Lock()
        self.data = {"days": {}, "told_out": ""}
        if path:
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.data["days"] = dict(saved.get("days", {}))
                self.data["told_out"] = str(saved.get("told_out", ""))
            except (OSError, ValueError, AttributeError, TypeError):
                pass

    @classmethod
    def from_config(cls):
        return cls(config.SARVAM_USAGE_FILE, config.SARVAM_CREDITS, config.SARVAM_CREDITS_DATE,
                   config.SARVAM_STT_PRICE, config.SARVAM_TTS_PRICE)

    def _day(self):
        return self.data["days"].setdefault(self.today().isoformat(), {"stt_seconds": 0.0, "tts_chars": 0})

    def add_stt(self, seconds):
        with self._lock:
            day = self._day()
            day["stt_seconds"] = round(day["stt_seconds"] + seconds, 2)
        self._save()

    def add_tts(self, characters):
        with self._lock:
            self._day()["tts_chars"] += characters
        self._save()

    def _save(self):
        if not self.path:
            return
        with self._lock:
            text = json.dumps(self.data, indent=1)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(text, encoding="utf-8")
        except OSError as e:
            print(f"[DAS] Could not save the usage file: {e}")

    def spent_since_balance(self):
        """Rupees used from the balance date on (that whole day counts: better too careful)."""
        with self._lock:
            days = [d for day, d in self.data["days"].items() if day >= self.since]
            seconds = sum(d.get("stt_seconds", 0) for d in days)
            characters = sum(d.get("tts_chars", 0) for d in days)
        return seconds / 3600 * self.stt_price + characters / 10_000 * self.tts_price

    def remaining(self):
        """Estimated rupees left, or None if no balance was given in .env."""
        if self.credits is None:
            return None
        return max(0.0, self.credits - self.spent_since_balance())

    def is_low(self):
        left = self.remaining()
        return left is not None and left < self.credits * LOW_SHARE

    def is_empty(self):
        left = self.remaining()
        return left is not None and left <= self.credits * EMPTY_SHARE

    def should_tell_out(self):
        """True once per balance: the next top-up (new date or amount) resets it."""
        key = f"{self.since}:{self.credits}"
        with self._lock:
            if self.data["told_out"] == key:
                return False
            self.data["told_out"] = key
        self._save()
        return True

    def summary(self):
        with self._lock:
            day = dict(self.data["days"].get(self.today().isoformat(), {}))
        left = self.remaining()
        return {"remaining": None if left is None else round(left, 1), "credits": self.credits,
                "stt_seconds_today": round(day.get("stt_seconds", 0)),
                "tts_chars_today": day.get("tts_chars", 0)}

"""Is Sarvam usable right now, or should the offline voice take over?

After a failure DAS stays offline for a while ("sticky"), so one reply is not half in one
voice and half in another, and every sentence does not wait for its own timeout.
"""

import threading
import time

from backend.observability.usage import SarvamUsage

STICKY_SECONDS = 300            # after a network / server / key error
OUT_OF_CREDITS_SECONDS = 3600   # then try again, in case credits were added

OUT_OF_CREDITS_TEXT = "Sarvam credits are out, using offline voice."
ENGLISH_ONLY_TEXT = "In offline mode I understand English only."


def is_out_of_credits(error):
    response = getattr(error, "response", None)
    if response is None:
        return False
    return response.status_code == 402 or "insufficient_quota" in (response.text or "")


class SarvamHealth:
    def __init__(self, usage, clock=time.monotonic):
        self.usage, self.clock = usage, clock
        self.on_change = lambda: None                 # the UI banner and side panel
        self.engines = {"stt": "sarvam", "tts": "sarvam"}     # what was used last, for the logs
        self.out_of_credits = False
        self._down_until = 0.0
        self._offline = False
        self._announcements = []
        self._said_english_only = False
        self._lock = threading.Lock()
        self.local_speaker = None

    def should_try(self):
        if self.usage.is_empty():
            self._set_out_of_credits()
            return False
        return self.clock() >= self._down_until

    def failed(self, error):
        status = getattr(getattr(error, "response", None), "status_code", None)
        if is_out_of_credits(error):
            self._down_until = self.clock() + OUT_OF_CREDITS_SECONDS
            self._set_out_of_credits()
        elif status is None or status >= 500 or status in (401, 403, 429):
            self._down_until = self.clock() + STICKY_SECONDS
        # any other 4xx: something about this one request; try Sarvam again next time

    def _set_out_of_credits(self):
        if not self.out_of_credits:
            self.out_of_credits = True
            self.on_change()

    def used(self, part, engine):
        """part: "stt" or "tts". Call after it worked."""
        self.engines[part] = engine
        offline = engine != "sarvam"
        if offline and self.out_of_credits and self.usage.should_tell_out():
            with self._lock:                  # said once per balance, only when really offline
                self._announcements.append(OUT_OF_CREDITS_TEXT)
        if offline == self._offline:
            return
        self._offline = offline
        if not offline:                      # Sarvam is back: forget the "once" messages
            self.out_of_credits = False
            self._said_english_only = False
            self.local_speaker = None
        self.on_change()

    def offline(self):
        return self._offline

    def take_announcements(self):
        """Sentences DAS should say once, now."""
        with self._lock:
            lines, self._announcements = self._announcements, []
        return lines

    def english_only_message(self):
        """The sentence to say, or None once it has been said in this offline spell."""
        return None if self._said_english_only else ENGLISH_ONLY_TEXT

    def english_only_was_said(self):
        """Call only after it was really played: a failed or interrupted try does not count."""
        self._said_english_only = True


_health = None


def health():
    global _health
    if _health is None:
        _health = SarvamHealth(SarvamUsage.from_config())
    return _health

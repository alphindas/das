"""The approval gate: DAS must get a "yes" before it does anything risky.

Rules (see docs/ARCHITECTURE.md):
- every approval has a new random id
- an id can be answered once, and only while it is waiting; the first answer wins
  (a button press or a spoken answer)
- only the JSON value true means yes; anything else, a timeout, or a lost
  connection means no
- every approval ends with an approval_resolved message

A CHOICE ("Morning" / "Evening") uses the same card and the same rules, but is answered with one
of the offered values. A yes/no answer never picks one, and no answer picks nothing.
"""

import secrets
import threading
import unicodedata

from backend import config

# ---------- understanding a spoken answer ----------
# Speech-to-text may write the same word in English letters, Malayalam script or Devanagari
# (Sarvam is asked to detect the language). The first group of each set is the original list,
# the rest are common spellings. Add what the "Approval try" log lines show you.
YES_WORDS = {
    "yes", "yeah", "yep", "yup", "yea", "okay", "ok", "okey", "haan", "han", "haa", "sheri", "shari", "seri",
    "ശരി", "ശെരി", "അതെ", "athe",
    "യെസ്", "ഓക്കേ", "ഒക്കെ", "ഓകെ", "ഹാ", "ഹാൻ",          # Malayalam spellings of yes / okay / haan
    "हाँ", "हां", "हा",                                     # Devanagari haan
}
NO_WORDS = {
    "no", "nope", "nah", "cancel", "stop", "not", "never", "dont", "venda", "vendaa", "illa",
    "വേണ്ട", "വേണ്ടാ", "ഇല്ല",
    "നോ", "കാൻസൽ",                                          # Malayalam spellings of no / cancel
    "नहीं", "नही", "ना",                                     # Devanagari nahin / na
}
MAX_ANSWER_WORDS = 4


def parse_answer_explained(text):
    """Returns (answer, reason). answer is "yes", "no" or "unclear"; reason says why,
    so the log can show what happened to a short spoken answer."""
    text = text.casefold().replace("'", "").replace("’", "")
    # Punctuation and symbols become spaces. (Do not strip by "is it a letter": Malayalam
    # vowel signs are not letters, and removing them would break the words.)
    text = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in text)
    words = text.split()
    if not words:
        return "unclear", "nothing was written"
    if len(words) > MAX_ANSWER_WORDS:
        return "unclear", f"{len(words)} words (only {MAX_ANSWER_WORDS} or fewer count)"
    yes_found = [w for w in words if w in YES_WORDS]
    no_found = [w for w in words if w in NO_WORDS]
    if yes_found and not no_found:
        return "yes", f"matched yes word {yes_found[0]!r}"
    if no_found and not yes_found:
        return "no", f"matched no word {no_found[0]!r}"
    if yes_found and no_found:
        return "unclear", f"both a yes word {yes_found[0]!r} and a no word {no_found[0]!r}"
    return "unclear", f"no yes or no word in {words}"


def parse_answer(text):
    """Turn what the user said into "yes", "no" or "unclear"."""
    return parse_answer_explained(text)[0]


# ---------- the gate ----------
class _Pending:
    def __init__(self, text, details=None, choices=None):
        self.text = text
        self.details = details
        self.choices = choices          # [{"value", "label"}], or None for yes / no
        self.done = threading.Event()
        self.ok = False
        self.choice = None


class ApprovalGate:
    def __init__(self, send):
        """send: function that takes a dict and sends it to the UI."""
        self._send = send
        self._lock = threading.Lock()
        self._pending = {}      # id -> _Pending

    def begin(self, text, details=None, choices=None):
        """Show the question on screen and start waiting. Returns the approval id.
        details: optional full text for the approval card (for example the whole email);
        the spoken question stays short."""
        approval_id = secrets.token_hex(8)
        with self._lock:
            self._pending[approval_id] = _Pending(text, details, choices)
        self._send({"type": "state", "state": "approval"})
        message = {"type": "approval", "id": approval_id, "text": text}
        if details:
            message["details"] = details
        if choices:
            message["choices"] = choices
        self._send(message)
        return approval_id

    def is_open(self, approval_id):
        with self._lock:
            return approval_id in self._pending

    def wait(self, approval_id, timeout=config.APPROVAL_TIMEOUT_SECONDS, cancel=None):
        """Wait for an answer from anywhere. Returns True only for an explicit yes.
        A timeout, or `cancel` being set, settles it as no."""
        pending = self._wait(approval_id, timeout, cancel)
        return pending is not None and pending.ok

    def wait_choice(self, approval_id, timeout=config.APPROVAL_TIMEOUT_SECONDS, cancel=None):
        """The same for a choice. Returns the chosen value, or None (nothing was chosen)."""
        pending = self._wait(approval_id, timeout, cancel)
        return pending.choice if pending is not None else None

    def _wait(self, approval_id, timeout, cancel):
        with self._lock:
            pending = self._pending.get(approval_id)
        if pending is None:
            return None
        waited = 0.0
        while waited < timeout and not pending.done.is_set():
            if cancel is not None and cancel.is_set():
                break
            pending.done.wait(0.1)
            waited += 0.1
        if not self.resolve(approval_id, False):
            pending.done.wait(1)         # an answer won the race: let it finish
        return pending

    def request(self, text, timeout=config.APPROVAL_TIMEOUT_SECONDS):
        """Button-only approval that blocks the calling thread."""
        return self.wait(self.begin(text), timeout)

    def resolve(self, approval_id, ok):
        """Answer an approval. Safe to call from any thread. Returns True if the
        answer was accepted (the id was waiting right now)."""
        with self._lock:
            pending = self._pending.pop(approval_id, None)
        if pending is None:
            return False
        # the string "true" or the number 1 are not yes; a choice is never answered by a yes
        pending.ok = ok is True and not pending.choices
        pending.done.set()
        self._send({"type": "approval_resolved", "id": approval_id, "ok": pending.ok})
        return True

    def choose(self, approval_id, value):
        """A choice button. Only a value that was offered counts; anything else is ignored."""
        with self._lock:
            pending = self._pending.get(approval_id)
            if pending is None or value not in [c["value"] for c in pending.choices or []]:
                return False
            del self._pending[approval_id]
        pending.choice = value
        pending.done.set()
        self._send({"type": "approval_resolved", "id": approval_id, "ok": True, "choice": value})
        return True

    def waiting(self):
        """Approvals still waiting, to show again after the UI reconnects."""
        with self._lock:
            return [{"id": i, "text": p.text, **({"details": p.details} if p.details else {}),
                     **({"choices": p.choices} if p.choices else {})}
                    for i, p in self._pending.items()]

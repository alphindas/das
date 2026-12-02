"""The approval gate: DAS must get a "yes" before it does anything risky.

Rules (see docs/ARCHITECTURE.md):
- every approval has a new random id
- an id can be answered once, and only while it is waiting
- only the JSON value true means yes; anything else, a timeout, or a lost
  connection means no
- every approval ends with an approval_resolved message
"""

import secrets
import threading

from backend import config


class _Pending:
    def __init__(self, text):
        self.text = text
        self.done = threading.Event()
        self.ok = False


class ApprovalGate:
    def __init__(self, send):
        """send: function that takes a dict and sends it to the UI."""
        self._send = send
        self._lock = threading.Lock()
        self._pending = {}      # id -> _Pending

    def request(self, text, timeout=config.APPROVAL_TIMEOUT_SECONDS):
        """Show the question and wait. Returns True only for an explicit yes.
        Blocks the calling thread, so call it from the voice thread."""
        approval_id = secrets.token_hex(8)
        pending = _Pending(text)
        with self._lock:
            self._pending[approval_id] = pending
        self._send({"type": "state", "state": "approval"})
        self._send({"type": "approval", "id": approval_id, "text": text})
        pending.done.wait(timeout)
        # Settle it ourselves if nobody did (timeout). resolve() ignores a second answer.
        if not self.resolve(approval_id, False):
            pending.done.wait(1)         # a button press won the race: let it finish
        return pending.ok

    def resolve(self, approval_id, ok):
        """Answer an approval. Safe to call from any thread. Returns True if the
        answer was accepted (the id was waiting right now)."""
        with self._lock:
            pending = self._pending.pop(approval_id, None)
        if pending is None:
            return False
        pending.ok = ok is True          # the string "true" or the number 1 are not yes
        pending.done.set()
        self._send({"type": "approval_resolved", "id": approval_id, "ok": pending.ok})
        return True

    def waiting(self):
        """Approvals still waiting, to show again after the UI reconnects."""
        with self._lock:
            return [{"id": i, "text": p.text} for i, p in self._pending.items()]

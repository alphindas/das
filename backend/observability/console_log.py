"""Send everything DAS prints to a small rotating log file (logs/backend.log).

Used when DAS starts hidden (no console window): Electron sets DAS_LOG_TO_FILE=1. When you
run `python -m backend.main` yourself, nothing changes: output stays in the console.

Privacy: this file receives exactly what would have been printed to the console, and the
privacy rules already keep mail, calendar and WhatsApp text off the console (see
backend/tools/mail_calendar.py). Nothing extra is logged here.

Size: the file rotates at 256 KB and keeps 2 older files, so the logs never take more than
about 768 KB.
"""

import os
import sys
import threading
from datetime import datetime

MAX_BYTES = 256 * 1024
BACKUPS = 2


class LogStream:
    """A minimal file-like object for sys.stdout / sys.stderr."""

    encoding = "utf-8"
    errors = "replace"

    def __init__(self, path, max_bytes=MAX_BYTES, backups=BACKUPS, mirror=None):
        """mirror: an optional second stream that gets the same lines (without the timestamp).
        Electron reads the hidden backend's output through it to learn why a start failed."""
        self._mirror = mirror
        self.path = str(path)
        self.max_bytes = max_bytes
        self.backups = backups
        self._partial = ""
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._file = open(self.path, "a", encoding="utf-8")

    # ----- what print() needs -----
    def write(self, text):
        with self._lock:
            self._partial += text
            while "\n" in self._partial:
                line, self._partial = self._partial.split("\n", 1)
                self._write_line(line)
        return len(text)

    def flush(self):
        pass                     # every line is flushed as it is written

    def isatty(self):
        return False

    def reconfigure(self, **_ignored):
        pass                     # main.py asks the console for errors="replace"; not needed here

    def close(self):
        with self._lock:
            if self._partial:
                self._write_line(self._partial)
                self._partial = ""
            self._file.close()

    # ----- the file -----
    def _write_line(self, line):
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        text = f"{stamp} {line}\n"
        if self._mirror is not None:
            try:
                self._mirror.write(line + "\n")
                self._mirror.flush()
            except Exception:
                self._mirror = None      # the reader is gone (Electron closed): stop trying
        if self._file.tell() + len(text.encode("utf-8")) > self.max_bytes:
            self._rotate()
        self._file.write(text)
        self._file.flush()

    def _rotate(self):
        """backend.log -> backend.log.1 -> backend.log.2 (the oldest is deleted)."""
        self._file.close()
        for number in range(self.backups, 0, -1):
            older = f"{self.path}.{number}"
            newer = f"{self.path}.{number - 1}" if number > 1 else self.path
            if os.path.exists(newer):
                os.replace(newer, older)
        self._file = open(self.path, "a", encoding="utf-8")


def install(path, mirror=True):
    """Make print() and error messages go to the log file (and still to the old stdout, which
    for a hidden start is a pipe that Electron reads)."""
    stream = LogStream(path, mirror=sys.stdout if mirror else None)
    sys.stdout = stream
    sys.stderr = stream
    return stream

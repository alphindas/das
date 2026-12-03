"""Helpers for audio devices that change while DAS runs (headphones plugged in, a USB mic
removed, the laptop waking from sleep).

PortAudio (the library under sounddevice) makes its list of devices ONCE, when it starts.
After a device change that list is stale, and "the default microphone" still points at the
old one. So to see a change we need a FRESH look:
- refresh_portaudio() throws the list away and builds it again (only safe while no audio
  stream is open: the voice loop calls it between close and open).
- default_input_name() asks a brand new Python process which microphone is the default NOW.
  That works while our own stream is open. It costs about 0.2 s of CPU every 15 s.
"""

import os
import subprocess
import sys

import sounddevice as sd

CREATE_NO_WINDOW = 0x08000000       # Windows: do not flash a console window for the helper
PROBE_CODE = "import sounddevice as sd; print(sd.query_devices(kind='input')['name'])"


def refresh_portaudio():
    """Make PortAudio look at the devices again. Close every stream before calling this."""
    sd._terminate()
    sd._initialize()


def default_input_name(timeout=10):
    """The name of the default microphone right now, or None if it could not be found
    (no microphone, or the helper took too long). Never raises."""
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-c", PROBE_CODE],
            capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,       # never inherit the pipe Electron uses to watch us
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    name = result.stdout.decode("utf-8", errors="replace").strip()
    return name or None

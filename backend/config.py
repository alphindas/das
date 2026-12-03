"""All DAS settings in one place. Values come from .env in the project folder."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_DIR / ".env")

# ---------- audio ----------
SAMPLE_RATE = 16000          # openWakeWord and Sarvam both like 16 kHz
FRAME = 1280                 # 80 ms chunks, what openWakeWord expects

# ---------- wake word ----------
WAKE_MODEL = os.getenv("DAS_WAKE_MODEL", "hey_jarvis")   # swap to your hey_das.onnx later
WAKE_THRESHOLD = float(os.getenv("DAS_WAKE_THRESHOLD", "0.5"))
WAKE_DEBUG = os.getenv("DAS_WAKE_DEBUG", "") == "1"   # print the peak wake score every second

# ---------- recording ----------
# silero-vad gives each 32 ms a score from 0 to 1. At or above this counts as speech.
# Raise it if background noise counts as speech; lower it if quiet speech is missed.
VAD_THRESHOLD = float(os.getenv("DAS_VAD_THRESHOLD", "0.5"))
SILENCE_SECONDS = float(os.getenv("DAS_SILENCE_SECONDS", "1.2"))  # stop after this much quiet
MAX_COMMAND_SECONDS = 12

# ---------- barge-in (interrupting DAS while it talks) ----------
# "wake":  say the wake word to interrupt. Safe with speakers, because DAS's own voice
#          is unlikely to sound like the wake word.
# "voice": simply start talking. Use headphones only: with speakers, DAS hears itself.
BARGE_IN = os.getenv("DAS_BARGE_IN", "wake").strip().lower()
if BARGE_IN not in ("wake", "voice"):
    raise SystemExit('[DAS] DAS_BARGE_IN must be "wake" or "voice".')
BARGE_IN_VOICE_SECONDS = 0.4   # "voice" mode: speech this long in a row counts as interrupting

# ---------- UI connection ----------
DEV = os.getenv("DAS_DEV", "") == "1"    # dev mode also lets the Vite dev server connect
WS_HOST = "127.0.0.1"                    # never 0.0.0.0
WS_PORT = 8765
WS_AUTH_SECONDS = 3
APPROVAL_TIMEOUT_SECONDS = 60            # no answer in this time means "no"
LEVELS_PER_SECOND = 30

# ---------- tools and safety ----------
MAX_TOOL_CALLS = 4               # per spoken request; then DAS stops and says why
TOOL_RESULT_CHARS = 6000         # text from the web / clipboard is cut to this
ANSWER_SECONDS = 6               # how long DAS listens for a spoken yes/no


def _folders_from_env():
    """The folders open_path may use: your user folder and this project, plus any
    folders listed in DAS_ALLOWED_FOLDERS (separated by ";"), for example D:/projects;D:/notes"""
    folders = [Path.home(), PROJECT_DIR]
    for entry in os.getenv("DAS_ALLOWED_FOLDERS", "").split(";"):
        entry = entry.strip().strip('"')
        if entry:
            folders.append(Path(entry))
    return folders


ALLOWED_FOLDERS = _folders_from_env()

# ---------- Google (Gmail + Calendar) ----------
SECRETS_DIR = PROJECT_DIR / "secrets"                    # gitignored
GOOGLE_CLIENT_FILE = SECRETS_DIR / "google_client.json"  # downloaded from Google Cloud
CONTACTS_FILE = SECRETS_DIR / "contacts.json"            # {"priya": "priya@example.com"}


def _timezone_name():
    """DAS_TIMEZONE from .env, else the Windows timezone. Stops with a clear message if wrong."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    name = os.getenv("DAS_TIMEZONE", "").strip()
    if not name:
        import tzlocal
        name = tzlocal.get_localzone_name() or "UTC"
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise SystemExit(f'[DAS] DAS_TIMEZONE "{name}" is not a timezone name (example: Asia/Kolkata).')
    return name


TIMEZONE = _timezone_name()

# ---------- logs ----------
LOG_DIR = PROJECT_DIR / "logs"
LATENCY_LOG = LOG_DIR / "latency.jsonl"
BACKEND_LOG = LOG_DIR / "backend.log"           # used when DAS starts hidden (DAS_LOG_TO_FILE=1)
LOG_TO_FILE = os.getenv("DAS_LOG_TO_FILE", "") == "1"

# ---------- models ----------
LLM_MODEL = os.getenv("DAS_LLM_MODEL", "openai/gpt-oss-120b")
TTS_SPEAKER = os.getenv("DAS_TTS_SPEAKER", "shubh")


def get_key(name):
    """An API key from .env, or None. Tools use this so a missing key is a tool error,
    not a crash."""
    return os.getenv(name) or None


def require_key(name):
    """Return an API key from .env, or stop with a clear message."""
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"[DAS] {name} is missing. Add it to .env (see .env.example).")
    return value

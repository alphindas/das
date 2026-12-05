"""All DAS settings in one place. Values come from .env in the project folder."""

import os
import re
from datetime import date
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

# ---------- conversation mode (keep listening after a reply) ----------
CONVERSATION_IDLE_SECONDS = 120      # this long without a request ends the conversation
# Speech must last this long to count: the same as a command. At 0.4, "bye" and "നന്ദി" were lost.
CONVERSATION_START_SECONDS = float(os.getenv("DAS_CONVERSATION_START_SECONDS", "0.2"))
CONVERSATION_LOUDNESS_RATIO = float(os.getenv("DAS_CONVERSATION_LOUDNESS", "3"))  # times the room
CONVERSATION_MAX_IGNORED = 2         # this many ignored utterances in a row end it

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
# IPv6 hangs on this PC (see backend/net.py): try IPv4 addresses first. "0": the normal order.
PREFER_IPV4 = os.getenv("DAS_PREFER_IPV4", "1") != "0"

# ---------- models ----------
# backend/brain/router.py picks between these. (DAS_LLM_MODEL is no longer used.)
MODEL_SMALL = os.getenv("DAS_MODEL_SMALL", "openai/gpt-oss-20b")
MODEL_BIG = os.getenv("DAS_MODEL_BIG", "openai/gpt-oss-120b")
MODEL_FALLBACK = os.getenv("DAS_MODEL_FALLBACK", "qwen/qwen3.8-27b")     # last: weak Malayalam

# ---------- small state files (gitignored) ----------
DATA_DIR = PROJECT_DIR / "data"
GROQ_LIMITS_FILE = DATA_DIR / "groq_limits.json"     # models that used up their day
GROQ_USAGE_FILE = DATA_DIR / "groq_usage.json"       # tokens used per model in the last 24 h
# Tokens per day from Groq's rate-limit table. Check yours at console.groq.com/settings/limits
# and override in .env with GROQ_TPD_<model>, for example GROQ_TPD_gpt-oss-20b=200000.
GROQ_TPD_DEFAULTS = {"gpt-oss-20b": 200_000, "gpt-oss-120b": 200_000}
SARVAM_USAGE_FILE = DATA_DIR / "usage.json"          # seconds and characters per day
EVERYDAY_DB = DATA_DIR / "everyday.db"               # reminders, alarms, timers, notes, to-dos
FX_CACHE_FILE = DATA_DIR / "fx_rates.json"           # exchange rates (backend/tools/calc.py)

# ---------- memory ("remember that ...") ----------
MEMORY_DB = DATA_DIR / "memory.db"
MEMORY_MAX_CHARS = 300           # the longest one memory
MEMORY_PER_TURN = 3              # at most this many are put next to a question
# How close (0..1) a memory must be to a question to be put next to it. Tuned on English and
# Malayalam pairs with multilingual-e5-small (see docs/DECISIONS.md).
MEMORY_MIN_SIMILARITY = 0.82

# ---------- job agent (backend/jobs/) ----------
JOB_WATCHLIST_FILE = SECRETS_DIR / "job_watchlist.json"   # companies whose job boards are read
RESUME_PDF = SECRETS_DIR / "resume.pdf"
RESUME_FILE = SECRETS_DIR / "resume.json"                 # made from the PDF, then checked by you
JOBS_DB = DATA_DIR / "jobs.db"                            # the tracker
REMOTIVE_CACHE = DATA_DIR / "remotive_cache.json"
JOBS_DIR = PROJECT_DIR / "jobs"                           # tailored files and tracker.csv; gitignored

# ---------- coding help: "ask Claude Code to..." (backend/coding/) ----------
CODE_PROJECTS_FILE = SECRETS_DIR / "code_projects.json"   # the only folders Claude Code may work in
CODE_OUTPUT_DIR = DATA_DIR / "code"                       # whole answers, gitignored
CODE_MODEL = os.getenv("DAS_CODE_MODEL", "sonnet")
CODE_TIMEOUT_SECONDS = 600       # a job that takes longer is stopped
CODE_MAX_TURNS = 25

# ---------- morning briefing ----------
BRIEFING_STATE_FILE = DATA_DIR / "briefing_state.json"    # the day it was last given
BRIEFING_AUTO = os.getenv("DAS_MORNING_BRIEFING", "1") != "0"   # "0": only when you say it
BRIEFING_FROM_HOUR, BRIEFING_UNTIL_HOUR = 8, 12           # first wake between these
BRIEFING_SOURCE_SECONDS = 5      # a source slower than this is left out
BRIEFING_MAX_CHARS = 650         # spoken: about 45 seconds
# Mail from these counts as job mail (besides subjects such as "interview").
_JOB_SENDERS = os.getenv("DAS_JOB_SENDERS", "") or (
    "linkedin.com,naukri.com,indeed.com,instahyre.com,wellfound.com,foundit.in")
JOB_SENDERS = [name for name in (part.strip() for part in _JOB_SENDERS.split(","))
               if re.fullmatch(r"[A-Za-z0-9._@-]+", name)]

# ---------- typed requests and reading aloud ----------
MAX_TYPED_CHARS = 2000           # the longest request you can type
MAIL_ALOUD_CHARS = 1500          # one part of an email read aloud (about Rs 4.5 of Sarvam speech)

# ---------- reminders, timers, alarms ----------
ALARM_RING_SECONDS = 300         # an unanswered alarm stops by itself, then counts as missed
TIMER_RING_SECONDS = 120         # the same for a timer
SNOOZE_MINUTES = 10              # "snooze" without a number
MISSED_GRACE_SECONDS = 120       # found this late (PC off or asleep) = missed, not rung
ALARM_MIN_VOLUME = 30            # alarms and timers are raised to at least this while ringing

# ---------- weather (Open-Meteo, no key) ----------
WEATHER_PLACE = os.getenv("DAS_WEATHER_PLACE", "").strip() or "Ernakulam"
ERNAKULAM = (9.98, 76.28)        # other places are looked up by name


# ---------- Sarvam credits (an estimate: Sarvam is not asked for the balance) ----------
def _number(name, default=None):
    value = os.getenv(name, "").strip()
    if not value:
        return default
    try:
        return float(value)
    except ValueError:
        raise SystemExit(f'[DAS] {name} must be a number, not "{value}".')


SARVAM_CREDITS = _number("DAS_SARVAM_CREDITS")                  # rupees, read from the dashboard
SARVAM_CREDITS_DATE = os.getenv("DAS_SARVAM_CREDITS_DATE", "").strip()   # the day you read it
if SARVAM_CREDITS_DATE:
    try:
        SARVAM_CREDITS_DATE = date.fromisoformat(SARVAM_CREDITS_DATE).isoformat()
    except ValueError:
        raise SystemExit("[DAS] DAS_SARVAM_CREDITS_DATE must look like 2026-12-03.")
SARVAM_STT_PRICE = _number("DAS_SARVAM_STT_PRICE", 30.0)        # rupees per hour of audio
SARVAM_TTS_PRICE = _number("DAS_SARVAM_TTS_PRICE", 30.0)        # rupees per 10,000 characters

# ---------- offline voice (used when Sarvam fails) ----------
MODELS_DIR = PROJECT_DIR / "backend" / "models"                 # gitignored
PIPER_ML_SPEAKER = int(_number("DAS_PIPER_ML_SPEAKER", 1))      # IMaSC voice: speaker 0 to 7
STT_DEBUG = os.getenv("DAS_STT_DEBUG", "") == "1"   # keep refused offline recordings in logs/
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

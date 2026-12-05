"""Which folders Claude Code may work in, the exact command that runs it, and its answer.

SAFETY IS IN THIS FILE, not in what the model decides:
- a folder must be in secrets/code_projects.json AND be the top of a git repository
- the access level decides which tools EXIST ("read" has no way to write or run anything)
- --restricted ignores your settings files and keeps the file tools inside the project;
  --permission-prompts none and "dontAsk" refuse everything not allowed up front
- secrets and every gitignored path are denied for reading and editing
- commits, pushes, deleting, network and installing are denied

LIMIT: at level "run", pytest and npm test execute the project's own code. The deny rules do
not reach inside those processes. That is why "run" always asks first.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from dotenv import dotenv_values

from backend import config
from backend.tools.base import ToolError

ACCESS = ("read", "edit", "run")
TOOLS = {"read": ["Read", "Glob", "Grep"],
         "edit": ["Read", "Glob", "Grep", "Edit", "Write"],
         "run": ["Read", "Glob", "Grep", "Edit", "Write", "Bash"]}
RUN_COMMANDS = ("git status", "git diff", "git log", "ls", "pytest", "python -m pytest", "npm test")
ALLOWED = {"read": [], "edit": ["Edit", "Write"],
           "run": ["Edit", "Write"] + [f"Bash({c}:*)" for c in RUN_COMMANDS]}
BLOCKED_COMMANDS = (
    "git commit", "git push", "git reset", "git checkout", "git switch", "git restore", "git clean",
    "git stash", "git rebase", "git merge", "git fetch", "git pull", "git clone", "git remote",
    "rm", "rmdir", "del", "mv", "cp", "curl", "wget", "ssh", "scp", "sftp", "ftp", "nc",
    "pip install", "pip3 install", "python -m pip", "npm install", "npm i", "npm ci", "npx",
    "powershell", "pwsh", "cmd")
# git diff and git log can WRITE a file with --output (git also accepts --out=...). Found in the
# live check: it skipped the edit rules.
BLOCKED_OPTIONS = ("Bash(git diff*--ou*)", "Bash(git log*--ou*)")
BLOCKED_TOOLS = ("WebFetch", "WebSearch", "PowerShell", "Agent", "Task")
SECRET_PATHS = (
    "./.env", "./.env.*", "**/.env", "**/.env.*", "./secrets/**", "**/secrets/**", "**/*.pem", "**/*.key",
    "**/*.pfx", "**/*.p12", "**/id_rsa*", "**/id_ed25519*", "**/*credentials*", "**/*client_secret*",
    "**/google_client*.json", "**/token*.json", "**/contacts.json", "**/.npmrc", "**/.pypirc", "**/.netrc",
    "./.git/**")
# The flags every run is built with...
SAFETY_FLAGS = ["--print", "--output-format", "json", "--restricted", "--strict-mcp-config",
                "--permission-prompts", "none", "--permission-mode", "dontAsk", "--no-session-persistence",
                "--disable-slash-commands"]
# ...and, listed again on its own, what the finished command MUST hold: (flag, its value or None).
# check_flags() compares the two, so a flag lost by a code change stops the run (fail closed).
REQUIRED = (("--print", None), ("--output-format", "json"), ("--restricted", None), ("--strict-mcp-config", None),
            ("--permission-prompts", "none"), ("--permission-mode", "dontAsk"), ("--no-session-persistence", None),
            ("--disable-slash-commands", None), ("--max-turns", "number"))
# Levels the live check found unsafe: {"run": "why"}. A level here is never started.
DISABLED_LEVELS = {}
# Kept in the job's environment; every other ANTHROPIC_* and CLAUDE* variable is removed.
KEEP_ENV = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH")
MAX_IGNORED = 150
MAX_COMMAND_CHARS = 28000           # Windows allows 32,767 for a whole command line
SPOKEN_CHARS = 280


def git(path, *args):
    """Output of one git command in a folder, or None if it fails."""
    try:
        done = subprocess.run(["git", "-C", str(path), *args], capture_output=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "surrogateescape") if done.returncode == 0 else None


# ---------- folders ----------
def listed_projects():
    """{name: path} from secrets/code_projects.json. Keys starting with "_" are comments."""
    try:
        data = json.loads(config.CODE_PROJECTS_FILE.read_text(encoding="utf-8-sig"))
        return {name: str(path) for name, path in data.items() if not name.startswith("_")}
    except (OSError, ValueError, AttributeError):
        return {}


def folder_problem(path):
    """Why this folder may not be used, or None."""
    try:
        if not Path(path).is_dir():
            return "it is not a folder on Windows"
    except OSError:                      # for example a WSL symlink
        return "it is not a folder on Windows"
    top = git(path, "rev-parse", "--show-toplevel")
    if top is None or Path(top.strip()).resolve() != Path(path).resolve():
        return "it is not a git repository"
    return None


def check_projects():
    """At start: say which listed folders cannot be used. Returns the names that can."""
    usable = []
    for name, path in listed_projects().items():
        problem = folder_problem(path)
        if problem:
            print(f"[DAS] Coding: project {name} skipped ({problem}).")
        else:
            usable.append(name)
    return usable


def find_project(spoken):
    """(name, folder) for what you said, or a ToolError. "rag portfolio" finds "rag-portfolio"."""
    def plain(text):
        return re.sub(r"[^a-z0-9]", "", text.lower())

    projects = listed_projects()
    for name, path in projects.items():
        if plain(name) == plain(spoken):
            problem = folder_problem(path)
            if problem:
                raise ToolError(f"Claude Code cannot work in {name}: {problem}.")
            return name, str(Path(path).resolve())
    raise ToolError(f"That project is not in the allowed list. Allowed: {', '.join(projects) or 'none yet'}.")


# ---------- the command ----------
def ignored_paths(path):
    """Every gitignored file or folder of the project, as patterns."""
    out = git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
    if out is None:
        raise ToolError("Git could not list the ignored files, so nothing was started.")
    found, folders = [], []
    for entry in sorted(e for e in out.split("\0") if e):
        if "__pycache__" in entry or entry.endswith(".pyc") or entry.startswith(tuple(folders)):
            continue
        safe = re.sub(r"[()\[\]{}*?,]", "?", entry)        # these would break the rule's syntax
        if entry.endswith("/"):
            folders.append(entry)
            found.append(f"./{safe}**")
        else:
            found.append(f"./{safe}")
    if len(found) > MAX_IGNORED:
        raise ToolError("That project has too many ignored files to protect them all, so nothing was started.")
    return found


def disallowed(path):
    rules = list(BLOCKED_TOOLS) + [f"Bash({command}:*)" for command in BLOCKED_COMMANDS] + list(BLOCKED_OPTIONS)
    for pattern in list(SECRET_PATHS) + ignored_paths(path):
        rules += [f"Read({pattern})", f"Edit({pattern})"]
    return rules


def claude_exe():
    found = shutil.which("claude")
    if not found or not found.lower().endswith(".exe"):          # a .cmd would go through a shell
        raise ToolError("Claude Code (claude.exe) was not found on this PC.")
    return found


def system_note(lang):
    language = "Malayalam" if lang == "ml-IN" else "English"
    return ("You are run by a voice assistant. Never commit, push, delete files, install packages or use the "
            "network, and do not read secrets. If something is refused, say so and do not work around it. "
            f"End your answer with one line starting 'SPOKEN: ' and at most two short sentences in {language} "
            "saying the result, with no code, file paths or symbols.")


def _values(args, flag):
    """The arguments after a flag, up to the next flag."""
    found = []
    for item in args[args.index(flag) + 1:]:
        if item.startswith("--"):
            break
        found.append(item)
    return found


def check_flags(args, access):
    """Raise ToolError unless the command holds every safety flag for this level."""
    problems = [flag for flag, value in REQUIRED
                if flag not in args
                or (value == "number" and not "".join(_values(args, flag)[:1]).isdigit())
                or (value not in (None, "number") and _values(args, flag)[:1] != [value])]
    if "--tools" not in args or _values(args, "--tools") != [",".join(TOOLS[access])]:
        problems.append("--tools")
    allowed = _values(args, "--allowedTools") if "--allowedTools" in args else []
    if allowed != ALLOWED[access]:
        problems.append("--allowedTools")
    blocked = set(_values(args, "--disallowedTools")) if "--disallowedTools" in args else set()
    needed = set(BLOCKED_TOOLS) | set(BLOCKED_OPTIONS) | {f"Bash({command}:*)" for command in BLOCKED_COMMANDS}
    needed |= {f"{tool}({pattern})" for tool in ("Read", "Edit") for pattern in SECRET_PATHS}
    if not needed <= blocked:
        problems.append("--disallowedTools")
    if any(flag in args for flag in ("--dangerously-skip-permissions", "--allow-dangerously-skip-permissions",
                                     "--add-dir", "--mcp-config", "--settings")):
        problems.append("a flag that widens access")
    if problems:
        raise ToolError(f"Nothing was started: the safety flags are not complete ({', '.join(problems)}).")


def build(path, access, lang="en-IN", model=None, exe=None):
    """The argument list. The task itself goes to claude on stdin, never on the command line."""
    assert access in ACCESS, access
    if access in DISABLED_LEVELS:
        raise ToolError(f"The {access} level is switched off: {DISABLED_LEVELS[access]}")
    args = [exe or claude_exe(), *SAFETY_FLAGS, "--model", model or config.CODE_MODEL,
            "--max-turns", str(config.CODE_MAX_TURNS), "--append-system-prompt", system_note(lang),
            "--tools", ",".join(TOOLS[access])]
    if ALLOWED[access]:
        args += ["--allowedTools", *ALLOWED[access]]
    args += ["--disallowedTools", *disallowed(path)]
    check_flags(args, access)
    if len(subprocess.list2cmdline(args)) > MAX_COMMAND_CHARS:
        raise ToolError("That project's protection rules are too long for Windows, so nothing was started.")
    return args


def child_env(path):
    """Your environment without DAS's keys and without any ANTHROPIC_* or CLAUDE* setting, so
    the job uses the login you made with Claude Code (your Pro plan), never an API key. The
    project's own .venv comes first on the PATH."""
    env = dict(os.environ)
    for name in dotenv_values(config.PROJECT_DIR / ".env"):
        env.pop(name, None)
    for name in list(env):
        if name.upper().startswith(("ANTHROPIC", "CLAUDE")) and name.upper() not in KEEP_ENV:
            env.pop(name)
    scripts = Path(path) / ".venv" / "Scripts"
    if scripts.is_dir():
        env["PATH"] = f"{scripts}{os.pathsep}{env.get('PATH', '')}"
    return env


# ---------- its answer ----------
def _clean_spoken(text):
    text = re.sub(r"(?:https?://|www\.)\S+", "a link", "".join(c for c in text if c.isprintable()))
    text = " ".join(re.sub(r"[`*_#>|]", " ", text).split())
    return text if len(text) <= SPOKEN_CHARS else text[:SPOKEN_CHARS].rsplit(" ", 1)[0] + "..."


def read_answer(stdout):
    """{"outcome": "done" / "turns" / "failed", "text", "spoken", "denied"} from the JSON."""
    try:
        data = json.loads(stdout)
        if isinstance(data, list):
            data = next(item for item in reversed(data) if item.get("type") == "result")
        subtype = str(data.get("subtype", ""))
        text = str(data.get("result") or "")
        denied = len(data.get("permission_denials") or [])
    except (ValueError, TypeError, AttributeError, StopIteration):
        return {"outcome": "failed", "text": "", "spoken": "", "denied": 0}
    outcome = ("turns" if subtype == "error_max_turns" else
               "failed" if data.get("is_error") or subtype.startswith("error") else "done")
    lines = re.findall(r"(?m)^\W*SPOKEN:\s*(.+)$", text)
    full = re.sub(r"(?m)^\W*SPOKEN:.*$", "", text).strip()
    spoken = lines[-1] if lines else next((line for line in full.split("\n") if line.strip()), "")
    return {"outcome": outcome, "text": full, "spoken": _clean_spoken(spoken), "denied": denied}

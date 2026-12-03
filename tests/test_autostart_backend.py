"""Start-at-login backend pieces: log file, startup checks, parent pipe, mic healing.
No real microphone, no real subprocess (the helper process is faked)."""

import io
import os
import queue
import time
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from backend import main as backend_main
from backend.audio import devices, record
from backend.errors import MIC_TEXT, friendly_message
from backend.observability import console_log


# ---------- logs/backend.log ----------
def test_log_lines_get_a_timestamp_and_go_to_the_file(tmp_path):
    stream = console_log.LogStream(tmp_path / "backend.log")
    print("[DAS] hello from the log", file=stream)
    stream.write("no newline yet")
    stream.close()
    lines = (tmp_path / "backend.log").read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("[DAS] hello from the log") and lines[0][:2] == "20"
    assert lines[1].endswith("no newline yet")


def test_log_rotates_and_stays_small(tmp_path):
    stream = console_log.LogStream(tmp_path / "backend.log", max_bytes=2000, backups=2)
    for number in range(400):
        stream.write(f"line {number} " + "x" * 40 + "\n")
    stream.close()
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["backend.log", "backend.log.1", "backend.log.2"]      # never a .3
    assert all(p.stat().st_size <= 2000 for p in tmp_path.iterdir())
    newest = (tmp_path / "backend.log").read_text(encoding="utf-8")
    assert "line 399" in newest                                            # the newest lines survive


def test_log_handles_malayalam_and_acts_like_a_console(tmp_path):
    stream = console_log.LogStream(tmp_path / "backend.log")
    stream.reconfigure(errors="replace")
    assert stream.isatty() is False
    stream.write("ശരി\n")
    stream.close()
    assert "ശരി" in (tmp_path / "backend.log").read_text(encoding="utf-8")


def test_install_redirects_print(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "stdout", sys.stdout)
    monkeypatch.setattr(sys, "stderr", sys.stderr)
    stream = console_log.install(tmp_path / "backend.log")
    try:
        print("to the file")
        print("error too", file=sys.stderr)
    finally:
        stream.close()
    text = (tmp_path / "backend.log").read_text(encoding="utf-8")
    assert "to the file" in text and "error too" in text


# ---------- start-up checks ----------
def test_preflight_ok_when_keys_exist(tmp_path):
    assert backend_main.preflight(tmp_path / ".env", lambda name: "key") == []


def test_preflight_names_a_missing_env_file_and_keys(tmp_path):
    problems = backend_main.preflight(tmp_path / ".env", lambda name: None)
    text = "; ".join(problems)
    assert "does not exist" in text and "GROQ_API_KEY" in text and "SARVAM_API_KEY" in text


def test_preflight_names_only_the_missing_key(tmp_path):
    (tmp_path / ".env").write_text("x=1", encoding="utf-8")
    problems = backend_main.preflight(tmp_path / ".env", lambda n: None if n == "SARVAM_API_KEY" else "k")
    assert problems == ["SARVAM_API_KEY is missing in .env"]


def test_exit_codes_are_the_ones_electron_expects():
    assert (backend_main.EXIT_PORT_IN_USE, backend_main.EXIT_CONFIG) == (3, 4)


def test_main_exits_with_the_config_code_when_a_key_is_missing(tmp_path):
    """The real program, in a clean folder with no keys, must exit 4 and say why."""
    project = Path(__file__).resolve().parent.parent
    env = {k: v for k, v in os.environ.items() if k not in ("GROQ_API_KEY", "SARVAM_API_KEY")}
    env["DAS_LOG_TO_FILE"] = ""
    code = ("import backend.config as c; c.get_key = lambda name: None; c.PROJECT_DIR = "
            f"__import__('pathlib').Path(r'{tmp_path}'); import backend.main as m; m.main()")
    result = subprocess.run([sys.executable, "-c", code], cwd=project, env=env, capture_output=True,
                            text=True, encoding="utf-8", timeout=60)
    assert result.returncode == backend_main.EXIT_CONFIG
    assert "Cannot start" in result.stdout and "GROQ_API_KEY" in result.stdout


def test_a_busy_port_is_its_own_error(tmp_path):
    from backend.ui_server import PortInUseError, UiServer
    first = UiServer(lambda i, ok: None, lambda: [], lambda: (0, 0), dev=False,
                     token_path=tmp_path / "a", port=0)
    first.start()
    try:
        second = UiServer(lambda i, ok: None, lambda: [], lambda: (0, 0), dev=False,
                          token_path=tmp_path / "b", port=first.port)
        with pytest.raises(PortInUseError):
            second.start()
    finally:
        first.stop()


def test_mic_errors_have_a_friendly_caption():
    assert friendly_message(record.MicError("x")) == MIC_TEXT


# ---------- the microphone heals itself ----------
class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class HealingMic(record.Microphone):
    """The real Microphone logic with the sound card replaced by a counter."""

    def __init__(self, clock, probe=lambda: "Mic A"):
        super().__init__(probe=probe, refresh=self._count_refresh, clock=clock)
        self.refreshes = 0
        self.opens = 0
        self.open_fails = False
        self.revive = True          # a freshly opened stream starts delivering audio
        self.reopened = []          # the reasons given for each reopen

    def _count_refresh(self):
        self.refreshes += 1

    def start(self):
        if self.open_fails:
            raise OSError("no microphone")
        self.opens += 1
        self._stream = object()

    def stop(self):
        self._stream = None

    def feed(self):
        self._frames.put(np.zeros(1280, dtype=np.int16))

    def reopen(self, reason):
        self.reopened.append(reason)
        ok = super().reopen(reason)
        if ok and self.revive:
            self.feed()             # the new stream hears something right away
        return ok


def test_a_long_gap_while_idle_means_the_laptop_slept_so_the_mic_reopens():
    clock = Clock()
    mic = HealingMic(clock)
    mic.start()
    mic.enter_idle()
    mic.feed()
    mic.read()
    assert mic.opens == 1
    clock.now += 3600                                   # an hour asleep
    mic.feed()
    mic.read()
    assert mic.opens == 2 and mic.refreshes == 1


def test_short_gaps_do_not_reopen():
    clock = Clock()
    mic = HealingMic(clock)
    mic.start()
    mic.enter_idle()
    for _ in range(5):
        mic.feed()
        clock.now += 0.08
        mic.read()
    assert mic.opens == 1 and mic.refreshes == 0


def test_a_gap_while_not_idle_is_ignored_for_example_a_long_reply():
    clock = Clock()
    mic = HealingMic(clock)
    mic.start()
    mic.feed()
    mic.read()
    clock.now += 600
    mic.feed()
    mic.read()
    assert mic.opens == 1                               # a turn can last a long time: no reopen


def test_a_silent_dead_stream_is_reopened_once_before_any_error():
    clock = Clock()
    mic = HealingMic(clock)
    mic.start()
    mic.enter_idle()
    frame = mic.read(timeout=0.01)
    assert len(frame) == 1280 and mic.reopened == ["no audio for a while"]


def test_still_silent_after_the_reopen_is_a_mic_error():
    mic = HealingMic(Clock())
    mic.revive = False
    mic.start()
    mic.enter_idle()
    with pytest.raises(record.MicError):
        mic.read(timeout=0.01)


def test_not_idle_silence_is_an_error_without_a_reopen():
    mic = HealingMic(Clock())
    mic.start()
    with pytest.raises(record.MicError):
        mic.read(timeout=0.01)
    assert mic.opens == 1 and mic.refreshes == 0        # no surprise reopen while DAS is speaking


def test_a_failed_reopen_does_not_raise_and_does_not_spam(capsys):
    clock = Clock()
    mic = HealingMic(clock)
    mic.start()
    mic.open_fails = True
    assert mic.reopen("test") is False and mic.reopen("test") is False
    printed = capsys.readouterr().out
    assert printed.count("Could not reopen the microphone") == 1     # the same line is not repeated


def test_changed_default_mic_reopens_only_when_idle():
    names = iter(["Mic A", "Mic A", "Headset B", "Headset B"])
    mic = HealingMic(Clock(), probe=lambda: next(names))
    mic.start()
    known = None
    for _ in range(2):
        known = mic._check_once(known)
    assert not mic._device_changed.is_set()             # same mic twice: nothing happened
    known = mic._check_once(known)                      # the headset was plugged in
    assert mic._device_changed.is_set() and known == "Headset B"
    mic.feed()
    mic.read()                                          # not idle (a turn): no reopen
    assert mic.opens == 1
    mic.enter_idle()
    mic.feed()
    mic.read()                                          # idle: reopen on the new mic
    assert mic.opens == 2 and mic.refreshes == 1 and not mic._device_changed.is_set()


def test_a_failed_probe_is_not_a_change():
    answers = iter(["Mic A", None, "Mic A"])
    mic = HealingMic(Clock(), probe=lambda: next(answers))
    known = None
    for _ in range(3):
        known = mic._check_once(known)
    assert not mic._device_changed.is_set() and known == "Mic A"


def test_restart_refreshes_the_device_list():
    mic = HealingMic(Clock())
    mic.start()
    mic.restart()
    assert mic.refreshes == 1 and mic.opens == 2


def test_the_watcher_thread_starts_once_and_can_be_stopped():
    probes = []
    mic = HealingMic(Clock(), probe=lambda: probes.append(1) or "Mic A")
    mic.watch_devices()
    first = mic._watcher
    mic.watch_devices()
    assert mic._watcher is first
    mic.stop_watching()
    first.join(timeout=5)
    assert not first.is_alive() and probes                # it asked at least once


# ---------- the helper that asks "which mic is the default?" ----------
def test_default_input_name_reads_the_helper_output(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs, command=command)
        return subprocess.CompletedProcess(command, 0, stdout="Microphone Array (Intel)\n".encode(), stderr=b"")

    monkeypatch.setattr(devices.subprocess, "run", fake_run)
    assert devices.default_input_name() == "Microphone Array (Intel)"
    assert seen["creationflags"] == devices.CREATE_NO_WINDOW         # no console window flashes
    assert "-I" in seen["command"]


def test_default_input_name_never_raises(monkeypatch):
    def boom(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 10)
    monkeypatch.setattr(devices.subprocess, "run", boom)
    assert devices.default_input_name() is None
    monkeypatch.setattr(devices.subprocess, "run", lambda c, **k: subprocess.CompletedProcess(c, 1, b"", b"x"))
    assert devices.default_input_name() is None


# ---------- microphone not ready at login ----------
def test_the_assistant_waits_for_a_mic_that_is_not_ready(monkeypatch):
    from backend import voice_loop
    monkeypatch.setattr(voice_loop, "MIC_RETRY_SECONDS", 0)
    assistant = voice_loop.Assistant()
    attempts = []

    class Mic:
        def _refresh(self):
            attempts.append("refresh")

        def start(self):
            attempts.append("start")
            if attempts.count("start") < 3:
                raise OSError("audio service not ready")

    assistant.mic = Mic()
    errors = []
    assistant.show_error = errors.append
    assistant.open_microphone_when_ready()
    assert attempts.count("start") == 3 and len(errors) == 2 and "refresh" in attempts


def test_log_stream_mirrors_to_the_pipe_and_survives_a_broken_pipe(tmp_path):
    mirror = io.StringIO()
    stream = console_log.LogStream(tmp_path / "backend.log", mirror=mirror)
    stream.write("[DAS] Cannot start: GROQ_API_KEY is missing in .env.\n")
    assert mirror.getvalue() == "[DAS] Cannot start: GROQ_API_KEY is missing in .env.\n"   # no timestamp

    class Broken:
        def write(self, text):
            raise BrokenPipeError()

        def flush(self):
            pass

    stream = console_log.LogStream(tmp_path / "b2.log", mirror=Broken())
    stream.write("still logged\n")                       # must not raise
    stream.write("and again\n")
    stream.close()
    assert "and again" in (tmp_path / "b2.log").read_text(encoding="utf-8")


def test_backend_stops_by_itself_when_the_app_that_started_it_goes_away():
    """The life line: Electron keeps stdin open. Closing it (Electron quit or crashed) must end
    the backend, so no DAS is ever left running with nobody to stop it."""
    project = Path(__file__).resolve().parent.parent
    code = "import time; from backend import main; main.watch_parent_pipe(); time.sleep(120)"
    child = subprocess.Popen([sys.executable, "-c", code], cwd=project, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        time.sleep(1.5)
        assert child.poll() is None                      # still running while the pipe is open
        child.stdin.close()                              # "Electron" goes away
        child.wait(timeout=15)
    finally:
        if child.poll() is None:
            child.kill()
        child.stdout.close()
        child.stderr.close()
    assert child.returncode is not None


def test_exiting_with_a_code_while_the_life_line_is_open_keeps_the_exit_code():
    """Regression: with the old buffered read, sys.exit(3) (port in use) while the watcher thread
    was waiting ended in a fatal Python error, so Electron saw a crash instead of exit code 3."""
    project = Path(__file__).resolve().parent.parent
    code = "import sys; from backend import main; main.watch_parent_pipe(); sys.exit(3)"
    child = subprocess.Popen([sys.executable, "-c", code], cwd=project, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        child.wait(timeout=20)
        error_text = child.stderr.read().decode("utf-8", errors="replace")
    finally:
        if child.poll() is None:
            child.kill()
        child.stdin.close()
        child.stdout.close()
        child.stderr.close()
    assert child.returncode == 3, error_text
    assert "Fatal Python error" not in error_text

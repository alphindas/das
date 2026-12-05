"""Run a short helper program with a timeout that really ends.

WHY not subprocess.run(capture_output=True, timeout=...): on Windows some programs are small
wrappers that start the real one (Git\\cmd\\git.exe, the .venv's python.exe). At the timeout only
the wrapper is killed; the real program keeps the output pipe open and run() waits for ever.
Here the output goes to temporary files, so there is nothing to wait on, and the whole process
tree is killed.
"""

import subprocess
import tempfile

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
KILL_SECONDS = 5


def run(args, timeout, env=None):
    """CompletedProcess with stdout and stderr as bytes. Raises subprocess.TimeoutExpired or
    OSError. The program gets no input."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                   env=env, creationflags=NO_WINDOW)
        try:
            process.wait(timeout=timeout)
        except BaseException:
            _kill_tree(process)
            raise
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(args, process.returncode, out.read(), err.read())


def _kill_tree(process):
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=KILL_SECONDS, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        pass
    process.kill()

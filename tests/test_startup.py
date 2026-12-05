"""Startup must never wait for ever on a program it starts."""

import subprocess
import sys
import time

import pytest

from backend import config, proc


def test_timeout_ends_even_when_a_grandchild_keeps_the_output_open():
    code = ("import subprocess, sys, time; "
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); time.sleep(60)")
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        proc.run([sys.executable, "-c", code], timeout=2)
    assert time.monotonic() - began < 15


def test_children_do_not_inherit_the_parent_watch_pipe():
    # The child names no stdin, like a library would. It must read end-of-input at once.
    code = ("import subprocess, sys; from backend import main; main.watch_parent_pipe(); "
            "subprocess.run([sys.executable, '-c', 'import sys; sys.stdin.read()'], timeout=20); "
            "print('child finished', flush=True)")
    parent = subprocess.Popen([sys.executable, "-c", code], cwd=config.PROJECT_DIR,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        assert b"child finished" in parent.stdout.readline()
    finally:
        parent.kill()
        parent.wait(timeout=10)

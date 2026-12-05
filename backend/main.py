"""Start DAS:  python -m backend.main

Also started by the Electron app, hidden, at Windows login (see ui/src/main/backend.js). Then:
- DAS_LOG_TO_FILE=1  : everything printed goes to logs/backend.log (small, rotating)
- DAS_PARENT_PIPE=1  : Electron keeps our stdin open. When it closes (Electron quit or died)
                       we shut down by ourselves, so no DAS is ever left running unseen.

Exit codes (Electron reads them to decide what to do):
  0  normal stop
  1  crash (Electron restarts us, with a back-off)
  3  the port is taken: another DAS is already running (Electron just uses that one)
  4  cannot start: .env or an API key is missing (restarting would not help)
"""

import os
import sys
import threading
import time
import traceback
import _thread

EXIT_PORT_IN_USE = 3
EXIT_CONFIG = 4
REQUIRED_KEYS = ("GROQ_API_KEY", "SARVAM_API_KEY")
FORCE_EXIT_SECONDS = 8       # after asking to stop, leave anyway if cleanup hangs


def preflight(env_file, get_key):
    """Problems that would stop DAS from working, as plain sentences (empty list = fine).
    env_file: path of the .env file. get_key(name): the key's value or None."""
    missing = [name for name in REQUIRED_KEYS if not get_key(name)]
    if not missing:
        return []
    problems = []
    if not env_file.exists():
        problems.append(f"the file {env_file} does not exist (copy .env.example to .env)")
    problems += [f"{name} is missing in .env" for name in missing]
    return problems


def watch_parent_pipe():
    """Electron keeps our stdin open and never writes to it. End of input = Electron is gone.

    The pipe is first moved off stdin, and stdin becomes NUL. A program we start would otherwise
    inherit the pipe we are blocked reading, and can hang on it (git did: DAS never got ready)."""
    pipe = os.dup(sys.stdin.fileno())               # a private copy that children do not inherit
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, sys.stdin.fileno())
    os.close(nul)

    def wait():
        # A raw os.read, NOT sys.stdin.buffer.read(): a thread blocked inside the buffered reader
        # holds its lock, and Python then dies with a fatal error when the program exits while
        # that thread still waits (it turned "port in use, exit 3" into a crash).
        try:
            while os.read(pipe, 4096):
                pass
        except Exception:
            pass
        print("[DAS] The app that started me has closed; stopping.")
        _thread.interrupt_main()                    # same as Ctrl+C: the normal clean shutdown
        time.sleep(FORCE_EXIT_SECONDS)
        os._exit(0)                                 # cleanup hung: never leave an orphan
    threading.Thread(target=wait, name="parent-watch", daemon=True).start()


def main():
    try:
        from backend import config
    except SystemExit as e:                       # for example a wrong DAS_TIMEZONE
        print(f"[DAS] Cannot start: {e.code}")
        sys.exit(EXIT_CONFIG)
    # A console that cannot show Malayalam must not crash a turn: print "?" instead.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    if config.LOG_TO_FILE:
        from backend.observability import console_log
        console_log.install(config.BACKEND_LOG)
    print(f"[DAS] Starting (process {os.getpid()}).")
    from backend import net                       # before any network client is made
    if net.install(config.PREFER_IPV4):
        print("[DAS] network: preferring IPv4")

    problems = preflight(config.PROJECT_DIR / ".env", config.get_key)
    if problems:
        print("[DAS] Cannot start: " + "; ".join(problems) + ".")
        sys.exit(EXIT_CONFIG)

    from backend.dashboard import Dashboard
    from backend.ui_server import PortInUseError, UiServer
    from backend.voice_loop import Assistant

    if os.getenv("DAS_PARENT_PIPE") == "1":
        watch_parent_pipe()

    assistant = Assistant()
    if os.getenv("DAS_LLM_MODEL"):
        print("[DAS] Note: DAS_LLM_MODEL is no longer used. The router picks the model "
              "(DAS_MODEL_SMALL / DAS_MODEL_BIG in .env).")
    dashboard = Dashboard(assistant, client_count=lambda: ui.client_count())
    assistant.dashboard = dashboard
    report = assistant.startup
    report.begin("core")
    ui = UiServer(
        on_approve=assistant.gate.resolve,
        waiting_approvals=assistant.gate.waiting,
        get_levels=assistant.levels,
        get_notice=assistant.notices,
        get_usage=assistant.usage_message,
        on_alert_action=assistant.alert_action,
        get_alerts=assistant.alert_messages,
        on_text=assistant.typed_input,
        on_choose=assistant.gate.choose,
        on_wifi_on=assistant.wifi_on_from_tray,
        on_conversation_end=assistant.close_conversation,
        on_conversation_setting=assistant.set_conversation,
        get_memory=assistant.memory_message,
        on_memory_forget_all=assistant.forget_everything,
        get_dashboard=dashboard.snapshot,
        get_startup=report.message,
    )
    assistant.attach_ui(ui)
    ui.on_client_change = lambda count: print(f"[DAS] UI connections: {count}")

    # Start the UI server first: a busy port should stop us before the slow model loading.
    try:
        ui.start()
    except PortInUseError as e:
        print(f"[DAS] Cannot start: {e}")
        sys.exit(EXIT_PORT_IN_USE)
    except RuntimeError as e:
        print(f"[DAS] {e}")
        sys.exit(1)
    try:
        report.ok("core")
        print(f"[DAS] UI server on ws://{config.WS_HOST}:{config.WS_PORT}/ws"
              f"{' (dev mode: Vite origin allowed)' if config.DEV else ''}")
        notice = assistant.notices()
        if notice:
            print(f"[DAS] {notice}")
        dashboard.start()
        assistant.run()
    finally:
        dashboard.stop()
        ui.stop()      # also deletes the token file


def run():
    try:
        main()
    except SystemExit:
        raise
    except KeyboardInterrupt:
        # Ctrl+C, or the app closed while DAS was still starting: a normal stop, no traceback.
        print("[DAS] Stopped.")
    except Exception:
        traceback.print_exc()      # into logs/backend.log when hidden
        sys.exit(1)


if __name__ == "__main__":
    run()

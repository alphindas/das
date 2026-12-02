"""Start DAS:  python -m backend.main"""

import sys

from backend import config
from backend.tools import google_auth
from backend.ui_server import UiServer
from backend.voice_loop import Assistant


def main():
    # A console that cannot show Malayalam must not crash a turn: print "?" instead.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    assistant = Assistant()
    ui = UiServer(
        on_approve=assistant.gate.resolve,
        waiting_approvals=assistant.gate.waiting,
        get_levels=assistant.levels,
        get_notice=google_auth.login_notice,
    )
    assistant.attach_ui(ui)
    ui.on_client_change = lambda count: print(f"[DAS] UI connections: {count}")

    # Start the UI server first: a busy port should stop us before the slow model loading.
    try:
        ui.start()
    except RuntimeError as e:
        print(f"[DAS] {e}")
        sys.exit(1)
    print(f"[DAS] UI server on ws://{config.WS_HOST}:{config.WS_PORT}/ws"
          f"{' (dev mode: Vite origin allowed)' if config.DEV else ''}")

    notice = google_auth.login_notice()
    if notice:
        print(f"[DAS] {notice}")

    try:
        assistant.run()
    finally:
        ui.stop()      # also deletes the token file


if __name__ == "__main__":
    main()

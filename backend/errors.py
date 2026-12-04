"""Turn an exception into (1) a friendly sentence for the UI and (2) a full line for the console.

The UI must never show raw API errors: they can contain organisation ids, account details,
limits and request ids. Those go to the console only (and only the error type if the turn
used mail or calendar).
"""

RATE_LIMIT_TEXT = "I've hit today's usage limit, try again later."
BUSY_TEXT = "I'm being rate limited right now. Try again in a minute."
KEY_TEXT = "One of my API keys was rejected. Details are in the console."
OFFLINE_TEXT = "I can't reach the internet right now."
MIC_TEXT = "I can't use the microphone. Check that it is connected."
GENERIC_TEXT = "Something went wrong. Details are in the console."


def _status(error):
    """The HTTP status of an API / requests error, or None."""
    status = getattr(error, "status_code", None)
    if status is None:
        status = getattr(getattr(error, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def friendly_message(error):
    status = _status(error)
    name = type(error).__name__
    if status == 429 or name == "RateLimitError":
        return RATE_LIMIT_TEXT
    if status in (401, 403) or name in ("AuthenticationError", "PermissionDeniedError"):
        return KEY_TEXT
    if name in ("PortAudioError", "MicError"):
        return MIC_TEXT
    if name in ("APIConnectionError", "APITimeoutError", "ConnectionError", "Timeout",
                "ConnectTimeout", "ReadTimeout", "TimeoutError", "ConnectionResetError"):
        return OFFLINE_TEXT
    return GENERIC_TEXT


def console_line(error, private=False):
    """Everything useful for debugging. For a mail/calendar turn only the error type, so a
    message that quotes the request can never put private text on the console."""
    if private:
        return f"{type(error).__name__} (details hidden: private turn, mail/calendar/notes)"
    if "failed_generation" in str(error):     # Groq quotes the refused tool call, maybe a note or a mail
        return f"{type(error).__name__} (details hidden: a refused tool call)"
    return f"{type(error).__name__}: {error}"[:600]

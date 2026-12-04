"""Does a message look like it carries a security code (OTP, verification code, PIN)?

Such text is never read aloud and never given to the LLM. Plain patterns: it leans towards
NOT reading. A bank email that says "never share your OTP" next to a phone number may be
refused although it holds no code; that is the safe mistake.

Rule: a "code phrase" and something that looks like a code must both be there, either
  - the phrase is in the subject, and a code is anywhere in the message, or
  - they are within NEAR_CHARS characters of each other in the text.
"""

import re

NEAR_CHARS = 150

_PHRASE = re.compile(
    r"\botp\b|\bone[- ]time\s+(?:password|pass\s?code|code|pin)\b|"
    r"\b(?:verification|security|login|log-in|sign[- ]in|authentication|access|confirmation)\s+code\b|"
    r"\bpasscode\b|\btwo[- ]factor\b|\b2fa\b|\b(?:your|the)\s+(?:code|pin)\s*(?:is\b|:)|\bcode\s+is\b|"
    r"\b(?:do\s*not|don['’]t|never)\s+share\b|ഒടിപി|ഒ\.ടി\.പി|വെരിഫിക്കേഷൻ കോഡ്|പങ്കിടരുത്|പങ്കുവെക്കരുത്",
    re.IGNORECASE)

# 4-8 digits, "123 456" / "123-456", "G-123456", spaced digits "4 8 2 9", or capitals mixed
# with digits ("A7X9K2", "A7X9-K2Q4"). Not part of an amount (4,500 or 4.50) or of a path.
_CODE = re.compile(
    r"(?<![\w/,.])(?:\d{4,8}|\d{3}[ -]\d{3}|(?:\d ){3,7}\d)(?![\w/]|[.,]\d)|"
    r"\b(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9-]{6,12}\b")


def looks_like_security_code(subject, text=""):
    subject, text = subject or "", text or ""
    if _PHRASE.search(subject) and (_CODE.search(subject) or _CODE.search(text)):
        return True
    whole = f"{subject}\n{text}"
    codes = [found.span() for found in _CODE.finditer(whole)]
    return any(start - NEAR_CHARS <= code_end and code_start <= end + NEAR_CHARS
               for start, end in (found.span() for found in _PHRASE.finditer(whole))
               for code_start, code_end in codes)

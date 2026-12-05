"""Things DAS never stores: passwords, PINs, security codes, card numbers and ID numbers.

Plain patterns, checked in code BEFORE anything is saved or turned into search numbers. It
leans towards refusing: a phone number or a long account number is refused too (phone numbers
belong in secrets/contacts.json).

NOT CAUGHT: a number that speech-to-text wrote out in words ("four five six ...").
"""

import re
import unicodedata

from backend.safety.otp import looks_like_security_code

# Nine or more digits, also when split by spaces, dashes, dots, slashes or ", " (card, Aadhaar,
# account, phone). "1,00,00,000" (an amount) has no space after its commas, so it passes.
_LONG_NUMBER = re.compile(r"\d(?:(?:[ \-./–—]|, ){0,2}\d){8,}")

# A date next to a time or another date is not a long number.
_DATE = re.compile(r"\b(?:19|20)\d\d-\d\d-\d\d\b|\b\d{1,2}[-/.]\d{1,2}[-/.](?:19|20)\d\d\b")

_IDS = (
    re.compile(r"\b[a-z]{5}\s?\d{4}\s?[a-z]\b", re.IGNORECASE),           # PAN
    re.compile(r"\b[a-z]\d{7}\b", re.IGNORECASE),                         # passport
    re.compile(r"\b[A-Z][ -]\d{7}\b"),
    re.compile(r"\b[a-z]{3}\d{7}\b", re.IGNORECASE),                      # voter ID
    re.compile(r"\b[A-Z]{3} \d{7}\b"),
    re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"),                              # bank branch (IFSC) code
)

# "pin code" in India is the postal code, so it is left alone.
_SECRET_WORD = (r"(?:\bpass[- ]?(?:word|code|phrase)s?\b|\bcvv\b|\bcvc\b|\botp\b|\bm-?pin\b|"
                r"\bpin\b(?!\s?code)|പാസ്‌?വേ[ർ]?ഡ്|പാസ്സ്‌?വേ[ർ]?ഡ്|പിൻ(?! ?കോഡ്)(?![ഀ-ൿ])|ഒടിപി)")
_ANY_SECRET_WORD = re.compile(_SECRET_WORD, re.IGNORECASE)
# The word together with something that looks like its value.
_SECRET_WITH_VALUE = re.compile(
    rf"{_SECRET_WORD}(?:.{{0,40}}?(?:\bis\b|\bare\b|\bwas\b|[:=]|ആണ)|.{{0,40}}?\d{{3}})|"
    rf"\b(?:is|are)\s+(?:my|the)\s+(?:\w+\s+)?{_SECRET_WORD}|"
    rf"\d{{3}}.{{0,40}}?{_SECRET_WORD}", re.IGNORECASE | re.DOTALL)

REFUSAL = {"en-IN": "I don't keep passwords, PINs, ID or card numbers, or security codes.",
           "ml-IN": "പാസ്‌വേഡ്, പിൻ, ഐഡി അല്ലെങ്കിൽ കാർഡ് നമ്പർ, സെക്യൂരിറ്റി കോഡ് എന്നിവ ഞാൻ സൂക്ഷിക്കാറില്ല."}


def _plain_digits(text):
    """Malayalam (and other) digits become 0-9."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not "0" <= c <= "9" else c
                   for c in text or "")


def is_sensitive(text, strict=True):
    """strict: even naming a password or PIN is enough (used for what would be STORED).
    Not strict: there must be something that looks like the secret itself (used to stop a
    request before it reaches the model: "remind me to change my password" must still work)."""
    text = _plain_digits(text)
    if _LONG_NUMBER.search(_DATE.sub(" date ", text)) or any(pattern.search(text) for pattern in _IDS):
        return True
    if looks_like_security_code("", text):
        return True
    return bool((_ANY_SECRET_WORD if strict else _SECRET_WITH_VALUE).search(text))

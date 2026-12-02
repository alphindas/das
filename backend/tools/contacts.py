"""secrets/contacts.json: the ONLY place DAS takes an email address or a phone number from
when you say a name. The model, web pages and emails can never supply a number.

Each entry is either the old form, a plain email string, or an object:
    {"priya": "priya@example.com",
     "rahul": {"email": "rahul@example.com", "phone": "+919876543210"}}
Phone numbers must be in international format (+ country code). Bad entries are skipped.
"""

import json
import re

from backend import config

_EMAIL = re.compile(r"^[^\s@<>,;\"']+@[^\s@<>,;\"']+\.[^\s@<>,;\"']+$")
_PHONE = re.compile(r"^\+[1-9]\d{7,14}$")


def clean_phone(text):
    """'+91 98765-43210' -> '+919876543210', or None if it is not international format."""
    candidate = re.sub(r"[ \-().]", "", text.strip())
    return candidate if _PHONE.match(candidate) else None


def load_contacts():
    """{name (lower case): {"email": str or None, "phone": str or None}}. A missing or broken
    file gives no contacts."""
    try:
        data = json.loads(config.CONTACTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    contacts = {}
    for name, entry in data.items():
        if isinstance(entry, str):
            entry = {"email": entry}
        if not isinstance(entry, dict):
            continue
        email = entry.get("email")
        phone = entry.get("phone")
        email = email.strip() if isinstance(email, str) and _EMAIL.match(email.strip()) else None
        phone = clean_phone(phone) if isinstance(phone, str) else None
        if email or phone:
            contacts[str(name).casefold().strip()] = {"email": email, "phone": phone}
    return contacts

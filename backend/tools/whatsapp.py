"""WhatsApp Web, official links only: a chat link that opens a DRAFT.

whatsapp_draft opens https://web.whatsapp.com/send?phone=<number>&text=<text> in the browser.
WhatsApp Web opens that chat with the text typed in. DAS never presses Send: the user does.
The desktop app is not used at all (its "whatsapp:" link is unreliable on this PC), and wa.me
is not used (it pops up "open the desktop app?"). There is no official API for personal
accounts, and unofficial automation breaks WhatsApp's terms (see docs/DECISIONS.md).

The phone number comes ONLY from secrets/contacts.json. The model gives a contact NAME;
a number in the arguments, on a web page or in an email is never used.
"""

import re
from urllib.parse import quote

from backend.tools.base import Tool, ToolError
from backend.tools.contacts import load_contacts
from backend.tools.pc import launch_in_browser

MAX_TEXT_CHARS = 1000        # a link this long still works in every browser
_LOOKS_LIKE_NUMBER = re.compile(r"\d{5,}")


def prepare_draft(args):
    """Runs before any question. Finds the number in contacts.json or raises ToolError."""
    name = args["contact"].strip()
    text = args["text"].strip()
    if not text:
        raise ToolError("The message is empty.")
    if _LOOKS_LIKE_NUMBER.search(name) or name.startswith("+"):
        raise ToolError("Give a contact NAME. Phone numbers are only taken from the user's saved contacts.")
    entry = load_contacts().get(name.casefold())
    if entry is None:
        raise ToolError("There is no contact with that name. The user can add it to secrets/contacts.json.")
    if not entry["phone"]:
        raise ToolError("That contact has no phone number saved. The user can add a \"phone\" "
                        "(like +919876543210) in secrets/contacts.json.")
    return {"contact": name, "phone": entry["phone"], "text": text}


def whatsapp_draft(contact, phone, text):
    # The number is digits only (it came from contacts.json and was checked there). The text is
    # URL-encoded, so nothing in it can add a parameter or change the address.
    url = f"https://web.whatsapp.com/send?phone={phone.lstrip('+')}&text={quote(text, safe='')}"
    launch_in_browser(url)        # raises ToolError if the browser could not be started
    return (f"WhatsApp Web was opened in the browser with a draft for {contact}. NOTHING was sent: "
            "the user must press Send there. Do not say the message was sent.")


TOOLS = [
    Tool(
        name="whatsapp_draft", group="whatsapp", risk="local", icon="browser", func=whatsapp_draft,
        private=True,
        description=("Open WhatsApp with a message already typed for one of the user's saved contacts. "
                     "It only prepares a DRAFT: the user taps Send themselves, so never say it was sent. "
                     "contact is the contact's name (never a number). Write the text yourself, in the "
                     "user's voice and language."),
        parameters={"type": "object", "properties": {
            "contact": {"type": "string", "maxLength": 80},
            "text": {"type": "string", "maxLength": MAX_TEXT_CHARS}}, "required": ["contact", "text"]},
        prepare=prepare_draft,
        describe=lambda a: f"open a WhatsApp draft to {a['contact']} ({a['phone']}), {len(a['text'].split())} words",
        details=lambda a: f"To: {a['contact']} ({a['phone']})\n\n{a['text']}",
    ),
]

"""Turning an email's text into something worth hearing, in pieces.

Code does this, not the LLM: DAS reads the mail's own words, so nothing in the mail can
steer the model. What is left out: quoted earlier mails, the signature, long legal and
"unsubscribe" footers, and web addresses (said as "a link").
"""

import re

from backend import config
from backend.brain.sentences import SentenceSplitter

MAX_SENTENCE_CHARS = 400      # a longer "sentence" is cut, so speech starts soon

# The first line of an earlier mail quoted below this one: everything from here is dropped.
_QUOTE_START = re.compile(
    r"^\s*(?:-{2,}\s*(?:original|forwarded) message\s*-{2,}|_{10,}\s*$|on\s.{0,200}\swrote:\s*$)",
    re.IGNORECASE)
_OUTLOOK_HEADER = re.compile(r"^\s*(?:sent|date)\s*:", re.IGNORECASE)
_FOOTER = re.compile(
    r"^\W*unsubscribe\b|\b(?:to unsubscribe|unsubscribe here|unsubscribe from (?:these|this))\b|"
    r"confidentiality notice|^\s*disclaimer\b|this (?:e-?mail|message).{0,60}(?:confidential|intended "
    r"(?:only|solely))|you(?:'re| are)? receiv(?:ed|ing) this (?:e-?mail|message) because",
    re.IGNORECASE)
_DROP_LINE = re.compile(
    r"^\s*(?:>.*|sent from my .*|get outlook for .*|view (?:this (?:e-?mail )?)?in (?:your )?browser.*|"
    r"[\s\-=_*~#|•·]{3,})$", re.IGNORECASE)
_IMAGE = re.compile(r"\[(?:image|cid):[^\]]*\]", re.IGNORECASE)
_LINK = re.compile(r"<?\b(?:https?://|www\.|mailto:)[^\s>]+>?", re.IGNORECASE)


def _starts_quote(lines, i):
    line = lines[i]
    if _QUOTE_START.match(line):
        return True
    following = lines[i + 1] if i + 1 < len(lines) else ""
    # "On Tue, 3 Dec 2026 at 10:00, Priya <p@x.com>" / "wrote:" on two lines
    if re.match(r"^\s*on\s", line, re.IGNORECASE) and following.rstrip().endswith("wrote:"):
        return True
    # Outlook: "From: ..." followed by "Sent: ..."
    return bool(re.match(r"^\s*from\s*:", line, re.IGNORECASE) and _OUTLOOK_HEADER.match(following))


def text_to_read(body):
    """The words of this mail only, as paragraphs joined into one spoken text."""
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    kept = []
    for i, line in enumerate(lines):
        has_text = any(k.strip() for k in kept)
        if has_text and (_starts_quote(lines, i) or line.rstrip() == "--" or _FOOTER.search(line)):
            break
        if _DROP_LINE.match(line) or _FOOTER.search(line):
            continue
        line = _LINK.sub("a link", _IMAGE.sub("", line))
        kept.append(" ".join(line.split()))
    paragraphs = [" ".join(block.split()) for block in re.split(r"\n\s*\n", "\n".join(kept))]
    # A paragraph without punctuation ("Hi Alphin") still needs a pause after it.
    return " ".join(p if p[-1] in ".!?:,।" else p + "." for p in paragraphs if p)


def _sentences(text):
    splitter = SentenceSplitter()
    found = splitter.feed(text + " ")
    rest = splitter.flush()
    for sentence in found + ([rest] if rest else []):
        while len(sentence) > MAX_SENTENCE_CHARS:
            cut = sentence.rfind(" ", 0, MAX_SENTENCE_CHARS)
            cut = cut if cut > 0 else MAX_SENTENCE_CHARS
            yield sentence[:cut].strip()
            sentence = sentence[cut:].strip()
        if sentence:
            yield sentence


def parts_to_read(intro, body, limit=None):
    """A list of parts, each a list of sentences of at most `limit` characters in all.
    DAS reads one part, then asks whether to go on."""
    limit = limit or config.MAIL_ALOUD_CHARS
    parts, size = [[]], 0
    for sentence in _sentences(f"{intro} {text_to_read(body) or 'It has no readable text.'}"):
        if parts[-1] and size + len(sentence) > limit:
            parts.append([])
            size = 0
        parts[-1].append(sentence)
        size += len(sentence) + 1
    return parts

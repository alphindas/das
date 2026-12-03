"""Cut the LLM's streaming text into whole sentences, so each can go to TTS early."""

import re

# A sentence ends at . ! ? or the Hindi/Malayalam-style "।", but only when whitespace
# follows. That keeps "3.5" and "example.com" in one piece.
_END = re.compile(r"[.!?।]+[\"')\]]*(?=\s)")
_ABBREVIATIONS = ("mr", "mrs", "ms", "dr", "st", "vs", "etc", "e.g", "i.e", "no")
MIN_CHARS = 4   # "Ok." is fine as a sentence, a lone "." is not


def clean_for_speech(text):
    """Remove markdown marks that a voice should not read out."""
    return re.sub(r"[*_#`]+", "", text).strip()


def _ends_with_abbreviation(text):
    words = text.split()
    last_word = words[-1].rstrip(".").lower() if words else ""
    return text.endswith(".") and last_word in _ABBREVIATIONS


class SentenceSplitter:
    def __init__(self):
        self.buffer = ""

    def feed(self, delta):
        """Add new text. Returns a list of sentences that are now complete."""
        self.buffer += delta
        sentences = []
        start = 0
        for match in _END.finditer(self.buffer):
            candidate = self.buffer[start:match.end()].strip()
            if len(candidate) < MIN_CHARS or _ends_with_abbreviation(candidate):
                continue    # keep growing: this was not a real end
            sentences.append(candidate)
            start = match.end()
        self.buffer = self.buffer[start:]
        return [s for s in (clean_for_speech(s) for s in sentences) if s]

    def flush(self):
        """The stream is over. Returns the unfinished rest, or None."""
        rest = clean_for_speech(self.buffer)
        self.buffer = ""
        return rest or None


class ThinkFilter:
    """Removes <think>...</think> from a stream, even when a tag is split between pieces.
    Some models (Qwen) can write their private thinking into the answer. It must never be
    spoken, shown or stored. An unclosed block hides everything after it."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self._held = ""           # the end of the text, which might be the start of a tag
        self._thinking = False

    def feed(self, piece):
        """Returns the part of the text that is safe to use now."""
        text, visible = self._held + piece, []
        while True:
            tag = self.CLOSE if self._thinking else self.OPEN
            at = text.find(tag)
            if at < 0:
                break
            if not self._thinking:
                visible.append(text[:at])
            text, self._thinking = text[at + len(tag):], not self._thinking
        keep = next((n for n in range(len(tag) - 1, 0, -1) if text.endswith(tag[:n])), 0)
        if not self._thinking:
            visible.append(text[:len(text) - keep])
        self._held = text[len(text) - keep:]
        return "".join(visible)

    def flush(self):
        held, self._held = self._held, ""
        return "" if self._thinking else held

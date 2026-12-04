"""Malayalam words written in English letters.

Asked "What does നന്ദി mean?", speech-to-text wrote "Nandi" and the model answered about Sanskrit
and Tamil, even with a rule about this in the system prompt. So when you ask what a word means, a
line goes next to your question. For the common words below it gives the answer outright; for any
other word it says to think of Malayalam first.
"""

import re

# spellings -> (Malayalam, meaning). Add words here as they turn up.
WORDS = {
    ("nandi", "nandhi", "nanni"): ("നന്ദി", "thank you"),
    ("sheri", "shari", "seri"): ("ശരി", "okay, all right, correct"),
    ("venda",): ("വേണ്ട", "no need, I don't want it"),
    ("venam",): ("വേണം", "I want it, it is needed"),
    ("kollam",): ("കൊള്ളാം", "nice, good"),
    ("illa",): ("ഇല്ല", "no, not there"),
    ("athe",): ("അതെ", "yes"),
    ("entha", "enthaa"): ("എന്താ", "what"),
    ("evide", "evde"): ("എവിടെ", "where"),
    ("mathi",): ("മതി", "enough"),
    ("adipoli",): ("അടിപൊളി", "great, awesome"),
    ("sugamano", "sukhamano"): ("സുഖമാണോ", "are you doing well?"),
    ("pinne",): ("പിന്നെ", "then, later"),
    ("vegam",): ("വേഗം", "quickly"),
}

# One English spelling, a second Malayalam word: both are said.
SECOND_WORDS = {
    "kollam": ("കൊല്ലം", "Kollam, a city in Kerala (the same word also means a year)"),
}

_ASKS = re.compile(
    r"\bwhat does (?:the word )?(.{1,40}?) mean\b|\bwhat(?:'s| is) (?:the )?meaning of (?:the word )?"
    r"(.{1,40}?)(?: in \w+)?[?.!]*$", re.IGNORECASE)
_NOT_WORDS = {"that", "this", "it", "he", "she", "they", "you"}


def asked_word(text):
    """The English-letter word (or up to three) whose meaning is asked, or None."""
    found = _ASKS.search((text or "").replace("’", "'").strip())
    if not found:
        return None
    word = (found.group(1) or found.group(2)).strip(" \"'“”‘.,?!").lower()
    if not re.fullmatch(r"[a-z]+(?: [a-z]+){0,2}", word) or word in _NOT_WORDS:
        return None
    return word


def meaning_note(text):
    """The line for the note next to your question, or ""."""
    word = asked_word(text)
    if word is None:
        return ""
    for spellings, (malayalam, meaning) in WORDS.items():
        if word in spellings:
            if word in SECOND_WORDS:
                other, other_meaning = SECOND_WORDS[word]
                return (f'"{word}" in English letters can be two Malayalam words. {malayalam} means: '
                        f"{meaning}. {other} is {other_meaning}. Say both, {malayalam} first. Answer "
                        "in English; only the words themselves are in Malayalam script.")
            return (f'"{word}" here is the Malayalam word {malayalam} written in English letters. It '
                    f"means: {meaning}. Give that meaning first. Answer in English; only the word "
                    "itself is in Malayalam script.")
    return (f'"{word}" may be a Malayalam word written in English letters. If it is one, give its '
            "Malayalam meaning first, with the word in Malayalam script, and answer in English. Only "
            "if it is not Malayalam, explain it as the English or other word it is.")

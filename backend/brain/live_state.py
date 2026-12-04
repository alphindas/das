"""Questions about how things are NOW: the time, to-dos and notes, reminders and alarms, the
weather, the battery, exchange rates. Also questions about what a word means: not "now", but an
earlier wrong answer must not be copied either.

The model copied its own earlier answers to these ("It's 9:07 AM" a minute later; the to-do
list without reading it). History has no tool calls, so an old answer looks like something
that can simply be said again. So when you ask such a question:
  1. the earlier exchanges about that topic are NOT sent to the model (without_old_answers)
  2. a line next to your question says to use the time given, or to call the tool (lookup_note)

Plain word lists, like backend/brain/router.py. Malayalam is matched anywhere in the text,
because endings are glued to the word.
"""

import re

from backend.brain.meanings import asked_word

_CUR = r"(?:dirhams?|dollars?|rupees?|riyals?|pounds?|euros?|dinars?|aed|usd|inr|sar)"
_KIND = r"(?:indian |us |uae |saudi |british )?"
# "100 dirhams in rupees", "how many rupees is 100 dirhams". Not "give 500 rupees to Amma", and
# not "convert that to rupees", which needs the history.
_MONEY = (rf"\d[\d,.]*[a-z ]{{0,20}}\b{_CUR}\b[a-z ]{{0,12}}\b(?:in|to|into) {_KIND}{_CUR}\b|"
          rf"\bhow (?:much|many) {_KIND}{_CUR} (?:is|are|for|in) (?:a |one )?\d|\bexchange rate\b")

# topic -> (English pattern, Malayalam stems): the text is ABOUT this topic
_ABOUT = {
    "time": (r"\bwhat(?:'s| is)? (?:the )?(?:time|date|day)\b"
             r"(?!(?: is| does| will)? (?:my|the)\b)|\btime is it\b|\btime now\b|"
             r"\bcurrent (?:time|date)\b|\btoday'?s date\b|\btell me the (?:time|date)\b|"
             r"\bit'?s \d{1,2}:\d\d\b",
             ("സമയം എത്ര", "സമയം എന്ത", "എത്ര മണി ആയ", "എത്ര മണിയായ", "തീയതി", "ഏത് ദിവസം")),
    "notes": (r"\bto-?dos?\b|\bto dos\b|\b(?:my|the) to do\b|\bnotes?\b",
              ("ടുഡ", "ടു ഡ", "ടു-ഡ", "കുറിപ്പ", "നോട്ട്")),
    "reminders": (r"\breminders?\b|\balarms?\b|\btimers?\b",
                  ("അലാറ", "ടൈമർ", "ഓർമ്മപ്പെടുത്ത", "റിമൈൻഡ")),
    "weather": (r"\bweather\b|\brain(?:ing|y)?\b|\btemperature\b|\bforecast\b|\bumbrella\b|"
                r"\bhumid(?:ity)?\b|\bsunny\b|\bcloudy\b",
                ("കാലാവസ്ഥ", "മഴ", "താപനില", "ചൂട്")),
    "battery": (r"\bbattery\b|\bcharging\b", ("ബാറ്ററി", "ചാർജ്")),
    "money": (_MONEY, ("എത്ര രൂപ", "എത്ര ദിർഹം", "എത്ര ഡോളർ", "വിനിമയ നിരക്ക്")),
    "settings": (r"\bis (?:the )?(?:wi-?fi|bluetooth|dark mode) (?:on|off)\b|"
                 r"\b(?:wi-?fi|bluetooth|brightness|dark mode) status\b|\bwhat(?:'s| is) (?:the )?brightness\b",
                 ("വൈഫൈ ഓൺ ആണോ", "ബ്ലൂടൂത്ത് ഓൺ ആണോ")),
    "screen": (r"\bsummari[sz]e (?:this|the (?:page|screen|article|window))\b|\b(?:on|read) (?:my|the) screen\b",
               ("സ്ക്രീനിൽ",)),
}

# "Add milk to my to-dos" is about notes but asks nothing: for these two topics there must
# also be a word that asks. (Any mention of time, weather or battery is a question.)
_NEEDS_ASKING = ("notes", "reminders")
_ASKING_ENGLISH = (r"\b(?:what|what's|which|any|show|list|read|tell|do i have|how many|how much|"
                   r"how long|check|when|is there|are there|left)\b|"
                   r"^(?:my )?(?:to-?dos|notes|reminders|alarms|timers)\W*$")
_ASKING_MALAYALAM = ("എന്ത", "ഏത", "എത്ര", "ഉണ്ടോ", "വായിക്ക", "കാണിക്ക", "പറയ", "എപ്പോ")

_TOOLS = {"notes": "list_notes", "reminders": "list_reminders", "weather": "weather",
          "battery": "system_info", "money": "convert", "settings": "windows_setting",
          "screen": "read_screen"}


def _plain(text):
    """Lower case, with the curly apostrophe and the special hyphens models write made plain."""
    return (text or "").casefold().replace("’", "'").replace("‐", "-").replace("‑", "-")


def topics_of(text):
    plain = _plain(text)
    found = {topic for topic, (english, malayalam) in _ABOUT.items()
             if re.search(english, plain) or any(stem in plain for stem in malayalam)}
    return found | ({"meaning"} if asked_word(plain) else set())


def asked_now(text):
    """The topics whose CURRENT state this request asks for."""
    plain = _plain(text).strip()
    asks = bool(re.search(_ASKING_ENGLISH, plain)) or any(s in plain for s in _ASKING_MALAYALAM)
    return {topic for topic in topics_of(plain) if asks or topic not in _NEEDS_ASKING}


def without_old_answers(messages):
    """messages: user and assistant history, ending with the new question. If that question asks
    how something is now, returns the history without the earlier exchanges (your words and
    DAS's reply together) about the same topic. Everything else stays, so follow-ups work."""
    last = next((i for i in range(len(messages) - 1, -1, -1) if messages[i]["role"] == "user"), None)
    if last is None:
        return messages
    asked = asked_now(messages[last]["content"])
    if not asked:
        return messages
    exchanges = []
    for message in messages[:last]:
        if message["role"] == "user" or not exchanges:
            exchanges.append([])
        exchanges[-1].append(message)
    kept = [m for exchange in exchanges
            if not any(topics_of(m["content"]) & asked for m in exchange)
            for m in exchange]
    return kept + messages[last:]


def lookup_note(text):
    """A line for the note next to your question, or "" if it asks nothing about now."""
    asked = asked_now(text)
    lines = []
    if "time" in asked:
        lines.append("Take the time and date from this note.")
    tools = [tool for topic, tool in _TOOLS.items() if topic in asked]
    if tools:
        lines.append(f"The user asks how things are now: call {' and '.join(tools)} before answering.")
    return " ".join(lines)

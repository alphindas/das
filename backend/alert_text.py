"""What DAS says about alerts (fixed sentences, no LLM, no Groq quota), and the words it
understands in the answer after the wake word stopped a ring: stop and snooze."""

from backend import config
from backend.brain.prompts import spoken_time, spoken_time_malayalam
from backend.tools import when
from backend.tools.pick import plain_words

MISSED_SPOKEN = 3          # more than this: the first three aloud, the rest on screen


# ---------- sentences ----------
def _minutes(seconds):
    """"10 minute" for "your 10 minute timer"."""
    if seconds % 3600 == 0:
        return f"{seconds // 3600} hour"
    if seconds % 60 == 0:
        return f"{seconds // 60} minute"
    return f"{seconds} second"


def _malayalam_length(seconds):
    if seconds % 60 == 0:
        return f"{seconds // 60} മിനിറ്റ്"
    return f"{seconds} സെക്കൻഡ്"


def announcement(row, lang):
    """What DAS says when this item rings."""
    kind, text = row["kind"], row["text"]
    due = when.from_iso(row["due_at"])
    if lang == "ml-IN":
        if kind == "reminder":
            return f"ഓർമ്മപ്പെടുത്തൽ: {text}."
        if kind == "timer":
            label = f" {text}" if text else ""
            return f"നിങ്ങളുടെ {_malayalam_length(row['seconds'])}{label} ടൈമർ കഴിഞ്ഞു."
        return f"സമയം {spoken_time_malayalam(due)}. ഇത് നിങ്ങളുടെ അലാറം ആണ്."
    if kind == "reminder":
        return f"Reminder: {text}."
    if kind == "timer":
        label = f" {text}" if text else ""
        return f"Your {_minutes(row['seconds'])}{label} timer is done."
    return f"It's {spoken_time(due)}. This is your alarm."


def _missed_item(row, lang):
    due = when.from_iso(row["due_at"])
    at = when.spoken_when(due, lang=lang)
    text = row["text"]
    if lang == "ml-IN":
        name = {"reminder": "ഓർമ്മപ്പെടുത്തൽ", "timer": "ടൈമർ", "alarm": "അലാറം"}[row["kind"]]
        return f"{at}, {name}" + (f": {text}" if text else "")
    name = {"reminder": "a reminder", "timer": "a timer", "alarm": "an alarm"}[row["kind"]]
    return name + (f", {text}," if text else "") + f" {at}"


def missed_sentence(rows, lang):
    items = "; ".join(_missed_item(row, lang) for row in rows[:MISSED_SPOKEN])
    if lang == "ml-IN":
        count = "" if len(rows) <= MISSED_SPOKEN else f" ആകെ {len(rows)} എണ്ണം; ബാക്കി സ്ക്രീനിൽ."
        return f"നിങ്ങൾക്ക് നഷ്ടമായത്: {items}.{count}"
    if len(rows) > MISSED_SPOKEN:
        return (f"You missed {len(rows)} things. The first three are: {items}. "
                "The rest are on screen.")
    return f"You missed: {items}."


def short_line(row):
    """For the screen and the Windows notification: "Reminder 7:00 AM: call Amma"."""
    line = f"{row['kind'].title()} {spoken_time(when.from_iso(row['due_at']))}"
    return line + (f": {row['text']}" if row["text"] else "")


def stopped(lang):
    return "നിർത്തി." if lang == "ml-IN" else "Stopped."


def stop_or_snooze(lang):
    return "നിർത്തണോ, അതോ പിന്നെ ഓർമ്മിപ്പിക്കണോ?" if lang == "ml-IN" else "Stop or snooze?"


def snoozed(minutes, lang):
    if lang == "ml-IN":
        return f"ശരി, {minutes} മിനിറ്റ് കഴിഞ്ഞ് വീണ്ടും ഓർമ്മിപ്പിക്കാം."
    return f"Snoozed for {minutes} minute{'' if minutes == 1 else 's'}."


# ---------- understanding "stop" / "snooze" ----------
def _normal(word):
    """The two ways Malayalam writes the final ർ (one letter, or ര + virama + joiner)."""
    return word.replace("ര്‍", "ർ").replace("‌", "").replace("‍", "")


_STOP = {"stop", "off", "dismiss", "cancel", "quiet", "നിർത്തൂ", "നിർത്തു", "നിർത്ത്", "നിർത്തുക", "മതി",
         "സ്റ്റോപ്പ്"}
_SNOOZE = {"snooze", "later", "പിന്നെ", "പിന്നീട്", "സ്നൂസ്"}
_FILLER = {"it", "the", "alarm", "timer", "reminder", "please", "for", "in", "minute", "minutes",
           "min", "mins", "ok", "okay", "that", "turn", "a", "hey", "jarvis", "me", "remind",
           "again", "മിനിറ്റ്", "അലാറം", "ടൈമർ", "കഴിഞ്ഞ്", "ഓർമ്മിപ്പിക്കൂ", "ഹേ", "ജാർവിസ്"}
_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10, "fifteen": 15,
            "twenty": 20, "thirty": 30, "ഒരു": 1, "രണ്ട്": 2, "അഞ്ച്": 5, "പത്ത്": 10,
            "പതിനഞ്ച്": 15, "ഇരുപത്": 20, "മുപ്പത്": 30}
MAX_SNOOZE_MINUTES = 180


def parse_answer(text):
    """("stop", None), ("snooze", minutes) or None. Strict on purpose: every word must be a
    stop/snooze word, a number or a filler, so "stop the music and open Chrome" is a normal
    request for the LLM."""
    words = [_normal(w) for w in plain_words(text)]
    command, minutes = None, None
    for word in words:
        if word.isdigit():
            minutes = int(word)
        elif word in _SNOOZE:
            command = "snooze"
        elif word in _STOP:
            command = command or "stop"
        elif word in _NUMBERS:
            minutes = _NUMBERS[word]
        elif word not in _FILLER:
            return None
    if command == "snooze":
        minutes = config.SNOOZE_MINUTES if minutes is None else minutes
        return "snooze", max(1, min(MAX_SNOOZE_MINUTES, minutes))
    return ("stop", None) if command == "stop" else None

"""Alarms only: from the model's arguments and YOUR words to the exact moment.

The model passes what you said: a clock time ("7:00") with ampm "am", "pm" or "unknown", or a
length ("in_minutes"). It never has to guess AM or PM, and it never does time maths. This file
decides, with plain word lists, and checks the result against your words:
  - you did not say which half of the day -> DAS asks "morning or evening?" (even if the model
    filled in am or pm by itself)
  - the result disagrees with your words ("PM", but the time is in the morning) -> DAS asks
(Reminders are different: they take the next such time and read it back.)
"""

import re
from datetime import date, datetime, timedelta

from backend.tools import when
from backend.tools.base import ToolError
from backend.tools.pick import plain_words

MAX_ANSWER_WORDS = 6


def _plain(text):
    """Lower case, and the two ways of writing the Malayalam ർ made into one."""
    return (text or "").casefold().replace("ര്‍", "ർ").replace("‌", "").replace("‍", "")


# ---------- what your words say about the half of the day ----------
_GREETING = re.compile(r"\bgood\s+(morning|afternoon|evening|night)\b|ഗുഡ്\s*(മോർണിംഗ്|ഈവനിംഗ്|നൈറ്റ്)")
_MORNING = range(0, 12)
_AFTER_NOON = range(12, 24)
_NIGHT = (*range(18, 24), *range(0, 5))
# (English pattern, Malayalam stems, the 24-hour hours it allows)
_SAID = (
    # "am" only after a time, so "I am tired, set an alarm for 7" does not count
    (re.compile(r"\bmorning\b|(?<![a-z])a\.m\b"
                r"|(\d|o'?clock|\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirty"
                r"|fifteen|minutes?|hours?|now),?)\s*a\s?m(?![a-z])"),
     ("രാവില", "പുലർച്ച", "വെളുപ്പ", "എഎം", "എ എം", "ഏഎം", "ഏ എം", "മോർണിംഗ്"), _MORNING),
    (re.compile(r"\bevening\b|(?<![a-z])p\.?\s?m(?![a-z])"),
     ("വൈകുന്നേര", "വൈകിട്ട", "വൈകീട്ട", "സന്ധ്യ", "പിഎം", "പി എം", "ഈവനിംഗ്"), _AFTER_NOON),
    (re.compile(r"\bafternoon\b"), (), range(12, 19)),
    (re.compile(r"\b(noon|midday)\b"), (), (12,)),
    (re.compile(r"\bmidnight\b"), (), (0,)),
    (re.compile(r"\b(night|tonight)\b"), ("രാത്രി", "നൈറ്റ്"), _NIGHT),
    (re.compile(r"(?!)"), ("ഉച്ച",), range(11, 19)),          # ഉച്ചയ്ക്ക്, ഉച്ചകഴിഞ്ഞ്
)

# "in 2 hours": a length of time, so there is no AM/PM to ask about.
_RELATIVE = re.compile(r"\b(in|after)\s+(\S+\s+){0,3}?(minutes?|mins?|hours?)\b|\b(minutes?|hours?) from now\b")
_RELATIVE_ML = ("മിനിറ്റ് കഴിഞ്ഞ", "മണിക്കൂർ കഴിഞ്ഞ", "മിനിറ്റിനുള്ളിൽ", "മണിക്കൂറിനുള്ളിൽ")
# Any word for a length of time at all (looser than _RELATIVE).
_LENGTH = re.compile(r"\b(minutes?|mins?|hours?)\b|മിനിറ്റ്|മിനിട്ട്|മണിക്കൂ")
# "19:30", "at 18": a 24-hour time can only mean one thing.
_TWENTY_FOUR = re.compile(
    r"(?<![\d:.])(1[3-9]|2[0-3]|00)[:.][0-5]\d"
    r"|\b(at|for)\s+(1[3-9]|2[0-3])\b(?![:.]?\d)(?!\s*(minutes?|mins?|seconds?))"
    r"|(?<![\d:.])(1[3-9]|2[0-3])\s*(hours\b|മണി)")
# A day was named, so the model's date is kept.
_DAY = re.compile(r"\b(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|january"
                  r"|february|april|june|july|august|september|october|november|december)\b"
                  r"|\b\d{1,2}(st|nd|rd|th)\b")
_DAY_ML = ("ഇന്ന്", "നാളെ", "മറ്റന്നാൾ", "ഞായ", "തിങ്ക", "ചൊവ്വ", "ബുധ", "വ്യാഴ", "വെള്ളിയാ", "ശനി", "തീയതി")


def hours_said(words):
    """The 24-hour hours your words allow ("PM" -> 12 to 23), or None if you did not say."""
    text = _GREETING.sub(" ", _plain(words))
    allowed = set()
    for pattern, stems, hours in _SAID:
        if pattern.search(text) or any(stem in text for stem in stems):
            allowed.update(hours)
    return allowed or None


def is_relative(words):
    text = _plain(words)
    return bool(_RELATIVE.search(text)) or any(stem in text for stem in _RELATIVE_ML)


def is_24_hour(words):
    return bool(_TWENTY_FOUR.search(_plain(words)))


def names_a_day(words):
    text = _plain(words)
    return bool(_DAY.search(text)) or any(stem in text for stem in _DAY_ML)


# ---------- understanding the answer ----------
_ANSWERS = {
    "morning": (re.compile(r"\bmorning\b|(?<![a-z])(am|a\.m|a m)(?![a-z])"),
                ("രാവില", "എഎം", "എ എം", "ഏഎം", "ഏ എം", "മോർണിംഗ്")),
    "evening": (re.compile(r"\bevening\b|(?<![a-z])p\.?\s?m(?![a-z])"),
                ("വൈകുന്നേര", "വൈകിട്ട", "വൈകീട്ട", "പിഎം", "പി എം", "ഈവനിംഗ്")),
    "night": (re.compile(r"\b(night|tonight)\b"), ("രാത്രി", "നൈറ്റ്")),
}


def parse_half(text):
    """"morning", "evening", "night", or None if it is not clearly one of them."""
    plain = _plain(text)
    words = plain_words(plain)
    if not words or len(words) > MAX_ANSWER_WORDS or "not" in words or "അല്ല" in plain:
        return None
    plain = re.sub(r"\bi am\b", " ", plain)
    found = {half for half, (pattern, stems) in _ANSWERS.items()
             if pattern.search(plain) or any(stem in plain for stem in stems)}
    if "morning" in found:
        return "morning" if found == {"morning"} else None
    if "night" in found:
        return "night"
    return "evening" if found else None


def hour_for(hour, half):
    """The 24-hour hour for a clock hour and an answer. "9 at night" is 21, "2 at night" is 2."""
    on_the_clock = hour % 12
    if half == "morning":
        return on_the_clock
    if half == "night" and on_the_clock <= 4:
        return on_the_clock
    return on_the_clock + 12


# ---------- asking ----------
def _buttons(lang):
    """The two answers as buttons, for a typed request. The values are what parse_half gives."""
    labels = ("രാവിലെ", "വൈകുന്നേരം") if lang == "ml-IN" else ("Morning", "Evening")
    return [{"value": value, "label": label} for value, label in zip(("morning", "evening"), labels)]



def _lines(hour, minute, lang):
    """(question, second try, what to say when giving up)."""
    clock = str(hour % 12 or 12) + (f":{minute:02d}" if minute else "")
    if lang == "ml-IN":
        return (f"{clock} മണി രാവിലെയോ വൈകുന്നേരമോ?", "രാവിലെ എന്നോ വൈകുന്നേരം എന്നോ പറയൂ.",
                "ഞാൻ അലാറം വെച്ചില്ല.")
    return (f"{clock} in the morning or the evening?", "Please say morning or evening.",
            "I didn't set the alarm.")


def _ask_hour(hour, minute, ctx):
    """Ask which half of the day. Returns the 24-hour hour, or None (nothing is set)."""
    if ctx.ask_short is None:
        return None                       # nobody to ask
    question, again, give_up = _lines(hour, minute, ctx.lang)
    half = ctx.ask_short(question, again, give_up, parse_half, ctx.lang, _buttons(ctx.lang))
    return None if half is None else hour_for(hour, half)


# ---------- the model's arguments ----------
_CLOCK = re.compile(r"\s*(\d{1,2})(?:[:.](\d{2}))?\s*(?:([ap])\.?\s?m\.?)?\s*", re.IGNORECASE)


def _read_time(text, ampm):
    """("7:00", "unknown") -> (7, 0, None). The last value is the 24-hour hour if the model's
    arguments settle it ("pm", or "19:00"), else None."""
    found = _CLOCK.fullmatch(text)
    hour, minute = (int(found[1]), int(found[2] or 0)) if found else (99, 99)
    if hour > 23 or minute > 59:
        raise ToolError("'time' is a clock time like '7:00' or '19:30'.")
    half = {"a": "am", "p": "pm"}.get((found[3] or "").lower(), ampm)
    if hour > 12 or hour == 0:
        return hour, minute, hour
    if half in ("am", "pm"):
        return hour, minute, hour % 12 + (12 if half == "pm" else 0)
    return hour, minute, None


def _read_day(text, words, today):
    """The date you named, or None for "the next time the clock shows it"."""
    try:
        day = date.fromisoformat(text) if text else None
    except ValueError:
        raise ToolError("'day' is a date like 2026-12-04.") from None
    named = names_a_day(words)
    if named and day is None:
        raise ToolError("The user named a day: call set_alarm again with 'day' (YYYY-MM-DD).")
    # A date the model made up for "today or tomorrow" is not trusted.
    return day if day and (named or (day - today).days >= 2) else None


def _result(moment, repeat):
    return {"at": moment.isoformat(timespec="seconds"), "repeat": repeat}


def _next_time(hour, minute, day, now):
    if day is not None:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=now.tzinfo)
    moment = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return moment if moment > now else moment + timedelta(days=1)


def clarify_alarm(args, ctx):
    """Runs before the alarm is checked and saved. Returns {"at": exact ISO moment, "repeat"},
    or None if you did not give a clear answer to a question (then nothing is set)."""
    words = f"{ctx.earlier_text} {ctx.user_text}"
    repeat = args.get("repeat") or "once"
    text = (args.get("time") or "").strip()
    minutes = args.get("in_minutes")
    if bool(text) == (minutes is not None):
        raise ToolError("Give exactly one of 'time' or 'in_minutes'.")
    allowed = hours_said(words)
    now = when.now()

    if minutes is not None:                           # a length of time: DAS does the maths
        if not _LENGTH.search(_plain(words)):
            raise ToolError("The user gave a clock time: call set_alarm with 'time', not 'in_minutes'.")
        moment = now + timedelta(minutes=minutes)
        if allowed is None or moment.hour in allowed:
            return _result(moment, repeat)
        hour = _ask_hour(moment.hour, moment.minute, ctx)
        return None if hour is None else _result(_next_time(hour, moment.minute, None, now), repeat)

    if is_relative(words):
        raise ToolError("The user gave a length of time: call set_alarm again with 'in_minutes', "
                        "not 'time'. Do not work out the clock time yourself.")
    day = _read_day((args.get("day") or "").strip(), words, now.date())
    hour, minute, model_hour = _read_time(text, args.get("ampm"))
    if allowed is not None:
        options = [model_hour] if model_hour is not None else [hour % 12, hour % 12 + 12]
        fits = [h for h in options if h in allowed]
        chosen = fits[0] if len(fits) == 1 else None
    else:
        chosen = model_hour if is_24_hour(words) else None
    if chosen is None:
        chosen = _ask_hour(hour, minute, ctx)
        if chosen is None:
            return None
    return _result(_next_time(chosen, minute, day, now), repeat)

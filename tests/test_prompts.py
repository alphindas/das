from datetime import datetime

import pytest

from backend.brain.prompts import build_system_prompt, build_time_note


def test_time_note_has_the_date_it_is_given():
    note = build_time_note(now=datetime(2026, 12, 2, 9, 5))
    assert "Wednesday, 02 December 2026" in note and "9:05 AM" in note


def test_system_prompt_is_fixed_so_the_cache_can_hit():
    for route in ("small", "big"):
        assert build_system_prompt(route) == build_system_prompt(route)
        assert "Today's date is" not in build_system_prompt(route)


def test_prompt_tells_the_model_not_to_guess_current_events():
    prompt = build_system_prompt()
    assert "can't check live information" in prompt
    assert "accept the correction" in prompt


def test_only_the_big_prompt_has_the_mail_rules_and_only_the_small_one_can_hand_over():
    assert "ask_bigger_model" in build_system_prompt("small")
    assert "list_emails" not in build_system_prompt("small")
    assert "list_emails" in build_system_prompt("big") and "ask_bigger_model" not in build_system_prompt("big")


def test_the_note_names_the_reply_language_from_the_users_script():
    assert "must be in Malayalam" in build_time_note("ശബ്ദം കുറയ്ക്കുക.")
    assert "must be in Malayalam" in build_time_note("YouTube തുറക്കൂ")          # mixed
    for text in ("Turn the volume down", ""):
        assert "Reply in English" in build_time_note(text)


def test_the_model_is_told_not_to_search_the_inbox_before_a_new_mail():
    """The wording only; what the model really does is checked in test_models_live.py."""
    from backend.tools.executor import Executor
    assert "do NOT call list_emails or read_email first" in build_system_prompt("big")
    said = {s["function"]["name"]: s["function"]["description"] for s in Executor().schemas("big")}
    assert "Do NOT use it to find someone's address" in said["list_emails"]
    assert "without searching the inbox first" in said["send_email"]


@pytest.mark.parametrize("hour, minute, english, malayalam", [
    (14, 27, "2:27 PM", "ഉച്ചയ്ക്ക് 2:27"),
    (0, 5, "12:05 AM", "രാത്രി 12:05"),
    (9, 0, "9:00 AM", "രാവിലെ 9:00"),
    (12, 0, "12:00 PM", "ഉച്ചയ്ക്ക് 12:00"),
    (18, 45, "6:45 PM", "വൈകുന്നേരം 6:45"),
    (23, 59, "11:59 PM", "രാത്രി 11:59"),
])
def test_the_note_gives_the_time_the_way_it_is_said(hour, minute, english, malayalam):
    now = datetime(2026, 12, 3, hour, minute)
    note = build_time_note("What time is it?", now=now)
    assert note.count(english) == 2 and "2026-12-03" not in note
    assert f'say it like "{malayalam}"' in build_time_note("സമയം എത്രയായി?", now=now)
    if hour > 12:
        assert f"{hour}:{minute:02d}" not in note          # the 24-hour form is never shown


def test_the_note_stays_small():
    for text in ("What time is it?", "സമയം എത്രയായി?"):
        assert len(build_time_note(text)) < 600


def test_iso_form_is_asked_for_in_tool_arguments_only():
    assert "In tool arguments (never in what you say) write times as local ISO" in build_system_prompt("big")


def test_the_spoken_event_question_uses_a_12_hour_clock():
    from backend.tools.mail_calendar import describe_event
    question = describe_event({"title": "Dentist", "start": "2026-12-04T15:00:00+05:30",
                               "end": "2026-12-04T16:30:00+05:30"})
    assert "Fri 04 Dec 3:00 PM until 4:30 PM" in question and "15:00" not in question


def test_the_memory_and_sums_rules():
    from backend.tools import calc

    for route in ("small", "big"):
        prompt = build_system_prompt(route)
        assert "ALWAYS call recall" in prompt
        assert "from one unit or currency into another" in prompt
    assert "1/100" not in next(t for t in calc.TOOLS if t.name == "convert").description


def test_the_new_sums_sentence_does_not_cover_timers_or_volume():
    """"set a timer for 10 minutes" and "volume to 50 percent" have a number and a unit but
    change nothing from one unit into another."""
    from backend.brain.prompts import _SUMS_RULE

    sentence = _SUMS_RULE[_SUMS_RULE.index("Changing an amount"):].lower()
    assert sentence.startswith("changing an amount from one unit or currency into another")
    for word in ("timer", "alarm", "remind", "volume", "brightness", "percent", "minute", "number"):
        assert word not in sentence

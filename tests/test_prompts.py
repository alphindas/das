from datetime import datetime

from backend.brain.prompts import build_system_prompt


def test_prompt_has_the_date_it_is_given():
    prompt = build_system_prompt(datetime(2026, 12, 2))
    assert "Wednesday, 02 December 2026" in prompt


def test_prompt_tells_the_model_not_to_guess_current_events():
    prompt = build_system_prompt()
    assert "can't check live information" in prompt
    assert "accept the correction" in prompt

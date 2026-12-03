"""One real tool-call request to each model in the chain. Uses a little Groq quota, so it only
runs when asked. The quota is the same one DAS uses all day: run as little as possible
(pick one with -k):   set DAS_LIVE_TESTS=1   then   pytest tests/test_models_live.py -v -s"""

import os
from datetime import datetime

import pytest
from groq import Groq

from backend import config
from backend.brain import router
from backend.brain.prompts import build_system_prompt, build_time_note
from backend.tools.executor import Executor

pytestmark = pytest.mark.skipif(os.getenv("DAS_LIVE_TESTS") != "1", reason="set DAS_LIVE_TESTS=1")


@pytest.mark.parametrize("model", router.all_models())
def test_each_model_calls_a_tool(model):
    client = Groq(api_key=config.require_key("GROQ_API_KEY"))
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": build_system_prompt("small")},
                  {"role": "system", "content": build_time_note("Open Notepad")},
                  {"role": "user", "content": "Open Notepad"}],
        tools=Executor().schemas("small"), tool_choice="auto", **router.model_params(model))
    calls = response.choices[0].message.tool_calls
    print(model, response.usage)
    assert calls and calls[0].function.name == "open_app"


def first_tools(text):
    """The tools the big model asks for first. Nothing is run."""
    client = Groq(api_key=config.require_key("GROQ_API_KEY"), max_retries=5)
    model = router.chain("big")[0]
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": build_system_prompt("big")},
                  {"role": "system", "content": build_time_note(text)},
                  {"role": "user", "content": text}],
        tools=Executor().schemas("big"), tool_choice="auto", **router.model_params(model))
    return [c.function.name for c in response.choices[0].message.tool_calls or []]


@pytest.mark.parametrize("text", ["Mail Rahul that the report is ready",
                                  "Email Pavani saying I will be late.",
                                  "Send an email to myself saying test it."])
def test_a_new_email_does_not_search_the_inbox_first(text):
    assert first_tools(text) == ["send_email"]


def test_a_reply_still_finds_the_mail_first():
    assert first_tools("Reply to Rahul's email saying okay") == ["list_emails"]


@pytest.mark.parametrize("route", ["small", "big"])
@pytest.mark.parametrize("text", ["What time is it?", "സമയം എത്രയായി?"])
def test_the_time_is_said_on_a_12_hour_clock(route, text):
    client = Groq(api_key=config.require_key("GROQ_API_KEY"), max_retries=5)
    model = router.chain(route)[0]
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "system", "content": build_system_prompt(route)},
                  {"role": "system", "content": build_time_note(text, now=datetime(2026, 12, 3, 14, 27))},
                  {"role": "user", "content": text}],
        **router.model_params(model))
    said = response.choices[0].message.content
    assert "2:27" in said and "14:27" not in said and "2026-12-03" not in said

"""Questions about how things are now must never be answered from an earlier reply."""

import pytest

from backend.brain.agent import Agent
from backend.brain.live_state import asked_now, without_old_answers
from backend.brain.prompts import build_system_prompt, build_time_note


def talk(*turns):
    """turns: user, reply, user, reply, ..., new question."""
    return [{"role": "user" if i % 2 == 0 else "assistant", "content": text} for i, text in enumerate(turns)]


def sent(*turns):
    agent = Agent.__new__(Agent)               # no Groq client: only the messages are built
    agent.history = talk(*turns)
    return agent._messages("small")


def words(messages):
    return " | ".join(m["content"] for m in messages if m["role"] != "system")


@pytest.mark.parametrize("text,topic", [
    ("What time is it?", "time"), ("This time, what time is it?", "time"), ("സമയം എത്രയായി?", "time"),
    ("What's the date?", "time"), ("What are my to-dos?", "notes"), ("Read my notes", "notes"),
    ("എന്റെ ടുഡു ലിസ്റ്റിൽ എന്തൊക്കെ ഉണ്ട്?", "notes"), ("What alarms do I have?", "reminders"),
    ("How long is left on the timer?", "reminders"), ("എന്തെങ്കിലും അലാറം ഉണ്ടോ?", "reminders"),
    ("What's the weather?", "weather"), ("Will it rain today?", "weather"), ("ഇന്ന് മഴ ഉണ്ടാകുമോ?", "weather"),
    ("Battery?", "battery"), ("ബാറ്ററി എത്ര ഉണ്ട്?", "battery")])
def test_questions_about_now_are_recognised(text, topic):
    assert topic in asked_now(text)


@pytest.mark.parametrize("text", [
    "Add milk to my to-dos", "Set an alarm for 7", "Set a timer for 10 minutes", "Open Notepad",
    "Remind me to call Amma at 5", "I want to do some reading", "പത്ത് മിനിറ്റ് ടൈമർ വെക്കൂ", "Thank you"])
def test_commands_and_chat_are_not(text):
    assert asked_now(text) == set()


def test_the_old_time_is_not_sent_when_you_ask_again():      # the 09:08:39 case
    messages = sent("What time is it?", "It's 9:07 AM.", "This time, what time is it?")
    assert words(messages) == "This time, what time is it?"
    assert "Take the time and date from this note." in messages[-2]["content"]


def test_old_to_do_replies_are_not_sent_when_you_ask_for_the_list():      # the 09:20:41 case
    messages = sent("Add buy milk to my to-dos", "Added to your to-dos.",
                    "Delete the milk to-do", "Deleted. You have no pending to‑dos.",
                    "Open Chrome", "Chrome is open.",
                    "What are my to-dos?")
    assert words(messages) == "Open Chrome | Chrome is open. | What are my to-dos?"
    assert "call list_notes before answering" in messages[-2]["content"]


@pytest.mark.parametrize("question,old_answer,tool", [
    ("What alarms do I have?", "Alarm set for tomorrow at 7:00 AM.", "list_reminders"),
    ("What's the weather?", "It's cloudy, around 29 °C, with a light drizzle. Weather is mild.", "weather"),
    ("How much battery is left?", "The battery is at 80 percent.", "system_info")])
def test_other_live_answers_are_left_out_too(question, old_answer, tool):
    messages = sent("Earlier", old_answer, question)
    assert old_answer not in words(messages)
    assert f"call {tool} before answering" in messages[-2]["content"]


def test_follow_ups_keep_their_history():
    turns = ("What are my to-dos?", "Buy milk and call the bank.", "Delete the second one")
    assert without_old_answers(talk(*turns)) == talk(*turns)


def test_the_stored_history_is_not_changed():
    history = talk("What time is it?", "It's 9:07 AM.", "What time is it?")
    before = list(history)
    without_old_answers(history)
    assert history == before


@pytest.mark.parametrize("route", ["small", "big"])
def test_the_fixed_prompt_says_earlier_replies_are_old(route):
    assert "Your earlier replies are out of date." in build_system_prompt(route)


def test_no_extra_line_for_a_command():
    assert "before answering" not in build_time_note("Set an alarm for 7")


def test_the_time_of_an_alarm_is_not_the_clock_time():
    assert asked_now("What time is my alarm?") == {"reminders"}

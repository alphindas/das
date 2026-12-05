"""The one place where tools are registered. To add a tool: put it in a module's TOOLS
list, and make sure that module is listed here.

TOOL BUNDLES
The LLM gets one of two fixed lists, to save tokens and still hit Groq's prompt cache:
  "basic" (small model): everything except mail, calendar and WhatsApp, plus ask_bigger_model
  "full"  (big model):   every tool
(job and Claude Code tools are big-only too)
The order and the descriptions never change between turns, so each list is byte-identical.
"""

from backend import config
from backend.briefing import daily
from backend.tools import code as code_tools
from backend.tools import (calc, find_file, jobs, mail_calendar, media, memory_tools, notes, pc, reminders,
                           screen, system, weather, web, whatsapp, windows_settings)
from backend.tools.base import Tool

BIG_ONLY_GROUPS = ("mail", "calendar", "whatsapp", "jobs", "code")

# Not a real tool: it is never run. Calling it means "give this request to the big model".
ASK_BIGGER = "ask_bigger_model"
ASK_BIGGER_SCHEMA = {
    "type": "function",
    "function": {
        "name": ASK_BIGGER,
        "description": "Hand this request to the bigger model. Use it for anything about email, "
                       "calendar, WhatsApp, jobs or Claude Code, or a request that needs several steps.",
        "parameters": {"type": "object", "properties": {"reason": {"type": "string"}}},
    },
}

# DAS_DEV only: a fake action that needs approval, to test the Approve / Cancel buttons and
# spoken answers. Hidden from the LLM; the "test approval" phrase runs it directly.
TEST_TOOL = Tool(
    name="test_action", group="dev", risk="external", icon="pc",
    func=lambda: "The test action ran. Nothing was changed.",
    description="Dev test only.", parameters={"type": "object", "properties": {}},
    describe=lambda a: "Do the test action. Nothing will be sent or changed", hidden=True,
)


def all_tools():
    # This order is fixed: changing it would change both bundles and miss Groq's cache.
    tools = (pc.TOOLS + web.TOOLS + mail_calendar.TOOLS + whatsapp.TOOLS
             + reminders.TOOLS + notes.TOOLS + weather.TOOLS + system.TOOLS + calc.TOOLS
             + windows_settings.TOOLS + find_file.TOOLS + screen.TOOLS + media.TOOLS
             + memory_tools.TOOLS + daily.TOOLS + jobs.TOOLS + code_tools.TOOLS)
    if config.DEV:
        tools = tools + [TEST_TOOL]
    return tools


def bundle_schemas(tools, bundle="full"):
    """What we tell the LLM it can call (hidden tools are left out). bundle: "small"/"big",
    the names of the two routes."""
    basic = bundle == "small"
    schemas = [t.schema() for t in tools
               if not t.hidden and not (basic and t.group in BIG_ONLY_GROUPS)]
    return schemas + [ASK_BIGGER_SCHEMA] if basic else schemas

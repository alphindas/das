"""The one place where tools are registered. To add a tool: put it in a module's TOOLS
list, and make sure that module is listed here."""

from backend import config
from backend.tools import mail_calendar, pc, web, whatsapp
from backend.tools.base import Tool

# DAS_DEV only: a fake action that needs approval, to test the Approve / Cancel buttons and
# spoken answers. Hidden from the LLM; the "test approval" phrase runs it directly.
TEST_TOOL = Tool(
    name="test_action", group="dev", risk="external", icon="pc",
    func=lambda: "The test action ran. Nothing was changed.",
    description="Dev test only.", parameters={"type": "object", "properties": {}},
    describe=lambda a: "Do the test action. Nothing will be sent or changed", hidden=True,
)


def all_tools():
    tools = pc.TOOLS + web.TOOLS + mail_calendar.TOOLS + whatsapp.TOOLS
    if config.DEV:
        tools = tools + [TEST_TOOL]
    return tools


def groq_schemas(tools=None):
    """What we tell the LLM it can call (hidden tools are left out)."""
    return [t.schema() for t in (tools or all_tools()) if not t.hidden]

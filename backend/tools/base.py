"""What a tool is. Every tool is a plain Python function plus a description of it."""

from dataclasses import dataclass, field
from typing import Callable

RISKS = ("read", "local", "external")
# read:     only looks at things (search, read a page, read the clipboard). Never asks.
# local:    changes something on this PC (open an app, volume, clipboard...). Asks only if
#           untrusted text (web page, file, clipboard) was read earlier in the same turn.
# external: sends, deletes, buys, posts, or changes anything outside the PC. Always asks.
ICONS = ("mail", "browser", "calendar", "pc", "code", "jobs")   # the UI's tool icons


class ToolError(Exception):
    """A problem the model should hear about. The message goes back to the LLM."""


@dataclass
class Tool:
    name: str                       # what the LLM calls it, e.g. "open_app"
    group: str                      # shown in the UI as group.name, e.g. "pc.open_app"
    description: str                # tells the LLM when to use it
    parameters: dict                # JSON schema of the arguments
    risk: str
    icon: str
    func: Callable                  # called with the arguments as keywords, returns text
    describe: Callable              # args -> a short sentence for the approval question
    untrusted_output: bool = False  # True if the result is text from outside (wrap it with the guard)
    source: Callable = field(default=lambda args: "tool output")   # args -> where the text came from
    hidden: bool = False            # True: not shown to the LLM (the DAS_DEV test tool)
    # Runs BEFORE the approval question. Gets the model's arguments, returns the final
    # arguments (for example a contact name turned into the real address) or raises ToolError.
    # The question, the approval card and the action all use these same final arguments,
    # so what you approve is exactly what happens.
    prepare: Callable = None
    details: Callable = None        # args -> full text for the approval card (the spoken question stays short)
    sends_out: bool = False         # True: the arguments leave the PC (web search, page address). Asks once private mail/calendar text is in the turn
    private: bool = False           # True: personal data (mail, calendar, notes). Its text never goes to the console
    must_ask: Callable = None       # final args -> True if this call always needs a yes (deleting things)
    # (args, ctx) -> args, run BEFORE prepare. May ask you a short question (ctx.ask_short).
    # None = no clear answer, so nothing is done.
    clarify: Callable = None
    wants_lang: bool = False        # True: func also gets lang="ml-IN" / "en-IN", the language you spoke
    wants_ctx: bool = False         # True: func also gets ctx=ToolContext, so it can speak text itself

    def __post_init__(self):
        assert self.risk in RISKS, self.risk
        assert self.icon in ICONS, self.icon

    def schema(self):
        """The format Groq expects for one tool."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description,
                         "parameters": self.parameters},
        }


def validate_args(schema, args):
    """Check the model's arguments against the schema. Raises ToolError with a
    message the model can use to try again. Handles only what our tools use:
    string, integer, number, enum, required, no extra keys, ["string", "null"] for an
    optional argument that may come as null (a null is dropped), and ["number", "string"]
    for a value that may come either way."""
    if not isinstance(args, dict):
        raise ToolError("Arguments must be a JSON object.")
    properties = schema.get("properties", {})
    # gpt-oss-20b often invents arguments such as {"": ""} for a tool that takes none. The
    # function gets nothing either way, so they are dropped instead of treated as a mistake.
    if not properties:
        return {}
    args = {key: value for key, value in args.items() if (key, value) != ("", "")}
    for key in args:
        if key not in properties:
            raise ToolError(f"Unknown argument '{key}'. Allowed: {', '.join(properties) or 'none'}.")
    for key in schema.get("required", []):
        if key not in args:
            raise ToolError(f"Missing argument '{key}'.")
    for key, value in list(args.items()):
        rule = properties[key]
        kind = rule.get("type")
        if isinstance(kind, list):          # ["string", "null"] or ["number", "string"]
            if value is None and "null" in kind:
                del args[key]               # same as leaving it out
                continue
            kinds = [k for k in kind if k != "null"]
            kind = "string" if isinstance(value, str) and "string" in kinds else kinds[0]
        if kind == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
            raise ToolError(f"'{key}' must be a number.")
        if kind == "string" and not isinstance(value, str):
            raise ToolError(f"'{key}' must be a string.")
        if kind == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
            raise ToolError(f"'{key}' must be an integer.")
        if "enum" in rule and value not in rule["enum"]:
            raise ToolError(f"'{key}' must be one of: {', '.join(map(str, rule['enum']))}.")
        if kind == "integer":
            if "minimum" in rule and value < rule["minimum"] or "maximum" in rule and value > rule["maximum"]:
                raise ToolError(f"'{key}' must be between {rule.get('minimum')} and {rule.get('maximum')}.")
        if kind == "string" and len(value) > rule.get("maxLength", 2000):
            raise ToolError(f"'{key}' is too long.")
    return args

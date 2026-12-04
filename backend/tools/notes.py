"""Notes and to-dos. Only what you explicitly ask to save. Private like mail: their text
is never printed to the console or backend.log. Saved text could have been copied from a
web page, so a list of notes goes to the model wrapped as DATA."""

from backend.storage import everyday_db as db
from backend.tools import when
from backend.tools.base import Tool, ToolError
from backend.tools.pick import pick_one

KINDS = ("note", "todo")
MAX_LISTED = 30


def _stamp():
    return when.now().isoformat(timespec="seconds")


def _line(row):
    """"to-do 'buy milk'", for questions and answers."""
    text = row["text"] if len(row["text"]) <= 80 else row["text"][:80] + "..."
    name = "to-do" if row["kind"] == "todo" else "note"
    return f"{name} '{text}'" + (" (done)" if row["done"] else "")


def add_note(text, kind="note"):
    text = text.strip()
    if not text:
        raise ToolError("There is nothing to save.")
    db.add_note(kind, text, _stamp())
    return "Added to the to-do list." if kind == "todo" else "Saved the note."


def list_notes(kind="note"):
    rows = db.notes(kind)
    if not rows:
        return "The to-do list is empty." if kind == "todo" else "There are no notes."
    return "\n".join(f"{r['id']}: {r['text']}" + (" (done)" if r["done"] else "")
                     for r in rows[-MAX_LISTED:])


def prepare_complete(args):
    open_todos = [r for r in db.notes("todo") if not r["done"]]
    row = pick_one(args["which"], open_todos, _line, lambda r: r["text"])
    return {"note_id": row["id"], "what": _line(row)}


def complete_todo(note_id, what):
    db.finish_todo(note_id, _stamp())
    return f"Marked done: {what}."


def prepare_delete(args):
    rows = db.notes(args.get("kind"))
    row = pick_one(args["which"], rows, _line, lambda r: r["text"])
    return {"note_id": row["id"], "what": _line(row)}


def delete_note(note_id, what):
    db.delete_note(note_id)
    return f"Deleted the {what}."


_KIND = {"type": "string", "enum": list(KINDS)}
_WHICH = {"type": "string", "maxLength": 100}

TOOLS = [
    Tool(
        name="add_note", group="notes", risk="local", icon="pc", func=add_note, private=True,
        description="Save a note, or add a to-do (kind 'todo'). Only when the user asks to save something.",
        parameters={"type": "object", "properties": {
            "text": {"type": "string", "maxLength": 1000}, "kind": _KIND}, "required": ["text"]},
        describe=lambda a: f"Save this {'to-do' if a.get('kind') == 'todo' else 'note'}: {a['text'][:80]}",
    ),
    Tool(
        name="list_notes", group="notes", risk="read", icon="pc", func=list_notes, private=True,
        description="Read the saved notes, or the to-do list (kind 'todo').",
        parameters={"type": "object", "properties": {"kind": _KIND}},
        describe=lambda a: "Read your notes", untrusted_output=True, source=lambda a: "saved notes",
    ),
    Tool(
        name="complete_todo", group="notes", risk="local", icon="pc", func=complete_todo, private=True,
        description="Mark a to-do as done. which: words from it, or its number. No need to list first.",
        parameters={"type": "object", "properties": {"which": _WHICH}, "required": ["which"]},
        prepare=prepare_complete, describe=lambda a: f"Mark done the {a['what']}",
    ),
    Tool(
        name="delete_note", group="notes", risk="local", icon="pc", func=delete_note, private=True,
        description="Delete a note or to-do. which: words from it, or its number. No need to list first.",
        parameters={"type": "object", "properties": {"which": _WHICH, "kind": _KIND}, "required": ["which"]},
        prepare=prepare_delete, must_ask=lambda a: True, describe=lambda a: f"Delete the {a['what']}",
    ),
]

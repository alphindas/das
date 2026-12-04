"""Finding the ONE item the user means ("delete the milk to-do", "cancel number 3").

If it is not exactly one, nothing is touched and the model is told to ask.
"""

import unicodedata

from backend.tools.base import ToolError

# Words that say nothing about WHICH item.
_FILLER = {"the", "my", "a", "an", "to", "do", "todo", "note", "item", "about", "for", "that", "this",
           "one", "number", "set", "called"}


def plain_words(text):
    """Lower case, punctuation and symbols become spaces. (Not "keep letters only": that
    would remove Malayalam vowel signs.)"""
    text = text.casefold().replace("'", "").replace("’", "")
    return "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in text).split()


def pick_one(which, items, line, search):
    """items: dicts with an "id". line(item): how to name it. search(item): the text to match."""
    if not items:
        raise ToolError("There is nothing like that saved.")
    words = [w for w in plain_words(which) if w not in _FILLER]
    if len(words) == 1 and words[0].isdigit():
        found = [i for i in items if i["id"] == int(words[0])]
        if not found:
            # "the 7 o'clock one": the number may be part of the item, not its id
            found = [i for i in items if words[0] in plain_words(search(i))]
    else:
        # No words left ("the note"): every item matches, which is fine only if there is one.
        found = [i for i in items if all(w in " ".join(plain_words(search(i))) for w in words)]
    if len(found) == 1:
        return found[0]
    if not found:
        raise ToolError("Nothing matches that. Saved: "
                        + "; ".join(f"{i['id']}: {line(i)}" for i in items[:8]))
    raise ToolError("Several match, so nothing was done. Ask which one: "
                    + "; ".join(f"{i['id']}: {line(i)}" for i in found[:8]))

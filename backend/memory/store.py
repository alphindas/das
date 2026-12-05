"""The memories, in data/memory.db (gitignored): a plain table for the text, and a sqlite-vec
table with the same row numbers for the search numbers (see embed.py).

Deleting is real: PRAGMA secure_delete writes over the removed bytes. Memory text is never
printed here.
"""

import sqlite3
from contextlib import contextmanager

import sqlite_vec

from backend import config
from backend.memory import embed
from backend.tools.pick import plain_words

# Words of a request that do not say WHICH memory.
_SKIP = {"the", "my", "a", "an", "is", "are", "was", "that", "this", "about", "of", "to", "i", "me",
         "you", "your", "what", "know", "do", "remember", "forget", "memory", "one", "thing",
         "എന്റെ", "എന്നെ", "കുറിച്ച്", "പറ്റി"}


@contextmanager
def connect():
    """A connection for one job: commits if the block succeeds, always closes."""
    config.MEMORY_DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(config.MEMORY_DB, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.enable_load_extension(False)
        db.execute("PRAGMA secure_delete = ON")
        db.executescript(
            "CREATE TABLE IF NOT EXISTS memories (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "text TEXT NOT NULL, created_at TEXT NOT NULL);"
            "CREATE VIRTUAL TABLE IF NOT EXISTS memory_vectors USING vec0("
            f"embedding float[{embed.DIMENSIONS}] distance_metric=cosine);")
        with db:
            yield db
    finally:
        db.close()


def _rows(sql, args=()):
    with connect() as db:
        return [dict(row) for row in db.execute(sql, args)]


def all_memories():
    """Newest first."""
    return _rows("SELECT * FROM memories ORDER BY id DESC")


def count():
    return _rows("SELECT COUNT(*) AS n FROM memories")[0]["n"]


def add(text, created_at):
    """Store one fact. The same words twice are stored once. Returns its number."""
    wanted = plain_words(text)
    for row in all_memories():
        if plain_words(row["text"]) == wanted:
            return row["id"]
    vector = embed.vector(text, "passage", wait=False)       # filled in later if not ready
    with connect() as db:
        number = db.execute("INSERT INTO memories (text, created_at) VALUES (?, ?)",
                            (text, created_at)).lastrowid
        if vector is not None:
            db.execute("INSERT INTO memory_vectors (rowid, embedding) VALUES (?, ?)",
                       (number, vector.tobytes()))
    return number


def backfill():
    """Give search numbers to memories saved while the model was not ready."""
    waiting = _rows("SELECT * FROM memories WHERE id NOT IN (SELECT rowid FROM memory_vectors)")
    for row in waiting:
        vector = embed.vector(row["text"], "passage")
        if vector is None:
            return
        with connect() as db:
            if db.execute("SELECT 1 FROM memories WHERE id = ?", (row["id"],)).fetchone():
                db.execute("INSERT INTO memory_vectors (rowid, embedding) VALUES (?, ?)",
                           (row["id"], vector.tobytes()))


def delete(number):
    with connect() as db:
        db.execute("DELETE FROM memory_vectors WHERE rowid = ?", (number,))
        db.execute("DELETE FROM memories WHERE id = ?", (number,))


def delete_all():
    """Returns how many were deleted."""
    rows = all_memories()
    for row in rows:
        delete(row["id"])
    return len(rows)


def nearest(query, limit, wait=True):
    """[(memory, similarity 0..1)], closest first. [] if the model cannot be used."""
    if not count():
        return []
    vector = embed.vector(query, "query", wait=wait)
    if vector is None:
        return []
    with connect() as db:
        found = db.execute("SELECT rowid, distance FROM memory_vectors WHERE embedding MATCH ? AND k = ?",
                           (vector.tobytes(), limit)).fetchall()
        rows = []
        for hit in found:
            row = db.execute("SELECT * FROM memories WHERE id = ?", (hit["rowid"],)).fetchone()
            if row:
                rows.append((dict(row), 1.0 - hit["distance"]))
    return rows


def word_matches(query):
    """Memories that contain every telling word of the query. Newest first."""
    words = [w for w in plain_words(query) if w not in _SKIP]
    if not words:
        return []
    return [row for row in all_memories()
            if all(word in " ".join(plain_words(row["text"])) for word in words)]


def relevant(question):
    """The texts worth putting next to this question for the model: at most 3, only close ones.
    Never waits for the model to load, and never raises: a memory problem must not stop a reply."""
    try:
        return [row["text"] for row, similarity in nearest(question, config.MEMORY_PER_TURN, wait=False)
                if similarity >= config.MEMORY_MIN_SIMILARITY]
    except Exception as e:
        print(f"[DAS] Could not search the memories ({type(e).__name__}).")
        return []

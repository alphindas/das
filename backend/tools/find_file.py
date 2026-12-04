"""find_file: look for a file by its NAME. Contents are never read.

Where: Desktop, Documents, Downloads, Pictures, Music and Videos (asked from Windows, so a
OneDrive move is followed), plus the folders in DAS_ALLOWED_FOLDERS. A plain walk with limits.

The full paths of the last results are kept here, so "open the second one" works: open_path
turns a file NAME from those results back into its path (recall) and then checks it as usual.
"""

import ctypes
import os
import stat
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

from backend import config
from backend.tools.base import Tool, ToolError

MAX_SECONDS = 3.0
MAX_ENTRIES = 200_000
MAX_RESULTS = 5
SKIP_FOLDERS = {".git", "node_modules", ".venv", "venv", "__pycache__", "appdata", "$recycle.bin"}
_HIDDEN_OR_SYSTEM = stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM
_LINK_TAGS = (stat.IO_REPARSE_TAG_SYMLINK, stat.IO_REPARSE_TAG_MOUNT_POINT)     # not OneDrive files

KINDS = {
    "pdf": {".pdf"},
    "image": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"},
    "document": {".pdf", ".doc", ".docx", ".odt", ".txt", ".md", ".rtf", ".ppt", ".pptx"},
    "video": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
    "audio": {".mp3", ".wav", ".m4a", ".flac", ".aac", ".ogg"},
    "spreadsheet": {".xlsx", ".xls", ".csv", ".ods"},
}

# Windows' ids for the user's folders (FOLDERID_Desktop, ...)
_KNOWN_FOLDERS = ("B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
                  "374DE290-123F-4565-9164-39C4925E467B", "33E28130-4E1E-4676-835A-98395C3BC3BB",
                  "4BD8D571-6D19-48D3-BE97-422220080E43", "18989B1D-99B5-455B-841C-AB7C74E4DDFC")

_last = []          # the paths of the latest results, best first


def _known_folder(folder_id):
    guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(folder_id).bytes_le)
    path = ctypes.c_wchar_p()
    if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path)) != 0:
        return None
    try:
        return Path(path.value)
    finally:
        ctypes.windll.ole32.CoTaskMemFree(path)


def search_folders():
    folders = [_known_folder(i) for i in _KNOWN_FOLDERS]
    extra = [f for f in config.ALLOWED_FOLDERS if f not in (Path.home(), config.PROJECT_DIR)]
    seen = []
    for folder in folders + extra:
        if folder is not None and folder.is_dir() and folder not in seen:
            seen.append(folder)
    return seen


def walk(folders, words, extensions, seconds=MAX_SECONDS, max_entries=MAX_ENTRIES):
    """Files whose name has every word. Returns ([(changed time, path)], True if it ran out)."""
    deadline = time.monotonic() + seconds
    found, looked = {}, 0
    waiting = deque(folders)                    # level by level: shallow files are seen first
    while waiting:
        try:
            with os.scandir(waiting.popleft()) as entries:
                for entry in entries:
                    looked += 1
                    if looked > max_entries or time.monotonic() > deadline:
                        return list(found.values()), True
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if (info.st_file_attributes & _HIDDEN_OR_SYSTEM or entry.name.startswith(".")
                            or info.st_reparse_tag in _LINK_TAGS):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if entry.name.lower() not in SKIP_FOLDERS:
                            waiting.append(entry.path)
                        continue
                    name = entry.name.casefold()
                    if extensions and os.path.splitext(name)[1] not in extensions:
                        continue
                    if all(word in name for word in words):
                        found[entry.path.casefold()] = (info.st_mtime, entry.path)
        except OSError:
            continue                            # no permission, or it vanished
    return list(found.values()), False


def recall(name):
    """The full path of a file from the latest results, given its name. None if unknown."""
    wanted = (name or "").strip().strip('"').casefold()
    return next((path for path in _last if os.path.basename(path).casefold() == wanted), None)


def find_file(query="", kind="any", ctx=None):
    words = query.casefold().split()
    if not words and kind == "any":
        raise ToolError("Say part of the file's name, or what kind of file.")
    found, ran_out = walk(search_folders(), words, KINDS.get(kind))
    found.sort(reverse=True)                    # newest first
    top = found[:MAX_RESULTS]
    _last[:] = [path for _, path in top]
    note = " The search was stopped early, so there may be more." if ran_out else ""
    if not top:
        return "No file with that name was found." + note
    lines = []
    for number, (changed, path) in enumerate(top, 1):
        day = datetime.fromtimestamp(changed)
        folder = os.path.basename(os.path.dirname(path))
        lines.append(f"{number}. {os.path.basename(path)} (folder {folder}, {day.day} {day:%B %Y})")
        if ctx is not None:                     # the side panel's list
            ctx.send({"type": "tool_call", "name": f"found {number}: {os.path.basename(path)}", "ms": 0})
    return (f"{len(found)} found, newest first. Say only the first three. To open one, call "
            f"open_path with its file name.{note}\n" + "\n".join(lines))


TOOLS = [
    Tool(
        name="find_file", group="files", risk="read", icon="pc", func=find_file, wants_ctx=True,
        description="Find files by name in the user's folders, newest first. Names only.",
        parameters={"type": "object", "properties": {
            "query": {"type": "string", "maxLength": 100, "description": "words in the file name"},
            "kind": {"type": "string", "enum": ["any", *KINDS]}}},
        describe=lambda a: "Look for a file",
        # A downloaded file's name is chosen by a website, so it is outside text. It is also personal.
        untrusted_output=True, private=True, source=lambda a: "file names",
    ),
]

"""secrets/resume.json: the only facts DAS may use about you for jobs. You check and edit it.

{ "name", "headline", "location", "phone", "email", "linkedin", "github", "summary",
  "skills": {"group": ["skill", ...]},
  "can_cover": ["skills not on the resume that you can honestly defend", ...],
  "experience": [{"company", "roles": [], "intro", "bullets": []}],
  "projects": [{"title", "link", "bullets": []}],
  "education": [], "certifications": [] }
"""

import json

from backend import config
from backend.tools.base import ToolError


def load():
    try:
        data = json.loads(config.RESUME_FILE.read_text(encoding="utf-8-sig"))
        assert isinstance(data["skills"], dict) and isinstance(data["experience"], list)
        assert data["name"] and isinstance(data.get("projects", []), list)
    except FileNotFoundError:
        raise ToolError("There is no resume.json yet. Run: python -m backend.jobs.import_resume") from None
    except (OSError, ValueError, KeyError, TypeError, AssertionError):
        raise ToolError("secrets/resume.json could not be read. Check it is valid.") from None
    return data


def bullets(data):
    """{"e0b1": text, "p1b0": text}: experience and project bullets by id."""
    found = {}
    for letter, part in (("e", "experience"), ("p", "projects")):
        for i, block in enumerate(data.get(part, [])):
            for j, text in enumerate(block.get("bullets", [])):
                found[f"{letter}{i}b{j}"] = text
    return found


def skill_list(data):
    return [skill for group in data["skills"].values() for skill in group]


def lines(data):
    """The resume as separate lines, for matching by meaning."""
    found = [data.get("summary", "")] + [block.get("intro", "") for block in data["experience"]]
    found += list(bullets(data).values())
    found += [f"{group}: {', '.join(items)}" for group, items in data["skills"].items()]
    if data.get("can_cover"):
        found.append(", ".join(data["can_cover"]))
    return [line for line in found if line.strip()]


def all_text(data):
    """Everything you can stand behind (no contact details)."""
    extra = [data.get("headline", "")] + [block.get("title", "") for block in data.get("projects", [])]
    extra += [role for block in data["experience"] for role in block.get("roles", [])]
    extra += data.get("education", []) + data.get("certifications", [])
    return "\n".join(lines(data) + extra)

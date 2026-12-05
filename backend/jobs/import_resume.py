"""One time:  python -m backend.jobs.import_resume

Reads secrets/resume.pdf into secrets/resume.json. CHECK THE RESULT: a PDF has no real
structure, so lines can land in the wrong place. An existing resume.json is never replaced.
Nothing is sent anywhere.
"""

import json
import re

from backend import config

_HEADINGS = {"SUMMARY": "summary", "TECHNICAL SKILLS": "skills", "SKILLS": "skills",
             "WORK EXPERIENCE": "experience", "EXPERIENCE": "experience", "PROJECTS": "projects",
             "EDUCATION & CERTIFICATIONS": "education", "EDUCATION": "education"}
_DATES = re.compile(r"\b(19|20)\d\d\b.*(–|-|Present)|\b(19|20)\d\d$")


def _is_bullet(line):
    return bool(line) and (line[0] in "•▪●■◦" or "" <= line[0] <= "")   # Word's symbol font


def split_list(text):
    """"a, b (c, d), e" -> ["a", "b (c, d)", "e"]"""
    parts, depth, current = [], 0, ""
    for char in text:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            parts.append(current)
            current = ""
        else:
            current += char
    return [part.strip() for part in parts + [current] if part.strip()]


def _sections(text):
    found = {"header": []}
    current = "header"
    for line in (line.strip() for line in text.split("\n")):
        if line in _HEADINGS:
            current = _HEADINGS[line]
            found[current] = []
        elif line:
            found[current].append(line)
    return found


def _add_bullet_line(block, line):
    """True if the line was a bullet or the rest of one."""
    if _is_bullet(line):
        block["bullets"].append(line[1:].strip())
    elif block["bullets"] and not block["bullets"][-1].endswith("."):
        block["bullets"][-1] += " " + line
    else:
        return False
    return True


def parse(text, links=()):
    parts = _sections(text)
    header = "\n".join(parts["header"])
    contacts = parts["header"][-1].split("|") if parts["header"] else []
    first = parts["header"][0] if parts["header"] else ""
    name_end = re.search(r"(?<=[a-z])(?=[A-Z]{2}|AI\b)", first)        # name and headline run together
    data = {
        "name": first[:name_end.start()].strip() if name_end else first,
        "headline": first[name_end.start():].strip() if name_end else "",
        "location": contacts[0].strip() if contacts else "",
        "phone": next((c.strip() for c in contacts if re.search(r"\+?\d[\d ]{8,}", c)), ""),
        "email": next(iter(re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", header)), ""),
        "linkedin": next((u for u in links if "linkedin.com/in/" in u), ""),
        "github": next((u for u in links if re.fullmatch(r"https://github\.com/[^/]+/?", u)), ""),
        "summary": " ".join(parts.get("summary", [])),
        "skills": {}, "can_cover": [], "experience": [], "projects": [], "education": [], "certifications": [],
    }

    group = None
    joined = []
    for line in parts.get("skills", []):
        if ":" in line:
            joined.append(line)
        elif joined:
            joined[-1] += " " + line
    for line in joined:
        group, rest = line.split(":", 1)
        data["skills"][group.strip()] = split_list(rest)

    for line in parts.get("experience", []):
        block = data["experience"][-1] if data["experience"] else None
        if block and _add_bullet_line(block, line):
            continue
        if "|" in line:
            data["experience"].append({"company": line, "roles": [], "intro": "", "bullets": []})
        elif block and _DATES.search(line):
            block["roles"].append(line)
        elif block:
            block["intro"] = f"{block['intro']} {line}".strip()

    for line in parts.get("projects", []):
        block = data["projects"][-1] if data["projects"] else None
        if block and _add_bullet_line(block, line):
            continue
        if block and not block["bullets"]:               # the header went on to a second line
            block["title"] += " " + line
        else:
            data["projects"].append({"title": line, "link": "", "bullets": []})
    for block in data["projects"]:
        pieces = [p.strip() for p in block["title"].split("|")]
        if pieces and "github.com/" in pieces[-1]:
            block["link"] = "https://" + pieces.pop().removeprefix("https://")
        block["title"] = " | ".join(pieces)

    for line in parts.get("education", []):
        if line.startswith("Certifications:"):
            data["certifications"] = [c.strip() for c in line.split(":", 1)[1].split("|")]
        else:
            data["education"].append(line)
    return data


def read_pdf(path):
    from pypdf import PdfReader
    reader = PdfReader(path)
    text = "\n".join(page.extract_text() for page in reader.pages)
    links = []
    for page in reader.pages:
        for note in page.get("/Annots") or []:
            uri = note.get_object().get("/A", {}).get("/URI")
            if uri:
                links.append(str(uri))
    return text, links


def main():
    if config.RESUME_FILE.exists():
        raise SystemExit(f"[DAS] {config.RESUME_FILE} already exists. It was NOT replaced.")
    if not config.RESUME_PDF.exists():
        raise SystemExit(f"[DAS] There is no {config.RESUME_PDF}.")
    data = parse(*read_pdf(config.RESUME_PDF))
    config.RESUME_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    counts = (f"{len(data['skills'])} skill groups, {len(data['experience'])} jobs, "
              f"{len(data['projects'])} projects")
    print(f"[DAS] Wrote {config.RESUME_FILE} ({counts}). Check it, and add to \"can_cover\" any skill you "
          "can honestly defend.")


if __name__ == "__main__":
    main()

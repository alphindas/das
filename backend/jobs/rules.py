"""Your resume rules, held in code. Used on EVERY generated text: bullets, summary, email,
LinkedIn message.

- no skill that is not in "skills" or "can_cover" (or already on your resume)
- never React, never a programming language other than Python and C
- no number that is not in the source
- no CGPA
- "oil and gas" is written "enterprise"

Limit: only skills in score.SKILLS can be spotted. Read the files before you use them.
"""

import re

from backend.jobs import resume, score

BANNED = ("React", "Java", "JavaScript", "TypeScript", "C++", "C#", "Go", "Rust", "Ruby", "PHP", "Scala",
          "Kotlin", "Swift", "MATLAB", "Perl")
MY_LANGUAGES = ("Python", "C")
_OIL = re.compile(r"\boil\s*(?:and|&)\s*gas(?:\s+enterprise)?\b", re.IGNORECASE)
_CGPA = re.compile(r"\bc?gpa\b", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")


def reword(text):
    text = _OIL.sub("enterprise", text or "")
    return re.sub(r"\b(enterprise)(\s+enterprise)+\b", r"\1", text, flags=re.IGNORECASE)


def allowed_skills(data):
    return set(score.skills_in(resume.all_text(data))) | set(MY_LANGUAGES)


def numbers(text):
    return {found.replace(",", "") for found in _NUMBER.findall(text or "")}


def problems(text, data, source, ignore=()):
    """Why this text breaks a rule ([] if it does not). source: the text its numbers must
    come from. ignore: the job's own company name and title."""
    for name in ignore:
        if name:
            text = re.sub(re.escape(name), " ", text, flags=re.IGNORECASE)
    found = []
    mentioned = score.skills_in(text)
    banned = [name for name in mentioned if name in BANNED]
    if banned:
        found.append(f"names {', '.join(banned)}")
    unknown = [name for name in mentioned if name not in BANNED and name not in allowed_skills(data)]
    if unknown:
        found.append(f"claims a skill you do not have: {', '.join(unknown)}")
    new = numbers(text) - numbers(source)
    if new:
        found.append(f"has a number that is not in the source: {', '.join(sorted(new))}")
    if _CGPA.search(text):
        found.append("mentions CGPA")
    return found


def clean_message(text, data, source, ignore, label, report):
    """Drop the sentences that break a rule (line breaks are kept). Every drop is reported."""
    kept_lines = []
    for line in reword(text).split("\n"):
        kept = []
        for sentence in _SENTENCE.split(line):
            why = problems(sentence, data, source, ignore)
            if why:
                report.append(f"{label}: removed a sentence that {'; '.join(why)}: {sentence.strip()}")
            else:
                kept.append(sentence)
        if kept or not line.strip():
            kept_lines.append(" ".join(kept))
    return "\n".join(kept_lines).strip()

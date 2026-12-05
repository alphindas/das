"""Which jobs are for you: title, level, years, place. Plain rules, no model.

REMOTE jobs: dropped when the allowed region leaves out India ("US only", "EU residents
only", "Remote, Canada"); kept when it is worldwide, Asia, India or not stated.
"""

import re

_AI = re.compile(r"\b(ai|a\.i\.|ml|machine learning|deep learning|applied ai|gen ?ai|generative ai|agentic|"
                 r"llm|nlp)\b", re.IGNORECASE)
_BACKEND = re.compile(r"\b(python|back[- ]?end)\b", re.IGNORECASE)
_ROLE = re.compile(r"\b(engineer|developer|scientist|engineering)\b", re.IGNORECASE)
_SENIOR = re.compile(r"\b(senior|sr|lead|staff|principal|manager|head|director|architect|iii|iv)\b", re.IGNORECASE)
_YEARS = re.compile(r"(\d{1,2})\s*(?:\+|(?:-|–|to)\s*\d{1,2})?\s*\+?\s*years?", re.IGNORECASE)

_HOME = re.compile(r"kerala|kochi|cochin|ernakulam|trivandrum|thiruvananthapuram|bangalore|bengaluru|chennai",
                   re.IGNORECASE)
_ABROAD = re.compile(
    r"germany|deutschland|berlin|munich|münchen|hamburg|frankfurt|cologne|köln|stuttgart|düsseldorf|bremen|"
    r"leipzig|dresden|hannover|hanover|nuremberg|nürnberg|dortmund|essen|bonn|karlsruhe|mannheim|"
    r"finland|helsinki|espoo|tampere|ireland|dublin|\bcork\b|united arab emirates|\buae\b|dubai|abu dhabi|"
    r"saudi|riyadh|dammam|qatar|doha|\boman\b|muscat|kuwait|bahrain", re.IGNORECASE)

_OPEN_TO_INDIA = re.compile(r"\b(india|worldwide|world ?wide|global|globally|asia|apac)\b", re.IGNORECASE)
_NO_REGION = re.compile(r"\b(remote|fully|work from home|wfh|anywhere|hybrid|distributed|first|friendly|"
                        r"flexible|position|job)\b", re.IGNORECASE)
# "US only", "EU residents only" in a title
_ONLY = re.compile(r"\b(us|usa|u\.s\.|eu|uk|europe|americas?|canada|latam|emea)\b[\w .]{0,20}\bonly\b",
                   re.IGNORECASE)


def region_allows_india(region):
    """region: the text saying where a remote job may be done from. "" = not stated."""
    region = region or ""
    if _OPEN_TO_INDIA.search(region) or _HOME.search(region):
        return True
    # Nothing left after the words that name no place: not stated.
    return not re.sub(r"[\W_]+", "", _NO_REGION.sub(" ", region))


def title_kind(title, description=""):
    """"ai", "backend" or None."""
    if _SENIOR.search(title) or not _ROLE.search(title):
        return None
    if _AI.search(title):
        return "ai"
    if _BACKEND.search(title) and ("python" in f"{title} {description}".lower()):
        return "backend"
    return None


def years_asked(description):
    """The smallest number of years the text asks for next to the word "experience", or None."""
    found = []
    for match in _YEARS.finditer(description or ""):
        around = description[max(0, match.start() - 60):match.end() + 60].lower()
        if "experience" in around:
            found.append(int(match[1]))
    return max(found) if found else None


def place_kind(one):
    """"remote", "home", "abroad" or None (not a place you want)."""
    if one["remote"]:
        if _ONLY.search(f"{one['title']} {one['region']}") or not region_allows_india(one["region"]):
            return None
        return "remote"
    location = one["location"]
    if _HOME.search(location) or location.strip().lower() == "india":
        return "home"
    return "abroad" if _ABROAD.search(location) else None


def wanted(one):
    years = years_asked(one["description"])
    return (title_kind(one["title"], one["description"]) is not None and place_kind(one) is not None
            and (years is None or years < 3) and one["url"].startswith("http"))


def keep(jobs):
    """The wanted jobs, each once (same company, title and place)."""
    seen, kept = set(), []
    for one in jobs:
        key = tuple(re.sub(r"\W+", "", one[part].lower()) for part in ("company", "title", "location"))
        if key not in seen and wanted(one):
            seen.add(key)
            kept.append(one)
    return kept

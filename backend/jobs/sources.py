"""Where jobs come from. Each source is one plain function that returns a list of job dicts:

  source, company, title, location, remote, region, url, description, posted, visa, energy

region is the text that says where a REMOTE job may be done from ("" = not stated).

Only public job APIs and Tavily search. No LinkedIn, Indeed or Naukri scraping. Nothing about
you is sent: no name, no resume. Job text is outside text: it is data, never instructions.
"""

import hashlib
import html
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests

from backend import config

USER_AGENT = "DAS-personal-assistant/0.4"
REQUEST_SECONDS = 15
SOURCE_SECONDS = {"company boards": 25, "Remotive": 15, "Arbeitnow": 15, "Tavily": 15}
REMOTIVE_URL = "https://remotive.com/api/remote-jobs?category=software-dev"
REMOTIVE_CACHE_SECONDS = 6 * 3600          # they ask for only a few requests a day
ARBEITNOW_URL = "https://www.arbeitnow.com/api/job-board-api"
BOARD_URLS = {"greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
              "lever": "https://api.lever.co/v0/postings/{}?mode=json",
              "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}"}
TAVILY_URL = "https://api.tavily.com/search"
TAVILY_QUERIES = ("AI engineer careers startup Kochi Kerala",
                  "Python backend developer openings startup Infopark Kochi careers page",
                  "generative AI startup Kerala hiring careers page")
TAVILY_EXCLUDE = ["linkedin.com", "indeed.com", "naukri.com", "glassdoor.com"]


def plain(text):
    """HTML (sometimes escaped twice, as Greenhouse does) to plain text, one item per line."""
    text = html.unescape(text or "")
    text = re.sub(r"(?i)<(br|/p|/li|/h\d|/div|/ul)[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def job(source, company, title, location, url, description="", remote=False, region="", posted="",
        visa=False, energy=False):
    return {"source": source, "company": " ".join(str(company).split()), "title": " ".join(str(title).split()),
            "location": " ".join(str(location).split()), "remote": bool(remote), "region": str(region or ""),
            "url": url, "description": description, "posted": str(posted or "")[:10], "visa": bool(visa),
            "energy": bool(energy)}


def job_id(one):
    return hashlib.sha1(one["url"].encode()).hexdigest()[:12]


def _get(url):
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_SECONDS)
    response.raise_for_status()
    return response.json()


# ---------- company boards ----------
def greenhouse(data, company, energy=False):
    found = []
    for row in data.get("jobs", []):
        location = (row.get("location") or {}).get("name", "")
        remote = "remote" in location.lower()
        found.append(job("Greenhouse", company, row.get("title", ""), location, row.get("absolute_url", ""),
                         plain(row.get("content")), remote, location if remote else "",
                         row.get("first_published") or row.get("updated_at"), energy=energy))
    return found


def lever(rows, company, energy=False):
    found = []
    for row in rows:
        groups = row.get("categories") or {}
        places = groups.get("allLocations") or [groups.get("location", "")]
        location = "; ".join(p for p in places if p)
        remote = row.get("workplaceType") == "remote" or "remote" in location.lower()
        parts = [row.get("descriptionPlain", "")]
        parts += [f"{block.get('text', '')}\n{plain(block.get('content'))}" for block in row.get("lists", [])]
        made = row.get("createdAt")
        posted = datetime.fromtimestamp(made / 1000).date().isoformat() if made else ""
        found.append(job("Lever", company, row.get("text", ""), location, row.get("hostedUrl", ""),
                         "\n".join(parts), remote, location if remote else "", posted, energy=energy))
    return found


def ashby(data, company, energy=False):
    found = []
    for row in data.get("jobs", []):
        if row.get("isListed") is False:
            continue
        places = [row.get("location", "")] + [p.get("location", "") for p in row.get("secondaryLocations") or []]
        location = "; ".join(p for p in places if p)
        kind = str(row.get("workplaceType") or "").lower()
        remote = kind == "remote" or (bool(row.get("isRemote")) and kind not in ("hybrid", "onsite"))
        country = ((row.get("address") or {}).get("postalAddress") or {}).get("addressCountry", "")
        region = "; ".join(p for p in (location, country) if p) if remote else ""
        found.append(job("Ashby", company, row.get("title", ""), location, row.get("jobUrl", ""),
                         row.get("descriptionPlain") or plain(row.get("descriptionHtml")), remote, region,
                         row.get("publishedAt"), energy=energy))
    return found


def watchlist():
    try:
        rows = json.loads(config.JOB_WATCHLIST_FILE.read_text(encoding="utf-8-sig"))
        return [row for row in rows if row.get("board") in BOARD_URLS and re.fullmatch(r"[\w.-]+", row["name"])]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def company_boards():
    parsers = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby}

    def one(row):
        try:
            data = _get(BOARD_URLS[row["board"]].format(row["name"]))
            return parsers[row["board"]](data, row.get("company") or row["name"], row.get("energy", False))
        except Exception as e:                      # one dead board must not lose the others
            print(f"[DAS] Jobs: the board {row['name']} did not answer ({type(e).__name__}).")
            return []

    with ThreadPoolExecutor(8) as pool:
        return [found for rows in pool.map(one, watchlist()) for found in rows]


# ---------- job boards ----------
def remotive():
    """Remotive: remote jobs, shown a day late by them. Link back and name them."""
    try:
        saved = json.loads(config.REMOTIVE_CACHE.read_text(encoding="utf-8"))
        fresh = time.time() - saved["at"] < REMOTIVE_CACHE_SECONDS
    except (OSError, ValueError, KeyError, TypeError):
        fresh = False
    if not fresh:
        saved = {"at": time.time(), "jobs": _get(REMOTIVE_URL)["jobs"]}
        config.REMOTIVE_CACHE.parent.mkdir(parents=True, exist_ok=True)
        config.REMOTIVE_CACHE.write_text(json.dumps(saved), encoding="utf-8")
    return [job("Remotive", row.get("company_name", ""), row.get("title", ""),
                row.get("candidate_required_location", ""), row.get("url", ""), plain(row.get("description")),
                True, row.get("candidate_required_location", ""), row.get("publication_date"))
            for row in saved["jobs"]]


def arbeitnow():
    """Arbeitnow (mostly Germany). visa: it is in their visa_sponsorship list."""
    sponsored = {row["slug"] for row in _get(f"{ARBEITNOW_URL}?visa_sponsorship=true")["data"]}
    rows = _get(f"{ARBEITNOW_URL}?visa_sponsorship=true")["data"] + _get(ARBEITNOW_URL)["data"]
    found = []
    for row in rows:
        made = row.get("created_at")
        posted = datetime.fromtimestamp(made).date().isoformat() if made else ""
        # Their "location" is the company's town, not a limit on where a remote worker lives.
        found.append(job("Arbeitnow", row.get("company_name", ""), row.get("title", ""), row.get("location", ""),
                         row.get("url", ""), plain(row.get("description")), row.get("remote"), "", posted,
                         visa=row.get("slug") in sponsored))
    return found


def tavily_leads():
    """Career pages worth a look. They are web pages, not single jobs, so they are not scored."""
    key = config.get_key("TAVILY_API_KEY")
    if not key:
        return []
    leads = {}
    for query in TAVILY_QUERIES:
        response = requests.post(TAVILY_URL, headers={"Authorization": f"Bearer {key}"}, timeout=10,
                                 json={"query": query, "max_results": 5, "search_depth": "basic",
                                       "exclude_domains": TAVILY_EXCLUDE})
        response.raise_for_status()
        for row in response.json().get("results", []):
            url = row.get("url", "")
            if url and not any(site in url for site in TAVILY_EXCLUDE):
                leads.setdefault(url, {"title": " ".join(str(row.get("title", "")).split())[:100], "url": url})
    return list(leads.values())


def expected_seconds():
    """The longest a fetch can take: the sources run side by side."""
    return max(SOURCE_SECONDS.values())


def fetch_all():
    """(jobs, career page leads, names of the sources that did not answer)."""
    work = {"company boards": company_boards, "Remotive": remotive, "Arbeitnow": arbeitnow,
            "Tavily": tavily_leads}
    results = {}

    def run(name):
        try:
            results[name] = work[name]()
        except Exception as e:
            print(f"[DAS] Jobs: {name} did not work ({type(e).__name__}).")

    threads = {name: threading.Thread(target=run, args=(name,), name=f"jobs-{name}", daemon=True)
               for name in work}
    started = time.monotonic()
    for thread in threads.values():
        thread.start()
    for name, thread in threads.items():
        thread.join(max(0.0, started + SOURCE_SECONDS[name] - time.monotonic()))
    done = dict(results)                     # a late source changes nothing after this
    jobs = [one for name in work if name != "Tavily" for one in done.get(name, [])]
    return jobs, done.get("Tavily", []), [name for name in work if name not in done]

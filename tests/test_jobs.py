"""The job agent. Job boards, the e5 model and Groq are fakes; the resume is made up."""

import csv
import json
import time

import numpy as np
import pytest
from pypdf import PdfReader

from backend import config
from backend.jobs import filters, find, import_resume, pdf, resume, rules, score, sources, tailor, tracker
from backend.memory import embed
from backend.storage import everyday_db
from backend.tools.executor import Executor, ToolContext

RESUME = {
    "name": "Test Person", "headline": "AI Engineer", "location": "Kochi, India", "phone": "+91 90000 00000",
    "email": "test@example.com", "linkedin": "https://linkedin.com/in/test-person",
    "github": "https://github.com/test-person",
    "summary": "AI Engineer building RAG systems in Python for oil and gas enterprise clients, with 90.8% recall.",
    "skills": {"Languages": ["Python", "SQL", "FastAPI"], "LLM": ["RAG", "LangGraph"]},
    "can_cover": ["Kubernetes"],
    "experience": [{"company": "Acme | Kochi", "roles": ["AI Engineer 2026"], "intro": "",
                    "bullets": ["Built a RAG pipeline with 90.8% recall at 20 ms.",
                                "Built FastAPI services for 4 document types."]}],
    "projects": [{"title": "Bot | Python", "link": "", "bullets": ["Wrote 356 tests."]}],
    "education": ["B.Tech Computer Science 2022 – 2026", "CGPA 8.1"], "certifications": ["Deep Learning"],
}


@pytest.fixture
def my_resume():
    config.RESUME_FILE.write_text(json.dumps(RESUME), encoding="utf-8")
    return resume.load()


@pytest.fixture(autouse=True)
def no_model(monkeypatch):
    monkeypatch.setattr(embed, "vectors", lambda texts, kind="query": None)


def one_job(url="https://x.example/1", title="AI Engineer", company="Globex", **more):
    made = sources.job("Test", company, title, more.pop("location", "Bangalore"), url,
                       more.pop("description", "We need Python, RAG and Docker experience."), **more)
    return made


# ---------- which jobs ----------
@pytest.mark.parametrize("region", ["US only", "USA", "United States", "EU residents only", "Europe",
                                    "Remote, Canada", "Anywhere in the US", "EMEA", "Remote (Germany)"])
def test_a_remote_job_closed_to_india_is_dropped(region):
    assert not filters.wanted(one_job(remote=True, region=region, location=region))


@pytest.mark.parametrize("region", ["", "Remote", "Worldwide", "Anywhere", "Asia", "India", "APAC",
                                    "Europe, India", "Fully remote", "Global"])
def test_a_remote_job_open_to_india_or_not_saying_is_kept(region):
    assert filters.wanted(one_job(remote=True, region=region, location=region))


def test_a_us_only_title_beats_an_empty_region():
    assert not filters.wanted(one_job(title="AI Engineer (US only)", remote=True))


def test_remotive_candidate_location_is_the_region(monkeypatch):
    rows = [{"company_name": "A", "title": "AI Engineer", "url": f"https://r.example/{n}", "description": "Python",
             "candidate_required_location": place} for n, place in enumerate(["USA Only", "Worldwide"])]
    calls = []
    monkeypatch.setattr(sources, "_get", lambda url: calls.append(url) or {"jobs": rows})
    assert [j["region"] for j in filters.keep(sources.remotive())] == ["Worldwide"]
    sources.remotive()
    assert len(calls) == 1                                  # cached: their rate rule


def test_title_level_years_and_place():
    assert filters.wanted(one_job(title="Machine Learning Engineer"))
    assert filters.wanted(one_job(title="Backend Developer", description="Python and SQL"))
    assert not filters.wanted(one_job(title="Backend Developer", description="Java"))
    assert not filters.wanted(one_job(title="Senior AI Engineer"))
    assert not filters.wanted(one_job(title="AI Sales Executive"))
    assert not filters.wanted(one_job(description="5+ years of experience in ML"))
    assert filters.wanted(one_job(description="0-2 years of experience"))
    assert filters.wanted(one_job(location="Berlin")) and not filters.wanted(one_job(location="Tokyo"))
    assert not filters.wanted(one_job(location="Pune, India"))
    assert len(filters.keep([one_job(), one_job(url="https://x.example/2")])) == 1


def test_the_board_formats():
    made = sources.greenhouse({"jobs": [{"title": "AI Engineer", "location": {"name": "Remote, United States"},
                                         "absolute_url": "https://g.example", "content": "&lt;p&gt;Python&lt;/p&gt;"}]}, "G")
    assert made[0]["description"] == "Python" and made[0]["remote"] and not filters.wanted(made[0])
    made = sources.lever([{"text": "AI Engineer", "hostedUrl": "https://l.example", "workplaceType": "remote",
                           "categories": {"location": "India"}, "createdAt": 1790000000000,
                           "lists": [{"text": "Needs", "content": "<li>RAG</li>"}]}], "L")
    assert filters.wanted(made[0]) and "RAG" in made[0]["description"]
    made = sources.ashby({"jobs": [{"title": "AI Engineer", "location": "San Francisco", "isRemote": True,
                                    "workplaceType": "Hybrid", "jobUrl": "https://a.example"}]}, "A")
    assert not made[0]["remote"] and not filters.wanted(made[0])


def test_one_broken_and_one_slow_source_do_not_stop_the_rest(monkeypatch):
    monkeypatch.setattr(sources, "company_boards", lambda: [one_job()])
    monkeypatch.setattr(sources, "remotive", lambda: 1 / 0)
    monkeypatch.setattr(sources, "arbeitnow", lambda: time.sleep(2) or [])
    monkeypatch.setattr(sources, "tavily_leads", lambda: [])
    monkeypatch.setitem(sources.SOURCE_SECONDS, "Arbeitnow", 0.2)
    jobs, leads, failed = sources.fetch_all()
    assert len(jobs) == 1 and failed == ["Remotive", "Arbeitnow"]


# ---------- scoring ----------
def test_score_order_reasons_and_missing_words(my_resume):
    good = {**one_job(), "id": "a", "description": "Python, RAG, FastAPI and LangGraph."}
    poor = {**one_job(), "id": "b", "description": "Rust, Kafka and Spark."}
    scored, used_model = score.score_all([poor, good], my_resume)
    assert [j["id"] for j in scored] == ["a", "b"] and not used_model
    assert scored[1]["missing"] == ["Rust", "Kafka", "Spark"]
    assert "you have 4 of 4 skills it names" in scored[0]["reasons"]
    assert 0 <= scored[1]["score"] < scored[0]["score"] <= 100


def test_the_meaning_part_uses_the_model(my_resume, monkeypatch):
    monkeypatch.setattr(embed, "vectors", lambda texts, kind="query": np.tile([1.0, 0.0], (len(texts), 1)))
    scored, used_model = score.score_all([{**one_job(), "id": "a",
                                           "description": "You will build RAG systems in Python every day."}], my_resume)
    assert used_model and scored[0]["score"] >= 90


# ---------- the tracker and "job N" ----------
def found(*jobs_):
    made = [{**j, "id": sources.job_id(j), "score": 80, "reasons": [], "missing": []} for j in jobs_]
    tracker.save(made)
    return made


def test_a_new_search_changes_the_list_and_an_old_number_is_never_silently_another_job(my_resume, monkeypatch):
    results = iter([[one_job(company="Globex")], [one_job("https://x.example/9", company="Initech")], []])
    monkeypatch.setattr(sources, "fetch_all", lambda: (next(results), [], []))
    asked = []
    ctx = ToolContext(ask_approval=lambda question, *a: asked.append(question) or False)
    monkeypatch.setattr(tailor, "prepare", lambda job: pytest.fail("said no, so Groq must not be called"))

    find.run()
    assert tracker.shown_job(1)["company"] == "Globex"
    tracker.save([{**tracker.shown_job(1), "id": "zzz", "url": "u", "score": 99}])      # a better score later
    assert tracker.shown_job(1)["company"] == "Globex"          # not re-sorted
    find.run()
    assert tracker.shown_job(1)["company"] == "Initech"
    Executor().run_call("prepare_application", '{"job": 1}', ctx)
    assert asked == ["Prepare an application for AI Engineer at Initech?"]       # it names the job
    find.run()                                                  # nothing found: the list stays
    assert tracker.shown_job(1)["company"] == "Initech" and tracker.shown_job(2) is None
    assert "no job 2" in Executor().run_call("prepare_application", '{"job": 2}', ctx)


def test_applied_makes_one_follow_up_reminder_and_a_safe_csv():
    made = found(one_job(company="=HYPERLINK(1)"))
    tracker.show([made[0]["id"]])
    ctx = ToolContext()
    out = Executor().run_call("update_job", '{"job": 1, "status": "applied"}', ctx)
    assert "follow-up reminder" in out
    Executor().run_call("update_job", '{"job": 1, "status": "applied"}', ctx)
    alerts = everyday_db.alerts("pending")
    assert len(alerts) == 1 and "follow up" in alerts[0]["text"]
    with open(config.JOBS_DIR / "tracker.csv", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["status"] == "applied" and rows[0]["company"].startswith("'=")
    tracker.save(made)                                          # found again by a later search
    assert tracker.get(made[0]["id"])["status"] == "applied"


def test_find_jobs_says_looking_now_before_fetching(my_resume, monkeypatch):
    events = []
    monkeypatch.setattr(sources, "fetch_all", lambda: events.append("fetch") or ([one_job()], [], []))
    ctx = ToolContext()
    ctx.speak = events.append
    out = Executor().run_call("find_jobs", "{}", ctx)
    assert events[:2] == [f"Looking now, about {sources.expected_seconds()} seconds.", "fetch"]
    assert events[2].startswith("I found 1 matching") and ctx.end_reply
    assert "https://x.example/1" in ctx.full_caption and "Globex" not in out


def test_job_tools_are_for_the_big_model_only():
    small = {s["function"]["name"] for s in Executor().schemas("small")}
    big = {s["function"]["name"] for s in Executor().schemas("big")}
    names = {"find_jobs", "list_jobs", "prepare_application", "update_job"}
    assert names <= big and not names & small


# ---------- resume import ----------
def test_the_pdf_text_becomes_facts():
    text = ("Test PersonAI Engineer | RAG\nKochi | +91 90000 00000 | t@example.com\nSUMMARY\nBuilds things.\n"
            "TECHNICAL SKILLS\nLanguages: Python, APIs (REST,\nSOAP), SQL\nWORK EXPERIENCE\nAcme | Kochi\n"
            "AI Engineer Jun 2026 – Present\n\x7f Built a thing that\nworks.\n\x7f Fixed it.\nPROJECTS\n"
            "Bot | Python | github.com/t/bot\n• Wrote it.\nOther | Go\n• Did it.\nEDUCATION\nB.Tech 2026")
    data = import_resume.parse(text, ["https://linkedin.com/in/t", "https://github.com/t"])
    assert (data["name"], data["headline"]) == ("Test Person", "AI Engineer | RAG")
    assert data["skills"]["Languages"] == ["Python", "APIs (REST, SOAP)", "SQL"]
    assert data["experience"][0]["bullets"] == ["Built a thing that works.", "Fixed it."]
    assert [p["title"] for p in data["projects"]] == ["Bot | Python", "Other | Go"]
    assert data["projects"][0]["link"] == "https://github.com/t/bot" and data["github"] == "https://github.com/t"


# ---------- tailoring and the rules ----------
BAD = "Used React and Java with Snowflake and Terraform to get 99% on CGPA for oil and gas."
REPLY = {
    "summary": "Expert in React with 12 years for oil and gas.",
    "bullets": [{"id": "e0b0", "text": "Built a RAG pipeline with 99% recall."},
                {"id": "e0b1", "text": "Built FastAPI services in TypeScript for 4 document types."},
                {"id": "p0b0", "text": "Wrote 356 tests for oil and gas users."},
                {"id": "e9b9", "text": "Invented."}],
    "email_subject": "AI Engineer: 10 years of Java",
    "email": "I build RAG systems in Python.\nI know React well. My CGPA is high. I know Terraform. "
             "I cut costs by 50%. I know C and Python. I served oil and gas clients.",
    "linkedin": "Hello, I build RAG in Python. I also write Rust.",
}


def the_job():
    return {**one_job(description="Python, RAG, Kubernetes, Terraform and React."), "id": "abcdef123456"}


def test_every_rule_is_applied_to_every_text(my_resume):
    doc, subject, email, linkedin, _, report = tailor.check(REPLY, my_resume, the_job())
    bullets = dict(item for block in doc["experience"] + doc["projects"] for item in block["bullets"])
    assert bullets["e0b0"] == "Built a RAG pipeline with 90.8% recall at 20 ms."       # invented number
    assert bullets["e0b1"] == "Built FastAPI services for 4 document types."          # TypeScript
    assert bullets["p0b0"] == "Wrote 356 tests for enterprise users." and "e9b9" not in bullets
    assert doc["summary"] == "AI Engineer building RAG systems in Python for enterprise clients, with 90.8% recall."
    assert email == "I build RAG systems in Python.\nI know C and Python. I served enterprise clients."
    assert linkedin == "Hello, I build RAG in Python."
    assert subject == "Application for AI Engineer"
    everything = json.dumps(doc) + subject + email + linkedin
    for banned in ("React", "TypeScript", "Rust", "CGPA", "oil and gas", "99%", "Terraform"):
        assert banned not in everything, banned
    assert doc["skills"]["Programming Languages"] == ["Python", "C"] and doc["skills"]["Also"] == ["Kubernetes"]
    assert len(report) >= 8
    assert rules.problems(BAD, my_resume, "")


@pytest.mark.parametrize("energy", [True, False])
def test_oil_and_gas_stays_only_for_an_energy_company(my_resume, energy):
    """The flag goes the whole way: watch list -> tracker -> request, PDF, email, LinkedIn."""
    made = found(one_job(company="Cognite", energy=energy))
    job = tracker.get(made[0]["id"])
    assert score.is_energy(job) is energy
    request = tailor.messages(my_resume, job)[0]["content"]
    assert ("keep the words 'oil and gas'" in request) is energy
    assert ("'enterprise' instead of 'oil and gas'" in request) is not energy
    reply = {"email": "I served oil and gas clients.", "linkedin": "I know oil and gas data."}
    result = tailor.prepare(job, ask=lambda messages: json.dumps(reply))
    pdf_text = PdfReader(result["folder"] / "resume.pdf").pages[0].extract_text()
    texts = [" ".join(pdf_text.split()), result["email"],
             (result["folder"] / "linkedin.txt").read_text(encoding="utf-8")]
    for text in texts:
        assert ("oil and gas" in text) is energy, text
    for text in texts[1:]:
        assert ("enterprise" in text) is not energy, text


def test_the_request_has_no_contact_details_and_marks_the_posting_as_data(my_resume):
    sent = json.dumps(tailor.messages(my_resume, the_job()))
    for private in ("Test Person", "90000", "test@example.com", "linkedin.com/in", "github.com/test"):
        assert private not in sent, private
    assert "<<<DATA" in sent


def test_the_files_one_page_links_and_honest_match(my_resume):
    made = tailor.prepare(the_job(), ask=lambda request: json.dumps(REPLY))
    reader = PdfReader(made["folder"] / "resume.pdf")
    links = {str(a.get_object()["/A"]["/URI"]) for a in reader.pages[0].get("/Annots", [])}
    assert len(reader.pages) == 1
    assert {RESUME["linkedin"], RESUME["github"]} <= links
    assert made["missing"] == ["React", "Terraform"] and made["match"] == 60
    report = (made["folder"] / "report.txt").read_text(encoding="utf-8")
    assert "Keyword match: 60%" in report and "Bullets dropped to fit one page:\n- none" in report
    assert "Test Person" in (made["folder"] / "email.txt").read_text(encoding="utf-8")
    other = {**the_job(), "id": "999999999999"}
    assert tailor.folder_for(other) != made["folder"]                 # never overwrites another job


def test_the_font_stops_at_10_and_dropped_bullets_are_listed(my_resume):
    long = {**RESUME, "experience": [{**RESUME["experience"][0],
                                      "bullets": [f"Result number {n}. " + "Did useful work. " * 8 for n in range(40)]}]}
    config.RESUME_FILE.write_text(json.dumps(long), encoding="utf-8")
    made = tailor.prepare(the_job(), ask=lambda request: "{}")
    report = (made["folder"] / "report.txt").read_text(encoding="utf-8")
    assert min(pdf.SIZES) == 10 and "Font size: 10 pt" in report
    dropped = report.split("Bullets dropped to fit one page:")[1].split("Changes made")[0]
    assert "Result number" in dropped or "Wrote 356 tests" in dropped
    assert len(PdfReader(made["folder"] / "resume.pdf").pages) == 1


def test_a_daily_limit_moves_to_the_next_model():
    import groq
    import httpx

    from backend.brain import router

    tried = []

    class Client:
        def __init__(self):
            self.chat = self.completions = self

        def create(self, model, **kwargs):
            tried.append(model)
            assert "tools" not in kwargs
            if len(tried) == 1:
                response = httpx.Response(429, request=httpx.Request("POST", "http://x"))
                raise groq.RateLimitError("tokens per day (TPD) limit", response=response, body=None)
            message = type("M", (), {"content": "{}"})()
            return type("R", (), {"choices": [type("C", (), {"message": message})()]})()

    assert tailor.ask_groq([], client=Client(), limits=router.Limits(config.GROQ_LIMITS_FILE)) == "{}"
    assert len(tried) == 2 and tried[0] != tried[1]

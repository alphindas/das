"""Search, filter, score, save. Without voice:  python -m backend.jobs.find"""

import sys

from backend import config, net
from backend.jobs import filters, resume, score, sources, tracker

SHOWN = 10
LEADS_SHOWN = 5


def line(number, one):
    """One job on screen. The link and the source are always there (Remotive asks for both)."""
    text = (f"{number}. [{one['score']}] {one['title']}, {one['company']} ({one['location'] or 'place not stated'}) "
            f"via {one['source']}. {'; '.join(one['reasons'])}.")
    if one["missing"]:
        text += f" Missing: {', '.join(one['missing'][:6])}."
    return f"{text} {one['url']}"


def run():
    """Searches, scores, saves and SHOWS a new list (so "job 1" now means its first line).
    If nothing new is found, the list shown before stays."""
    my_resume = resume.load()                    # fail before fetching if it is missing
    jobs, leads, failed = sources.fetch_all()
    wanted = [{**one, "id": sources.job_id(one)} for one in filters.keep(jobs)]
    scored, used_model = score.score_all(wanted, my_resume)
    tracker.save(scored)
    top = []
    for one in scored:
        if tracker.get(one["id"])["status"] == "found":        # not ones you already acted on
            top.append(one)
        if len(top) == SHOWN:
            break
    if top:
        tracker.show([one["id"] for one in top])
    tracker.export_csv()
    print(f"[DAS] Jobs: {len(jobs)} fetched, {len(wanted)} match, {len(top)} shown"
          f"{', without ' + ', '.join(failed) if failed else ''}.")
    return {"top": top, "matched": len(wanted), "leads": leads[:LEADS_SHOWN], "failed": failed,
            "used_model": used_model}


def screen_text(found):
    parts = [line(number, one) for number, one in enumerate(found["top"], start=1)]
    if found["leads"]:
        parts.append("Career pages to check:")
        parts += [f"- {lead['title']}: {lead['url']}" for lead in found["leads"]]
    if found["failed"]:
        parts.append(f"No answer from: {', '.join(found['failed'])}.")
    if not found["used_model"]:
        parts.append("Scored without the meaning model.")
    return "\n".join(parts) or "No matching jobs."


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    net.install(config.PREFER_IPV4)
    print(screen_text(run()))

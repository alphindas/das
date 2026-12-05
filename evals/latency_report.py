"""Latency p50 / p95 from DAS's own log:  python -m evals.latency_report

Reads logs/latency.jsonl and prints Markdown tables: all turns, and turns since the IPv4 fix.
Nothing is sent anywhere. A turn without a value for a stage is left out of that stage only.
"""

import argparse
import json
from datetime import datetime

from backend import config
from backend.observability.latency import STAGES

IPV4_FIX = "2026-12-05T09:36:01"        # commit 514cd09
MEANING = {"wake": "wake-word scoring", "vad": "silence before DAS decides you finished",
           "stt": "speech to text", "llm_first_token": "model's first token", "tools": "tools (turns that used one)",
           "tts_first_audio": "speech to first audio", "total": "you stop talking -> first sound"}


def load(path):
    rows = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                datetime.fromisoformat(row["time"])
                rows.append(row)
            except (ValueError, KeyError, TypeError):
                continue                    # a half-written line
    except OSError:
        pass
    return rows


def percentile(values, share):
    """Linear interpolation between the two nearest values. share: 0.5 for p50, 0.95 for p95."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * share
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def stats(rows):
    """{stage: (n, p50, p95)}"""
    found = {}
    for stage in STAGES:
        values = [r[stage] for r in rows
                  if isinstance(r.get(stage), (int, float)) and (stage != "tools" or r.get("tool_calls"))]
        if values:
            found[stage] = (len(values), round(percentile(values, 0.5)), round(percentile(values, 0.95)))
    return found


def table(title, rows):
    if not rows:
        return f"**{title}**: no turns yet.\n"
    lines = [f"**{title}** ({len(rows)} turns, {rows[0]['time'][:10]} to {rows[-1]['time'][:10]})", "",
             "| Stage | Meaning | n | p50 ms | p95 ms |", "|---|---|---:|---:|---:|"]
    lines += [f"| {stage} | {MEANING[stage]} | {n} | {p50} | {p95} |" for stage, (n, p50, p95) in stats(rows).items()]
    return "\n".join(lines) + "\n"


def report(rows, fix=IPV4_FIX):
    rows = sorted(rows, key=lambda r: r["time"])
    return "\n".join([table("All turns since 2 December 2026", rows),
                      table(f"Turns since the IPv4 fix ({fix[:10]} {fix[11:16]})",
                            [r for r in rows if r["time"] >= fix])])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fix", default=IPV4_FIX, help="time of the IPv4 fix, YYYY-MM-DDTHH:MM:SS")
    args = parser.parse_args()
    print(report(load(config.LATENCY_LOG), args.fix))


if __name__ == "__main__":
    main()

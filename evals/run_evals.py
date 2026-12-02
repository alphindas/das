"""Tool-choice evals:  python -m evals.run_evals  [--runs 3]

For each command in evals/commands.jsonl, ask the real LLM (Groq, the real system prompt
and the real tool list) which tool it would call first, and compare with the expected one.
"none" means the right answer is to just talk.

IMPORTANT
- Tools are NEVER run. Only the model's first choice is looked at.
- These are TEXT-level evals: the command is given as text. They say nothing about speech
  recognition. STT accuracy (especially Malayalam) is measured in Phase 9.
- Each command is run several times (default 3), because the model is not deterministic.
  The report gives the mean accuracy and the lowest / highest of the runs.
"""

import argparse
import json
import time
from datetime import date
from pathlib import Path

from groq import Groq

from backend import config
from backend.brain.prompts import build_system_prompt
from backend.tools.registry import groq_schemas

EVALS_DIR = Path(__file__).resolve().parent


def load_commands(path=None):
    path = path or EVALS_DIR / "commands.jsonl"
    commands = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            commands.append(json.loads(line))
    return commands


def first_tool_choice(client, text, schemas):
    """The name of the first tool the model calls for this text, or "none"."""
    for attempt in range(3):
        try:
            response = client.chat.completions.create(
                model=config.LLM_MODEL,
                messages=[{"role": "system", "content": build_system_prompt()},
                          {"role": "user", "content": text}],
                tools=schemas, tool_choice="auto", stream=False,
                max_tokens=1024, temperature=0.6, reasoning_effort="low",
            )
            calls = response.choices[0].message.tool_calls or []
            return calls[0].function.name if calls else "none"
        except Exception as e:             # rate limit or a network blip: wait and retry
            if attempt == 2:
                return f"error:{type(e).__name__}"
            time.sleep(2 * (attempt + 1))


def summarize(commands, results):
    """results[run][command index] = chosen tool. Returns the numbers for the report."""
    runs = len(results)
    per_run = [sum(results[r][i] == c["expected"] for i, c in enumerate(commands)) / len(commands)
               for r in range(runs)]
    misses = []
    for i, c in enumerate(commands):
        got = [results[r][i] for r in range(runs)]
        wrong = [g for g in got if g != c["expected"]]
        if wrong:
            misses.append({"id": c["id"], "text": c["text"], "expected": c["expected"], "got": got})
    return {
        "commands": len(commands), "runs": runs,
        "accuracy_mean": sum(per_run) / runs, "accuracy_min": min(per_run), "accuracy_max": max(per_run),
        "per_run": per_run, "misses": misses,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()

    commands = load_commands()
    client = Groq(api_key=config.require_key("GROQ_API_KEY"))
    schemas = groq_schemas()
    results = []
    for run in range(args.runs):
        print(f"run {run + 1}/{args.runs} ...", flush=True)
        results.append([first_tool_choice(client, c["text"], schemas) for c in commands])
        time.sleep(0.5)

    report = summarize(commands, results)
    mean, low, high = report["accuracy_mean"], report["accuracy_min"], report["accuracy_max"]
    print(f"\ntool choice: mean {mean:.0%}  (min {low:.0%}, max {high:.0%})  "
          f"over {report['runs']} runs of {report['commands']} commands")
    for miss in report["misses"]:
        print(f"  MISS #{miss['id']} {miss['text']!r}: expected {miss['expected']}, got {miss['got']}")
    print("Text-level eval: tools were not run and speech recognition is not tested (that is Phase 9).")

    out = EVALS_DIR / f"results-{date.today().isoformat()}.json"
    out.write_text(json.dumps({"model": config.LLM_MODEL, **report}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print(f"saved {out.name}")


if __name__ == "__main__":
    main()

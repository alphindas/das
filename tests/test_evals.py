"""The eval data and report maths. (The real model is not called here.)"""

from collections import Counter

from backend.tools.registry import all_tools
from evals import run_evals


def test_commands_are_valid():
    commands = run_evals.load_commands()
    names = {t.name for t in all_tools() if not t.hidden} | {"none"}
    assert len(commands) >= 23
    assert [c["id"] for c in commands] == list(range(1, len(commands) + 1))
    for c in commands:
        assert c["expected"] in names and c["text"].strip() and c["lang"] in ("en", "ml")
    languages = Counter(c["lang"] for c in commands)
    assert languages["ml"] >= 8 and languages["en"] >= 8
    assert Counter(c["expected"] for c in commands)["none"] >= 4              # catches tool overuse
    assert Counter(c["expected"] for c in commands)["open_site"] >= 3


def test_summary_mean_min_max_and_misses():
    commands = [{"id": 1, "text": "a", "expected": "x"}, {"id": 2, "text": "b", "expected": "none"}]
    results = [["x", "none"], ["x", "y"], ["z", "y"]]
    report = run_evals.summarize(commands, results)
    assert report["per_run"] == [1.0, 0.5, 0.0]
    assert (report["accuracy_mean"], report["accuracy_min"], report["accuracy_max"]) == (0.5, 0.0, 1.0)
    assert [m["id"] for m in report["misses"]] == [1, 2]

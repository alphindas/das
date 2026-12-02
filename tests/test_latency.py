import json
import time

from backend.observability.latency import STAGES, TurnTimer


def test_stage_start_stop_and_counts(tmp_path):
    timer = TurnTimer(tmp_path / "latency.jsonl")
    timer.start("stt")
    time.sleep(0.02)
    timer.stop("stt")
    timer.stop("stt")          # a second stop is ignored
    timer.count("stt_calls")
    timer.count("tts_calls")
    timer.count("tts_calls")
    assert timer.values["stt"] >= 15
    assert timer.counts == {"stt_calls": 1, "tts_calls": 2, "tool_calls": 0}


def test_line_shows_every_stage_even_missing_ones(tmp_path):
    timer = TurnTimer(tmp_path / "latency.jsonl")
    timer.set("stt", 640)
    line = timer.line()
    for stage in STAGES:
        assert stage in line
    assert "stt 640 ms" in line
    assert "wake -" in line


def test_finish_appends_one_json_row_per_turn(tmp_path):
    path = tmp_path / "logs" / "latency.jsonl"
    for _ in range(2):
        timer = TurnTimer(path)
        timer.set("total", 1500)
        timer.extra["interrupted"] = True
        timer.finish()
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert len(rows) == 2
    assert rows[0]["total"] == 1500 and rows[0]["wake"] is None
    assert rows[0]["interrupted"] is True and "tts_calls" in rows[0]


def test_finish_survives_a_bad_log_path(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    TurnTimer(blocker / "latency.jsonl").finish()   # must not raise


def test_add_sums_repeated_stages(tmp_path):
    timer = TurnTimer(tmp_path / "l.jsonl")
    timer.add("tools", 120.4)
    timer.add("tools", 30)
    timer.count("tool_calls")
    assert timer.values["tools"] == 150 and "tool_calls 1" in timer.line()

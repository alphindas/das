"""Block 6: the trace allow-list, latency percentiles and word error rate. Nothing is sent."""

import hashlib
import json

import numpy as np
import pytest
import soundfile as sf
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from backend import config
from backend.observability import trace
from backend.observability.latency import TurnTimer
from evals import latency_report
from evals.wer import record_clips, run_wer

PRIVATE = ["TRANSCRIPT send Priya the report", "REPLY I sent it", "ARGS priya@example.com",
           "C:/Users/someone/secret.pdf", "send_email"]


def memory_tracer():
    exporter = InMemorySpanExporter()
    return exporter, trace.make_tracer(exporter, SimpleSpanProcessor)


def everything(exporter):
    """All text a span could carry to the server."""
    return json.dumps([[s.name, dict(s.attributes), dict(s.resource.attributes),
                        [(e.name, dict(e.attributes)) for e in s.events], s.status.description,
                        [str(link) for link in s.links]] for s in exporter.get_finished_spans()])


def full_row():
    """A turn whose log row holds everything that must stay on the PC."""
    return {"time": "2026-12-05T10:00:00", "wake": 9, "vad": 1200, "stt": 900, "llm_first_token": 700,
            "tools": 30, "tts_first_audio": 1100, "total": 3900, "approval_wait": None, "stt_calls": 1,
            "model": "openai/gpt-oss-20b", "models": ["openai/gpt-oss-20b"], "prompt_tokens": 3300,
            "cached_tokens": 3000, "completion_tokens": 40,
            "transcript": PRIVATE[0], "reply": PRIVATE[1], "arguments": PRIVATE[2], "path": PRIVATE[3],
            "tool_name": PRIVATE[4], "route_reason": PRIVATE[0], "escalated": PRIVATE[1], "error": PRIVATE[3]}


def test_a_trace_never_holds_transcript_reply_arguments_or_paths():
    exporter, tracer = memory_tracer()
    trace.send_turn(full_row(), tracer)
    sent = everything(exporter)
    for secret in PRIVATE + ["Priya", "priya", "secret.pdf", "send_email"]:
        assert secret not in sent
    allowed = ({f"das.ms.{name}" for name in trace.TIMINGS} | set(trace.TOKENS.values())
               | {trace.MODEL_ATTRIBUTE, "langfuse.observation.type"})
    spans = exporter.get_finished_spans()
    for span in spans:
        assert set(span.attributes) <= allowed
        assert not span.events and dict(span.resource.attributes) == {"service.name": "das"}
    assert sorted(s.name for s in spans) == sorted(["turn", *trace.IN_ORDER])


def test_private_text_in_an_allowed_field_is_dropped_too():
    row = {name: PRIVATE[0] for name in trace.TIMINGS}
    row.update({"model": PRIVATE[2], "prompt_tokens": PRIVATE[1], "completion_tokens": True, "stt": 5})
    assert trace.safe_values(row) == ({"stt": 5}, {})


def test_model_and_tokens_are_on_the_model_step():
    exporter, tracer = memory_tracer()
    trace.send_turn(full_row(), tracer, now_ns=10**18)
    by_name = {s.name: s for s in exporter.get_finished_spans()}
    llm = by_name["llm_first_token"]
    assert llm.attributes["gen_ai.request.model"] == "openai/gpt-oss-20b"
    assert llm.attributes["gen_ai.usage.input_tokens"] == 3300
    assert (llm.end_time - llm.start_time) == 700 * 10**6
    assert by_name["turn"].end_time == 10**18 and llm.parent.span_id == by_name["turn"].context.span_id


def test_without_keys_nothing_is_sent(monkeypatch):
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(trace, "_tracer", None)
    trace.send_turn(full_row())
    assert trace._tracer is False


def test_an_address_without_https_is_refused(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "made-up")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "made-up")
    monkeypatch.setenv("LANGFUSE_HOST", "http://example.invalid")
    assert trace._from_env() is False


def test_a_broken_tracer_never_breaks_a_turn(capsys):
    class Broken:
        def start_span(self, *args, **kwargs):
            raise RuntimeError(PRIVATE[0])
    trace.send_turn(full_row(), Broken())
    out = capsys.readouterr().out
    assert "Could not trace this turn (RuntimeError)" in out and PRIVATE[0] not in out


def test_finishing_a_turn_traces_it(monkeypatch, tmp_path):
    exporter, tracer = memory_tracer()
    monkeypatch.setattr(trace, "_tracer", tracer)
    timer = TurnTimer(tmp_path / "latency.jsonl")
    timer.set("stt", 100)
    timer.finish()
    assert [s.name for s in exporter.get_finished_spans()] == ["stt", "turn"]


# ---------- latency ----------
def test_percentiles():
    assert latency_report.percentile([10], 0.95) == 10
    assert latency_report.percentile([40, 10, 30, 20], 0.5) == 25
    assert latency_report.percentile(list(range(1, 101)), 0.95) == pytest.approx(95.05)


def test_the_report_has_both_tables(tmp_path):
    rows = [{"time": "2026-12-02T09:00:00", "total": 9000, "tools": 5, "tool_calls": 0},
            {"time": "2026-12-05T11:00:00", "total": 3000, "tools": 40, "tool_calls": 1}]
    log = tmp_path / "latency.jsonl"
    log.write_text("".join(json.dumps(r) + "\n" for r in rows) + "{half a li", encoding="utf-8")
    loaded = latency_report.load(log)
    assert len(loaded) == 2
    assert latency_report.stats(loaded)["total"] == (2, 6000, 8700)
    assert latency_report.stats(loaded)["tools"] == (1, 40, 40)           # only turns that used a tool
    text = latency_report.report(loaded)
    assert "All turns since 2 December 2026** (2 turns" in text
    assert "Turns since the IPv4 fix (2026-12-05 09:36)** (1 turns" in text
    assert "no turns yet" in latency_report.report([])


# ---------- word error rate ----------
def test_normalising():
    assert run_wer.normalise("Alarm, വെക്കൂ!  50% to-do") == ["alarm", "വെക്കൂ", "50", "percent", "to", "do"]
    assert run_wer.normalise("അവന്\u200d") == run_wer.normalise("അവൻ")
    assert run_wer.normalise("WiFi\u200c") == ["wifi"]


def test_word_and_character_errors():
    assert run_wer.edits("a b c".split(), "a b c".split()) == 0
    assert run_wer.edits("a b c".split(), "a x c d".split()) == 2
    assert run_wer.edits("a b".split(), []) == 2
    result = run_wer.score([("alarm വെക്കൂ 6 മണിക്ക്", "അലാറം വെക്കൂ 6 മണിക്ക്"), ("Chrome തുറക്കൂ", "chrome തുറക്കൂ.")])
    assert result["words"] == 6 and result["wer"] == pytest.approx(1 / 6) and result["exact_sentences"] == 1
    assert 0 < result["cer"] < 1


def test_the_other_script_and_joined_endings_are_one_form():
    pairs = [("alarm വെക്കൂ 6 മണിക്ക്", "അലാറം വെക്കൂ 6 മണിക്ക്."), ("YouTube ൽ play ചെയ്യൂ", "യൂട്യൂബിൽ പ്ലേ ചെയ്യൂ."),
             ("to-do list ൽ", "ടു ഡു ലിസ്റ്റ് ൽ"), ("brightness 50 percent", "ബ്രൈറ്റ്നസ് 50%")]
    assert run_wer.score(pairs)["word_errors"] > 0
    norm = run_wer.score(pairs, normalized=True)
    assert norm["word_errors"] == 0 and norm["cer"] == 0 and norm["exact_sentences"] == 4


@pytest.mark.parametrize("reference, heard", [
    ("250 ന്റെ 18 percent", "250-ന്റെ പെർസെന്റ്"),       # a missing number
    ("list ൽ ചേർക്കൂ", "ലിസ്റ്റ് ചേർക്കൂ"),              # a missing ending
    ("ചേർക്കൂ", "ചേർക്കുക"),                          # another verb form
    ("കുറച്ചു", "കുറച്ച്"),                              # a spelling variant: not listed, so an error
    ("alarm", "ടൈമർ"),                                 # a wrong word in the other script
    ("6 മണി", "ആറ് മണി"),                              # numbers as words are not mapped
])
def test_real_differences_stay_errors(reference, heard):
    assert run_wer.score([(reference, heard)], normalized=True)["word_errors"] >= 1


def test_the_mapping_is_small_and_one_way():
    assert len(run_wer.SAME_AS) < 60
    for written, one_form in run_wer.SAME_AS.items():
        assert run_wer.to_one_form(run_wer.normalise(one_form)) == run_wer.normalise(one_form)
        assert run_wer.to_one_form(run_wer.normalise(written)) == run_wer.normalise(one_form)


def test_rescoring_calls_nothing_and_keeps_the_file(tmp_path, capsys, monkeypatch):
    from backend.audio import stt
    monkeypatch.setattr(stt, "_sarvam", lambda audio: pytest.fail("Sarvam was called"))
    saved = tmp_path / "results-x.json"
    saved.write_text(json.dumps({"clips": [{"reference": "alarm", "heard": "അലാറം"}]}), encoding="utf-8")
    before = saved.read_bytes()
    run_wer.rescore(saved)
    assert saved.read_bytes() == before and "100.0%" in capsys.readouterr().out
    assert json.loads((tmp_path / "results-x-rescored.json").read_text())["normalized"]["wer"] == 0


def test_the_mapping_is_frozen():
    """Fails if SAME_AS changes. It was written after run 2026-12-05-114204: do not tune it."""
    text = json.dumps(sorted(run_wer.SAME_AS.items()), ensure_ascii=False)
    assert hashlib.sha256(text.encode()).hexdigest()[:16] == "e4ddc6eef0a9135a"


def test_heldout_english_is_in_the_mapping_and_its_malayalam_is_new():
    def words(path, english):
        return {w for _, text in run_wer.load_sentences(path) for w in run_wer.normalise(text)
                if w.isascii() == english and not w.isdigit()}
    heldout = run_wer.SETS["heldout"][0]
    assert [n for n, _ in run_wer.load_sentences(heldout)] == list(range(1, 11))
    assert words(heldout, True) <= {w for key in run_wer.SAME_AS for w in key.split()}
    assert not words(heldout, False) & words(run_wer.SENTENCES, False)


@pytest.fixture
def fake_wer(tmp_path, monkeypatch):
    """A made-up set of two sentences; Sarvam and the usage count are faked."""
    from backend.audio import stt
    sentences = tmp_path / "s.txt"
    sentences.write_text("01 | one two\n02 | three four\n", encoding="utf-8")
    clips = tmp_path / "clips"
    clips.mkdir()
    for n in (1, 2):
        sf.write(clips / f"{n:02d}.wav", np.zeros(1600, dtype="int16"), 16000)
    sent = []
    monkeypatch.setattr(stt, "_sarvam", lambda audio: sent.append(1) or ("three four", "en-IN"))
    monkeypatch.setattr(run_wer, "HERE", tmp_path)
    monkeypatch.setattr(run_wer.net, "install", lambda flag: None)
    monkeypatch.setitem(run_wer.SETS, "main", (sentences, clips, "results"))
    base = tmp_path / "base.json"
    base.write_text(json.dumps({"missing": [], "clips": [
        {"number": 1, "reference": "one two", "heard": "one two"},
        {"number": 2, "reference": "three four", "heard": "three"}]}), encoding="utf-8")
    return tmp_path, base, clips, sent


def test_only_sends_one_clip_and_merges_into_a_new_file(fake_wer):
    folder, base, clips, sent = fake_wer
    before = base.read_bytes()
    run_wer.main(["--only", "2", "--into", str(base)])
    assert len(sent) == 1 and base.read_bytes() == before
    out = json.loads(next(folder.glob("results-*-merged.json")).read_text(encoding="utf-8"))
    assert [c["heard"] for c in out["clips"]] == ["one two", "three four"]
    assert out["measured_again"] == [2] and out["merged_from"] == "base.json" and out["word_errors"] == 0


@pytest.mark.parametrize("argv", [["--only", "2"], ["--into", "BASE"], ["--only", "9", "--into", "BASE"],
                                  ["--onl", "2"]])
def test_a_wrong_command_sends_nothing(fake_wer, argv):
    folder, base, clips, sent = fake_wer
    with pytest.raises(SystemExit):
        run_wer.main([str(base) if a == "BASE" else a for a in argv])
    assert sent == []


def test_recording_one_clip_again_keeps_the_old_one(fake_wer, monkeypatch):
    _, _, clips, _ = fake_wer
    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    monkeypatch.setattr(record_clips, "record", lambda: np.full(3200, 5000, dtype="int16"))
    monkeypatch.setattr(record_clips.sys.stdout, "reconfigure", lambda **k: None, raising=False)
    record_clips.main(["--only", "2"])
    assert len(sf.read(clips / "02.wav")[0]) == 3200 and len(sf.read(clips / "01.wav")[0]) == 1600
    assert len(sf.read(next(clips.glob("02-old-*.wav")))[0]) == 1600


def test_thirty_numbered_sentences_mostly_malayalam():
    sentences = run_wer.load_sentences()
    assert [n for n, _ in sentences] == list(range(1, 31))
    assert all(any("ഀ" <= c <= "ൿ" for c in text) for _, text in sentences)


def test_clips_are_never_committed():
    assert "*.wav" in (config.PROJECT_DIR / ".gitignore").read_text(encoding="utf-8-sig").splitlines()

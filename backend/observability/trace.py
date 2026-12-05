"""Send each turn's timings to Langfuse (OpenTelemetry), if keys are in .env.

WHAT LEAVES THE PC IS DECIDED HERE AND NOWHERE ELSE. safe_values() copies only the fields in
the allow-list below: stage times, the model's name and token counts. A transcript, a reply, a
tool name or argument, a file path or an error message is never copied, even if some other code
adds it to the turn's log row. Every value is also checked for its type (a "model" that does
not look like a model name is dropped).

One trace per turn ("turn"), one child span per stage. The stages are laid end to end: their
lengths are real, their positions on the timeline are not.

Nothing here may break or slow a voice turn: sending happens on the library's own background
thread, and every error is swallowed.
"""

import base64
import re
import time

from backend import config

# ---------- the allow-list ----------
TIMINGS = ("wake", "vad", "stt", "llm_first_token", "tools", "tts_first_audio", "total", "approval_wait")
IN_ORDER = ("vad", "stt", "llm_first_token", "tools", "tts_first_audio")     # drawn one after the other
TOKENS = {"prompt_tokens": "gen_ai.usage.input_tokens",
          "completion_tokens": "gen_ai.usage.output_tokens",
          "cached_tokens": "gen_ai.usage.cached_tokens"}
MODEL_ATTRIBUTE = "gen_ai.request.model"
_MODEL_NAME = re.compile(r"(?:[a-z0-9-]+/)?[a-z0-9][a-z0-9.-]{1,60}")

OTEL_PATH = "/api/public/otel/v1/traces"
SEND_TIMEOUT_SECONDS = 5

_tracer = None          # None: not tried yet. False: switched off.


def _number(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def safe_values(row):
    """({stage: ms}, {attribute: value} for the model call) from a latency log row."""
    timings = {name: _number(row.get(name)) for name in TIMINGS}
    timings = {name: ms for name, ms in timings.items() if ms is not None}
    model = {}
    name = row.get("model")
    if isinstance(name, str) and _MODEL_NAME.fullmatch(name):
        model[MODEL_ATTRIBUTE] = name
    for key, attribute in TOKENS.items():
        if _number(row.get(key)) is not None:
            model[attribute] = row[key]
    return timings, model


def make_tracer(exporter, processor=None):
    """A tracer of our own: no global OpenTelemetry settings, no automatic instrumentation, and a
    resource with only the service name (no computer or user name)."""
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource({"service.name": "das"}))
    provider.add_span_processor((processor or BatchSpanProcessor)(exporter))
    return provider.get_tracer("das")


def _from_env():
    public, secret = config.get_key("LANGFUSE_PUBLIC_KEY"), config.get_key("LANGFUSE_SECRET_KEY")
    host = (config.get_key("LANGFUSE_HOST") or "https://cloud.langfuse.com").rstrip("/")
    if not public or not secret:
        return False
    if not host.startswith("https://"):
        print("[DAS] Tracing is off: LANGFUSE_HOST must start with https://")
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    login = base64.b64encode(f"{public}:{secret}".encode()).decode()
    exporter = OTLPSpanExporter(
        endpoint=host + OTEL_PATH, timeout=SEND_TIMEOUT_SECONDS,
        headers={"Authorization": f"Basic {login}", "x-langfuse-ingestion-version": "4"})
    print("[DAS] Tracing is on (Langfuse): timings, model name and token counts only.")
    return make_tracer(exporter)


def send_turn(row, tracer=None, now_ns=None):
    """One trace for one finished turn. Never raises."""
    global _tracer
    try:
        if tracer is None:
            if _tracer is None:
                _tracer = _from_env()
            tracer = _tracer
        if not tracer:
            return
        _send(tracer, row, now_ns or time.time_ns())
    except Exception as e:                       # tracing must never hurt a turn
        print(f"[DAS] Could not trace this turn ({type(e).__name__}).")
        if _tracer is None:
            _tracer = False


def _send(tracer, row, now):
    from opentelemetry import trace as otel

    timings, model = safe_values(row)
    if not timings:
        return
    length = max(sum(timings.get(name, 0) for name in IN_ORDER), timings.get("total", 0))
    start = now - length * 1_000_000
    root = tracer.start_span("turn", start_time=start, attributes={f"das.ms.{k}": v for k, v in timings.items()})
    inside = otel.set_span_in_context(root)
    at = start
    for name in IN_ORDER:
        if name not in timings:
            continue
        attributes = {f"das.ms.{name}": timings[name]}
        if name == "llm_first_token" and model:
            attributes.update(model)
            attributes["langfuse.observation.type"] = "generation"
        end = at + timings[name] * 1_000_000
        tracer.start_span(name, context=inside, start_time=at, attributes=attributes).end(end_time=end)
        at = end
    root.end(end_time=now)

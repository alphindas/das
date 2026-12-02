"""The LLM part: stream the answer from Groq one sentence at a time, and run tools."""

from groq import Groq

from backend import config
from backend.brain.prompts import build_system_prompt
from backend.brain.sentences import SentenceSplitter

HISTORY_MESSAGES = 20
MAX_ROUNDS = config.MAX_TOOL_CALLS + 3      # a safety net; the tool limit normally ends it first

LIMIT_NOTE = (
    f"You reached the limit of {config.MAX_TOOL_CALLS} tool calls for this request, so you must "
    "stop using tools now. Tell the user briefly, in their language, that you stopped because of "
    "that limit, and say what was done so far."
)


class Agent:
    def __init__(self):
        self.groq = Groq(api_key=config.require_key("GROQ_API_KEY"))
        self.history = []   # user and assistant messages only; the system prompt is added fresh each turn

    def add_user(self, text):
        self.history.append({"role": "user", "content": text})

    def add_assistant(self, text):
        """Store what DAS really said out loud. If it was cut off, the caller adds "…".
        Tool calls and tool results are NOT stored: they only live inside one turn."""
        if text:
            self.history.append({"role": "assistant", "content": text})

    def stream_sentences(self, cancel, on_token=None, on_first_answer_token=None,
                         executor=None, ctx=None):
        """Ask the LLM and yield each finished sentence as soon as it exists.

        cancel: a threading.Event. When set, we stop reading and close the connection.
        on_token: called for every streamed piece (answer or reasoning) so the UI can show a rate.
        on_first_answer_token: called once, when the model first sends something other than
            reasoning: a word of the answer, or the start of a tool call. Only the first request
            counts, so tool and approval time never end up in "llm_first_token".
        executor, ctx: run tool calls the model asks for (see backend/tools/executor.py).

        Only `delta.content` is the answer. gpt-oss also streams its private thinking in
        `delta.reasoning`. That is counted as activity but never spoken, shown or stored.
        """
        # A new system prompt every turn, so today's date is always right.
        messages = [{"role": "system", "content": build_system_prompt()}]
        messages += self.history[-HISTORY_MESSAGES:]
        seen_first = [False]

        def first_token():
            if not seen_first[0]:
                seen_first[0] = True
                if on_first_answer_token:
                    on_first_answer_token()

        use_tools = executor is not None and ctx is not None
        for _ in range(MAX_ROUNDS):
            schemas = executor.schemas() if use_tools else None
            text, calls = yield from self._one_round(
                messages, schemas, cancel, on_token, first_token)
            if cancel.is_set() or not calls or not use_tools:
                return

            messages.append({
                "role": "assistant",
                "content": text or None,
                "tool_calls": [
                    {"id": c["id"], "type": "function",
                     "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for c in calls
                ],
            })
            for call in calls:
                if cancel.is_set():
                    return
                result = executor.run_call(call["name"], call["arguments"], ctx, cancel)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})

            if ctx.limit_hit:
                # No more tools: one last answer that says we stopped, and why.
                messages.append({"role": "system", "content": LIMIT_NOTE})
                use_tools = False

    def _one_round(self, messages, schemas, cancel, on_token, first_token):
        """One streamed LLM answer. Yields sentences; returns (answer_text, tool_calls)."""
        kwargs = {}
        if schemas:
            kwargs["tools"] = schemas
            kwargs["tool_choice"] = "auto"
        stream = self.groq.chat.completions.create(
            model=config.LLM_MODEL,
            messages=messages,
            max_tokens=1024,
            temperature=0.6,
            reasoning_effort="low",
            stream=True,
            **kwargs,
        )
        splitter = SentenceSplitter()
        said = []
        pieces = {}                       # tool call index -> {"id", "name", "arguments"}
        try:
            for chunk in stream:
                if cancel.is_set():
                    return "".join(said), []
                if not chunk.choices:
                    continue
                if on_token:
                    on_token()
                delta = chunk.choices[0].delta
                for part in getattr(delta, "tool_calls", None) or []:
                    first_token()     # the model started to answer, with a tool call instead of words
                    slot = pieces.setdefault(part.index, {"id": "", "name": "", "arguments": ""})
                    slot["id"] = getattr(part, "id", None) or slot["id"]
                    function = getattr(part, "function", None)
                    if function is not None:
                        slot["name"] += getattr(function, "name", None) or ""
                        slot["arguments"] += getattr(function, "arguments", None) or ""
                text = delta.content
                if not text:
                    continue
                first_token()
                said.append(text)
                for sentence in splitter.feed(text):
                    yield sentence
            rest = splitter.flush()
            if rest and not cancel.is_set():
                yield rest
        finally:
            stream.close()
        calls = [pieces[i] for i in sorted(pieces) if pieces[i]["name"]]
        for number, call in enumerate(calls):
            call["id"] = call["id"] or f"call_{number}"
        return "".join(said), calls

"""The LLM part: stream the answer from Groq, one sentence at a time."""

from groq import Groq

from backend import config
from backend.brain.prompts import build_system_prompt
from backend.brain.sentences import SentenceSplitter

HISTORY_MESSAGES = 20


class Agent:
    def __init__(self):
        self.groq = Groq(api_key=config.require_key("GROQ_API_KEY"))
        self.history = []   # user and assistant messages only; the system prompt is added fresh each turn

    def add_user(self, text):
        self.history.append({"role": "user", "content": text})

    def add_assistant(self, text):
        """Store what DAS really said out loud. If it was cut off, the caller adds "…"."""
        if text:
            self.history.append({"role": "assistant", "content": text})

    def stream_sentences(self, cancel, on_token=None, on_first_answer_token=None):
        """Ask the LLM and yield each finished sentence as soon as it exists.

        cancel: a threading.Event. When set, we stop reading and close the connection.
        on_token: called for every streamed piece (answer or reasoning) so the UI can show a rate.
        on_first_answer_token: called once, when the first word of the answer arrives.

        Only `delta.content` is the answer. gpt-oss also streams its private thinking in
        `delta.reasoning`. That is counted as activity but never spoken, shown or stored.
        """
        # A new system prompt every turn, so today's date is always right.
        messages = [{"role": "system", "content": build_system_prompt()}]
        messages += self.history[-HISTORY_MESSAGES:]
        stream = self.groq.chat.completions.create(
            model=config.LLM_MODEL,
            messages=messages,
            max_tokens=1024,
            temperature=0.6,
            reasoning_effort="low",
            stream=True,
        )
        splitter = SentenceSplitter()
        got_first = False
        try:
            for chunk in stream:
                if cancel.is_set():
                    return
                if not chunk.choices:
                    continue
                if on_token:
                    on_token()
                text = chunk.choices[0].delta.content
                if not text:
                    continue
                if not got_first:
                    got_first = True
                    if on_first_answer_token:
                        on_first_answer_token()
                for sentence in splitter.feed(text):
                    yield sentence
            rest = splitter.flush()
            if rest and not cancel.is_set():
                yield rest
        finally:
            stream.close()

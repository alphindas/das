"""Time every stage of one turn, print one line, and append it to logs/latency.jsonl.

Stages (all in milliseconds):
  wake             how long the wake-word model took to score the audio that woke DAS
  vad              how long DAS waited after you stopped talking, before it decided you
                   had finished (this is the silence rule, about 1200 ms)
  stt              the Sarvam speech-to-text call
  llm_first_token  from sending the question to the first word of the ANSWER
                   (the model's private reasoning does not count)
  tts_first_audio  from asking Sarvam for the first sentence to hearing it
  total            from the moment you stopped talking to the first sound of the reply

Counts: stt_calls and tts_calls are how many Sarvam requests the turn used.
"""

import json
import threading
import time
from datetime import datetime

from backend import config

STAGES = ["wake", "vad", "stt", "llm_first_token", "tts_first_audio", "total"]


class TurnTimer:
    def __init__(self, log_path=None):
        self.log_path = log_path or config.LATENCY_LOG
        self.values = {}                    # stage -> milliseconds
        self.counts = {"stt_calls": 0, "tts_calls": 0}
        self.extra = {}                     # for example {"interrupted": True}
        self._started = {}
        self._lock = threading.Lock()       # the LLM and TTS threads write here too

    def set(self, stage, ms):
        with self._lock:
            self.values[stage] = round(ms)

    def start(self, stage):
        with self._lock:
            self._started[stage] = time.perf_counter()

    def stop(self, stage, at=None):
        """Stop a stage that was started (at = a perf_counter() time, default now).
        Only the first stop counts."""
        with self._lock:
            began = self._started.pop(stage, None)
            if began is not None and stage not in self.values:
                ended = time.perf_counter() if at is None else at
                self.values[stage] = round((ended - began) * 1000)

    def count(self, name):
        with self._lock:
            self.counts[name] += 1

    def line(self):
        parts = []
        for stage in STAGES:
            value = self.values.get(stage)
            parts.append(f"{stage} {value} ms" if value is not None else f"{stage} -")
        parts.append(f"stt_calls {self.counts['stt_calls']}")
        parts.append(f"tts_calls {self.counts['tts_calls']}")
        return "[DAS] latency: " + " | ".join(parts)

    def record(self):
        row = {"time": datetime.now().isoformat(timespec="seconds")}
        for stage in STAGES:
            row[stage] = self.values.get(stage)
        row.update(self.counts)
        row.update(self.extra)
        return row

    def finish(self):
        """Print the line and append one JSON row. Never raises: a full disk
        must not break a voice turn."""
        print(self.line())
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(self.record()) + "\n")
        except OSError as e:
            print(f"[DAS] Could not write the latency log: {e}")

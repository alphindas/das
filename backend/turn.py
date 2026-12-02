"""One reply: the LLM writes sentences, Sarvam turns each into speech, the player says
them, and the voice thread watches the mic so you can interrupt (barge-in).

Threads (plain Python threads, one job each):
  llm thread   streams the answer, cuts it into sentences, puts them in a queue
  tts thread   takes a sentence, asks Sarvam for audio, hands it to the player
  this thread  reads the mic, watches for barge-in, updates captions and states
A threading.Event called `cancel` tells the two workers to stop.
"""

import queue
import threading
import time

from backend import config
from backend.audio.tts import synthesize
from backend.audio.wake import is_wake_word
from backend.brain.sentences import SentenceSplitter

JOIN_SECONDS = 2
TOKEN_RATE_EVERY = 0.25    # seconds between "tokens" messages


class TurnResult:
    def __init__(self, barge_in, spoken, error):
        self.barge_in = barge_in      # the user interrupted
        self.spoken = spoken          # text of the sentences that really started playing
        self.error = error            # an Exception, or None


class Turn:
    def __init__(self, agent, player, mic, wake, vad, send, timer, lang, speech_end_at=None):
        """send(dict) sends a message to the UI. speech_end_at: perf_counter() time when
        the user stopped talking (the start of the "total" latency)."""
        self.agent, self.player, self.mic = agent, player, mic
        self.wake, self.vad = wake, vad
        self.send, self.timer, self.lang = send, timer, lang
        self.speech_end_at = speech_end_at

        self.cancel = threading.Event()
        self._sentences = queue.Queue()
        self._tts_done = threading.Event()
        self._error = None
        self._voice_run = 0.0                  # "voice" barge-in: seconds of speech in a row
        self._token_count = 0
        self._token_window_start = time.perf_counter()

    # ---------- public ----------
    def run(self, user_text=None, fixed_reply=None):
        """Say the LLM's answer to user_text, or fixed_reply (no LLM, used for the
        approval test). Returns a TurnResult."""
        if fixed_reply is None:
            self.agent.add_user(user_text)
        self.player.new_turn()
        self.mic.flush()            # drop audio from while we were in speech-to-text
        self.wake.reset()           # forget the wake word that started this turn
        self.vad.reset()
        self._state("thinking")

        llm = threading.Thread(target=self._llm_worker, args=(fixed_reply,), name="llm", daemon=True)
        tts = threading.Thread(target=self._tts_worker, name="tts", daemon=True)
        llm.start()
        tts.start()

        barge_in = False
        shown = 0
        try:
            while True:
                frame = self.mic.read()
                if self._interrupted(frame):
                    barge_in = True
                    break
                started = self.player.spoken_texts()
                if len(started) > shown:
                    if shown == 0:
                        self._state("speaking")
                    shown = len(started)
                    self._caption(" ".join(started), final=False)
                if self.cancel.is_set():
                    break                        # a worker failed
                if self._tts_done.is_set() and self.player.is_idle():
                    break                        # everything was said
        finally:
            # Stop the sound first (about 20 ms), then the workers.
            self.cancel.set()
            self.player.stop()
            self._join(llm)
            self._join(tts)
            self._send_tokens(0)

        return self._finish(barge_in, fixed_reply is None)

    # ---------- workers ----------
    def _llm_worker(self, fixed_reply):
        try:
            self.timer.start("llm_first_token")
            if fixed_reply is not None:
                splitter = SentenceSplitter()
                sentences = splitter.feed(fixed_reply + " ")
                sentences += [s for s in [splitter.flush()] if s]
                self.timer.stop("llm_first_token")
                for sentence in sentences:
                    self._sentences.put(sentence)
            else:
                for sentence in self.agent.stream_sentences(
                    self.cancel, self._on_token, lambda: self.timer.stop("llm_first_token")
                ):
                    self._sentences.put(sentence)
        except Exception as e:
            self._fail(e)
        finally:
            self._sentences.put(None)            # "no more sentences"

    def _tts_worker(self):
        asked = False
        try:
            while True:
                sentence = self._sentences.get()
                if sentence is None or self.cancel.is_set():
                    break
                if not asked:
                    asked = True
                    self.timer.start("tts_first_audio")
                self.timer.count("tts_calls")
                clips = synthesize(sentence, self.lang)
                if self.cancel.is_set():
                    break
                self.player.add(sentence, clips)
        except Exception as e:
            self._fail(e)
        finally:
            self._tts_done.set()

    def _fail(self, error):
        if not self.cancel.is_set():             # errors caused by our own cancel are not errors
            self._error = error
            self.cancel.set()

    def _join(self, thread):
        thread.join(JOIN_SECONDS)
        if thread.is_alive():
            # It will end by itself (cancel is set) when its web request returns,
            # and its result is thrown away.
            print(f"[DAS] The {thread.name} thread is slow to stop; continuing without it.")

    # ---------- barge-in ----------
    def _interrupted(self, frame):
        if config.BARGE_IN == "wake":
            heard, _ = is_wake_word(self.wake, frame)
            if heard:
                print("[DAS] Interrupted by the wake word.")
            return heard
        # "voice": enough speech in a row (headphones only)
        for probability in self.vad.probabilities(frame):
            if probability >= config.VAD_THRESHOLD:
                self._voice_run += 512 / config.SAMPLE_RATE
            else:
                self._voice_run = 0.0
            if self._voice_run >= config.BARGE_IN_VOICE_SECONDS:
                print("[DAS] Interrupted by your voice.")
                return True
        return False

    # ---------- end of turn ----------
    def _finish(self, barge_in, uses_history):
        spoken_sentences = self.player.spoken_texts()
        spoken = " ".join(spoken_sentences)
        complete = not barge_in and self._error is None
        shown_text = spoken if complete else (spoken + "…")

        if spoken:
            self._caption(shown_text, final=True)
        if uses_history:
            # History keeps only what was really said out loud.
            self.agent.add_assistant(shown_text if spoken else ("" if complete else "…"))

        if self._error is not None:
            self._report_error(self._error)

        first_audio = self.player.first_audio_at
        if first_audio is not None:
            self.timer.stop("tts_first_audio", at=first_audio)
            if self.speech_end_at is not None:
                self.timer.set("total", (first_audio - self.speech_end_at) * 1000)
        self.timer.extra["interrupted"] = barge_in
        return TurnResult(barge_in, spoken, self._error)

    # ---------- messages to the UI ----------
    def _state(self, name):
        self.send({"type": "state", "state": name, "tool": None})

    def _caption(self, text, final):
        self.send({"type": "caption", "who": "das", "text": text, "lang": self._lang(), "final": final})

    def _lang(self):
        return self.lang if self.lang in ("ml-IN", "en-IN") else "en-IN"

    def _report_error(self, error):
        self.send({"type": "state", "state": "error", "tool": None})   # first: other states clear the text
        self.send({"type": "error", "message": f"{type(error).__name__}: {error}"[:200]})

    def _on_token(self):
        self._token_count += 1
        now = time.perf_counter()
        elapsed = now - self._token_window_start
        if elapsed >= TOKEN_RATE_EVERY:
            self._send_tokens(self._token_count / elapsed)
            self._token_count = 0
            self._token_window_start = now

    def _send_tokens(self, rate):
        self.send({"type": "tokens", "rate": round(rate)})

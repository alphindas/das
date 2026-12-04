"""One reply: the LLM writes sentences, Sarvam turns each into speech, the player says
them, and the voice thread watches the mic so you can interrupt (barge-in).

Threads (plain Python threads, one job each):
  llm thread   streams the answer, runs tools, cuts the answer into sentences, puts them in a queue
  tts thread   takes a sentence, asks Sarvam for audio, hands it to the player
  this thread  reads the mic, watches for barge-in, updates captions and states,
               and runs SPOKEN APPROVALS and SHORT QUESTIONS (it owns the mic and the speaker)
A threading.Event called `cancel` tells the two workers to stop.

Spoken approval, step by step (see _spoken_approval):
  1. the LLM thread asks and waits; the question is also shown on screen with buttons
  2. this thread waits until DAS has finished anything it was saying
  3. DAS says what it is about to do, as a question
  4. the speaker is closed, the mic queue is flushed (so nothing heard while DAS talked
     can count as an answer), and only then DAS listens
  5. barge-in is off. A button press can answer at any moment; the first answer wins.
"""

import queue
import threading
import time

from backend import config
from backend.audio import failover
from backend.audio.local_stt import OfflineEnglishOnly
from backend.audio.record import record_command
from backend.audio.stt import speech_to_text
from backend.audio.tts import synthesize
from backend.audio.wake import is_wake_word
from backend.brain.sentences import SentenceSplitter
from backend.errors import console_line, friendly_message
from backend.audio.player import trim_trailing_silence
from backend.safety.approve import parse_answer_explained
from backend.tools.executor import ToolContext

JOIN_SECONDS = 2
TOKEN_RATE_EVERY = 0.25      # seconds between "tokens" messages
QUESTION_LANG = "en-IN"      # approval questions are in English for now
SPEAK_WAIT_SECONDS = 30
ECHO_MARGIN_SECONDS = 0.1    # after DAS's last sound, the room echo fades
# Short answers ("Yes.", "No.") need gentler end-of-speech rules than a full command:
ANSWER_MIN_SPEECH_SECONDS = 0.1    # a command needs 0.2 s of speech; "no" can be shorter
ANSWER_MAX_GAP_SECONDS = 0.3       # a two-syllable "sheri" can dip in the middle
ANSWER_SILENCE_SECONDS = 0.8       # stop sooner after a short answer


def listen_short(mic, vad, voice_ended_at, should_stop):
    """Listen for a short answer right after DAS asked something, with the speaker closed.
    Used for spoken approvals and for short questions; no wake word is needed.

    voice_ended_at: when DAS's last sound reached the room. Only audio captured while its
    voice was audible is thrown away. Closing the speaker takes about 0.25 s, and people
    answer straight away, so audio captured AFTER the voice ended is kept.

    Returns (recording, note): recording is what record_command returns (None if nobody
    spoke, or should_stop() said to give up); note says what was heard, for the log."""
    cut_at = voice_ended_at + ECHO_MARGIN_SECONDS         # room echo of DAS's last word
    kept, dropped = mic.keep_recent(max(0.0, time.perf_counter() - cut_at))
    vad.reset()
    stats = {}
    began = time.perf_counter()
    recording = record_command(
        mic, vad, max_seconds=config.ANSWER_SECONDS, should_stop=should_stop,
        silence_seconds=ANSWER_SILENCE_SECONDS, min_speech_seconds=ANSWER_MIN_SPEECH_SECONDS,
        max_gap_seconds=ANSWER_MAX_GAP_SECONDS, stats=stats)
    listened = time.perf_counter() - began
    note = (f"dropped {dropped * 1000:.0f} ms of DAS's own voice, kept {kept * 1000:.0f} ms "
            f"captured after it ended; listened {listened:.1f} s; "
            f"VAD peak {stats.get('peak', 0):.2f}, speech windows {stats.get('speech_windows', 0)}"
            f"/{stats.get('windows', 0)}")
    return recording, note


_ALARM_WORDS = ("alarm", "wake", "അലാറം", "ഉണർത്ത", "എഴുന്നേൽ")


def _alarm_request_before(history):
    """If DAS answered your last alarm request with a question ("What time?"), that request,
    so "tomorrow morning" said there still counts. Otherwise ""."""
    if len(history) < 3 or not all(isinstance(m, dict) for m in history[-3:]):
        return ""
    request, reply = history[-3], history[-2]
    asked = reply["role"] == "assistant" and reply["content"].rstrip().endswith("?")
    about_alarm = any(word in request["content"].casefold() for word in _ALARM_WORDS)
    return request["content"] if asked and request["role"] == "user" and about_alarm else ""


class TurnResult:
    def __init__(self, barge_in, spoken, error):
        self.barge_in = barge_in      # the user interrupted
        self.spoken = spoken          # text of the sentences that really started playing
        self.error = error            # an Exception, or None


class ApprovalRequest:
    def __init__(self, approval_id, question):
        self.id = approval_id
        self.question = question
        self.listen_from = None       # perf_counter() when DAS stopped talking and the user's turn began


class ShortQuestion:
    """"7 in the morning or the evening?" understand(text) turns the answer into a value, or
    None if it is unclear."""

    def __init__(self, question, again, give_up, understand, lang):
        self.question, self.again, self.give_up = question, again, give_up
        self.understand, self.lang = understand, lang
        self.answer = None
        self.heard_lang = None        # the language of what was last heard
        self.done = threading.Event()


class Turn:
    def __init__(self, agent, player, mic, wake, vad, send, timer, lang, speech_end_at=None,
                 gate=None, executor=None):
        """send(dict) sends a message to the UI. speech_end_at: perf_counter() time when
        the user stopped talking (the start of the "total" latency). gate and executor
        are needed for tools and approvals."""
        self.agent, self.player, self.mic = agent, player, mic
        self.wake, self.vad = wake, vad
        self.send, self.timer, self.lang = send, timer, lang
        self.speech_end_at = speech_end_at
        self.gate, self.executor = gate, executor

        self.cancel = threading.Event()
        self._sentences = queue.Queue()
        self._pending = 0                      # sentences queued or being turned into speech
        self._pending_lock = threading.Lock()
        self._tts_done = threading.Event()
        self._approval_requests = queue.Queue()
        self._in_approval = False
        self._question_lines = set()           # questions and approvals: spoken, not kept in history
        self._error = None
        self._shown = 0                        # how many spoken sentences are already in the caption
        self._state_name = "thinking"
        self._voice_run = 0.0                  # "voice" barge-in: seconds of speech in a row
        self._token_count = 0
        self._token_window_start = time.perf_counter()
        self.ctx = ToolContext(timer, send, self._tool_state, self.ask_approval)
        self.ctx.ask_short = self.ask_short

    # ---------- public ----------
    def run(self, user_text=None, fixed_reply=None, script_tool=None):
        """Say the LLM's answer to user_text, or fixed_reply (no LLM). script_tool: run
        that one tool (through the normal approval rules) instead of asking the LLM; used
        by the DAS_DEV "test approval" phrase. Returns a TurnResult."""
        uses_history = fixed_reply is None and script_tool is None
        # Tools that save something to be said later (reminders) need to know the language.
        malayalam = self.lang == "ml-IN" or any("ഀ" <= c <= "ൿ" for c in user_text or "")
        self.ctx.lang = "ml-IN" if malayalam else "en-IN"
        self.ctx.user_text = user_text or ""
        if uses_history:
            self.agent.add_user(user_text)
            self.ctx.earlier_text = _alarm_request_before(getattr(self.agent, "history", []))
        self.player.new_turn()
        self.mic.flush()            # drop audio from while we were in speech-to-text
        self.wake.reset()           # forget the wake word that started this turn
        self.vad.reset()
        self._state("thinking")

        llm = threading.Thread(target=self._llm_worker, args=(fixed_reply, script_tool),
                               name="llm", daemon=True)
        tts = threading.Thread(target=self._tts_worker, name="tts", daemon=True)
        llm.start()
        tts.start()

        barge_in = False
        try:
            while True:
                frame = self.mic.read()
                if self._interrupted(frame):
                    barge_in = True
                    break
                try:
                    request = self._approval_requests.get_nowait()
                except queue.Empty:
                    request = None
                if isinstance(request, ShortQuestion):
                    self._spoken_question(request)
                    continue
                if request is not None:
                    self._spoken_approval(request)
                    continue
                self._sync_captions()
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

        return self._finish(barge_in, uses_history)

    # ---------- workers ----------
    def _put_sentence(self, sentence):
        with self._pending_lock:
            self._pending += 1
        self._sentences.put(sentence)

    def _llm_worker(self, fixed_reply, script_tool):
        try:
            self.timer.start("llm_first_token")
            if fixed_reply is not None:
                splitter = SentenceSplitter()
                sentences = splitter.feed(fixed_reply + " ")
                sentences += [s for s in [splitter.flush()] if s]
                self.timer.stop("llm_first_token")
                for sentence in sentences:
                    self._put_sentence(sentence)
            elif script_tool is not None:
                self.timer.stop("llm_first_token")
                for sentence in self._scripted(script_tool):
                    self._put_sentence(sentence)
            else:
                for sentence in self.agent.stream_sentences(
                    self.cancel, self._on_token, lambda: self.timer.stop("llm_first_token"),
                    executor=self.executor, ctx=self.ctx,
                ):
                    self._put_sentence(sentence)
        except Exception as e:
            self._fail(e)
        finally:
            self._sentences.put(None)            # "no more sentences"

    def _scripted(self, tool_name):
        result = self.executor.run_call(tool_name, "{}", self.ctx, self.cancel)
        if result.startswith("The user said no"):
            yield "Okay, cancelled. Nothing was done."
        elif result.startswith("Error"):
            yield "That did not work."
        else:
            yield "Done. The test action ran and nothing was changed."

    def _tts_worker(self):
        try:
            while True:
                sentence = self._sentences.get()
                if sentence is None or self.cancel.is_set():
                    break
                try:
                    self.timer.start_once("tts_first_audio")
                    self.timer.count("tts_calls")
                    clips = synthesize(sentence, self.lang)
                    if self.cancel.is_set():
                        break
                    for line in failover.health().take_announcements():
                        self.player.add(line, synthesize(line, QUESTION_LANG))   # said once, first
                    self.player.add(sentence, clips)
                finally:
                    with self._pending_lock:
                        self._pending -= 1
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

    # ---------- approvals ----------
    def ask_approval(self, question, details=None):
        """Called on the LLM thread by the executor. Blocks until the user answers (by voice
        or button), says no, or the time runs out. Only an explicit yes returns True."""
        if self.gate is None:
            return False
        request = ApprovalRequest(None, question)
        request.id = self.gate.begin(question, details)   # shows the question and buttons
        self._state_name = "approval"
        self._approval_requests.put(request)
        ok = self.gate.wait(request.id, cancel=self.cancel)
        # The time the USER took (from when DAS stopped talking until the answer) is recorded
        # on its own, so it is not counted as DAS being slow.
        if request.listen_from is not None:
            self.timer.add_wait(request.listen_from, time.perf_counter())
        return ok

    # ---------- short questions ----------
    def ask_short(self, question, again, give_up, understand, lang):
        """Called on the LLM thread. Asks, listens (no wake word), asks once more if unclear.
        Returns what understand() made of the answer, or None after saying give_up."""
        request = ShortQuestion(question, again, give_up, understand, lang)
        self._approval_requests.put(request)              # the voice thread does the work
        while not request.done.wait(0.1):
            if self.cancel.is_set():
                return None
        return request.answer

    def _spoken_question(self, request):
        """Runs on the voice thread. Barge-in is off, as for approvals."""
        self._in_approval = True
        asked_at = None
        try:
            if not self._wait_until_quiet():
                return
            for attempt, line in enumerate((request.question, request.again), start=1):
                self._question_lines.add(line)
                self._state("speaking")
                voice_ended_at = self._say(line, request.lang)
                asked_at = asked_at or time.perf_counter()
                self._state("listening")
                request.answer = self._hear_choice(request, voice_ended_at, attempt)
                if request.answer is not None or self.cancel.is_set():
                    return
            self._state("speaking")
            self._say(request.give_up, request.lang)
            self.ctx.end_reply = True
        except Exception as e:
            print(f"[DAS] Question error: {type(e).__name__}: {e}")
        finally:
            if asked_at is not None:                      # your answering time is not DAS being slow
                self.timer.add_wait(asked_at, time.perf_counter())
            self._after_question()
            self._state("thinking")
            request.done.set()

    def _hear_choice(self, request, voice_ended_at, attempt):
        recording, audio_note = listen_short(self.mic, self.vad, voice_ended_at, self.cancel.is_set)
        label = f"[DAS] Question try {attempt}/2:"
        if recording is None:
            print(f"{label} no speech detected ({audio_note})")
            return None
        self.timer.count("stt_calls")
        try:
            text, language = speech_to_text(recording[0], short_answer=True)
        except OfflineEnglishOnly as e:
            print(f"{label} offline speech-to-text could not understand it ({e}) ({audio_note})")
            return None
        request.heard_lang = language
        answer = request.understand(text)
        print(f"{label} STT heard {text!r} (language {language}) -> {answer or 'unclear'} ({audio_note})")
        return answer

    # ---------- after a ring ----------
    def listen_for_alert_answer(self, woke_at, understand, question, lang):
        """Called on the voice thread, with no LLM: listen at once; if that is unclear, ask
        `question` once and listen again. Returns (answer or None, language heard)."""
        request = ShortQuestion(question, None, None, understand, lang)
        self.player.new_turn()
        answer = self._hear_choice(request, woke_at, 1)
        if answer is None:
            self._state("speaking")
            voice_ended_at = self._say(question, lang)
            self._state("listening")
            answer = self._hear_choice(request, voice_ended_at, 2)
        return answer, request.heard_lang

    def _wait_until_quiet(self, still_wanted=lambda: True):
        """Let DAS finish what it was saying. False: give up (cancelled, too long, or no
        longer wanted)."""
        deadline = time.monotonic() + SPEAK_WAIT_SECONDS
        while not self._quiet():
            self._sync_captions()
            if not still_wanted() or self.cancel.is_set() or time.monotonic() > deadline:
                return False
            time.sleep(0.02)
        return True

    def _after_question(self):
        """Back to a normal turn: speaker open, nothing old in the mic."""
        self._in_approval = False
        self.player.start()
        self.mic.flush()
        self.wake.reset()
        self.vad.reset()

    def _quiet(self):
        with self._pending_lock:
            nothing_queued = self._pending == 0
        return nothing_queued and self.player.is_idle()

    def _spoken_approval(self, request):
        """Runs on the voice thread. See the module docstring."""
        gate = self.gate
        self._in_approval = True
        try:
            # 1. let DAS finish what it was saying
            if not self._wait_until_quiet(lambda: gate.is_open(request.id)):
                if gate.is_open(request.id):
                    gate.resolve(request.id, False)       # cannot ask safely: that is a no
                return                                    # else: a button already answered
            for attempt, line in enumerate((request.question, "Please say yes or no."), start=1):
                self._question_lines.add(line)
                voice_ended_at = self._say(line)          # 2. ask (then ask again once)
                if request.listen_from is None:
                    request.listen_from = time.perf_counter()
                if not gate.is_open(request.id):
                    return                                # a button answered while DAS was talking
                answer = self._listen_for_answer(request.id, voice_ended_at, attempt)
                if answer is None:
                    return                                # a button answered while we listened
                if answer in ("yes", "no"):
                    gate.resolve(request.id, answer == "yes")
                    return
            gate.resolve(request.id, False)               # still unclear after the second try: no
        except Exception as e:
            print(f"[DAS] Approval error: {type(e).__name__}: {e}")
            gate.resolve(request.id, False)
        finally:
            self._after_question()

    def _say(self, text, lang=QUESTION_LANG):
        """Speak one line and wait until it has been played, then close the speaker.
        Returns the time (perf_counter) when its last sound reached the room."""
        self.player.start()
        self.timer.start_once("tts_first_audio")
        self.timer.count("tts_calls")
        clips = trim_trailing_silence(synthesize(text, lang))            # no dead air after the question
        self.player.add(text, clips)
        deadline = time.monotonic() + SPEAK_WAIT_SECONDS
        while not self.player.is_idle() and time.monotonic() < deadline and not self.cancel.is_set():
            self._sync_captions()
            time.sleep(0.02)
        self._sync_captions()
        sound_ended = time.perf_counter() + self.player.output_latency()
        self.player.close()          # stop() waits for the device to finish playing
        return sound_ended

    def _listen_for_answer(self, approval_id, voice_ended_at, attempt):
        """Listen for yes or no. Returns "yes", "no", "unclear", or None if someone else (a
        button) answered first."""
        gate = self.gate
        recording, audio_note = listen_short(
            self.mic, self.vad, voice_ended_at,
            lambda: not gate.is_open(approval_id) or self.cancel.is_set())
        label = f"[DAS] Approval try {attempt}/2:"
        if not gate.is_open(approval_id):
            print(f"{label} answered by a button while listening ({audio_note})")
            return None
        if recording is None:
            print(f"{label} no speech detected -> unclear ({audio_note})")
            return "unclear"
        self.timer.count("stt_calls")
        try:
            text, language = speech_to_text(recording[0], short_answer=True)
        except OfflineEnglishOnly as e:
            print(f"{label} offline speech-to-text could not understand it ({e}) -> unclear ({audio_note})")
            return "unclear"
        answer, reason = parse_answer_explained(text)
        print(f"{label} STT heard {text!r} (language {language}) -> {answer}: {reason} "
              f"[recording {len(recording[0]) / config.SAMPLE_RATE:.1f} s; {audio_note}]")
        if not gate.is_open(approval_id):
            return None
        return answer

    # ---------- barge-in ----------
    def _interrupted(self, frame):
        if self._in_approval:
            return False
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
            # History keeps only what was really said out loud, minus the questions asked for a
            # TOOL (approvals, "morning or the evening?"): the history has no tool calls, so the
            # model would read them as its own words and ask them itself next time.
            said = " ".join(s for s in spoken_sentences if s not in self._question_lines)
            self.agent.add_assistant((said if complete else said + "…") if said
                                     else ("" if complete else "…"))

        if self._error is not None:
            self._report_error(self._error)

        first_audio = self.player.first_audio_at
        if first_audio is not None:
            self.timer.stop("tts_first_audio", at=first_audio)
            if self.speech_end_at is not None:
                # Only the user's answering time that happened BEFORE the first sound counts
                # as not-DAS's-fault. (If the first sound is the approval question itself, the
                # user had not started answering yet, so nothing is subtracted.)
                total = (first_audio - self.speech_end_at) * 1000
                total -= self.timer.waited_between(self.speech_end_at, first_audio)
                self.timer.set("total", max(0.0, total))
        self.timer.extra["interrupted"] = barge_in
        self.timer.extra["tts_engine"] = failover.health().engines["tts"]
        if uses_history:
            self.timer.extra.update(getattr(self.agent, "last_turn", None) or {})   # model and tokens
        return TurnResult(barge_in, spoken, self._error)

    # ---------- messages to the UI ----------
    def _sync_captions(self):
        """Show the sentences that have started playing; switch to "speaking" for new ones."""
        started = self.player.spoken_texts()
        if len(started) > self._shown:
            if self._state_name in ("thinking", "tool"):
                self._state("speaking")
            self._shown = len(started)
            self._caption(" ".join(started), final=False)

    def _tool_state(self, name, tool=None):
        self._state(name, tool)

    def _state(self, name, tool=None):
        if name == "thinking" and not self.player.is_idle():
            name = "speaking"        # a tool finished while DAS is still talking
        self._state_name = name
        self.send({"type": "state", "state": name, "tool": tool if name == "tool" else None})

    def _caption(self, text, final):
        self.send({"type": "caption", "who": "das", "text": text, "lang": self._lang(), "final": final})

    def _lang(self):
        return self.lang if self.lang in ("ml-IN", "en-IN") else "en-IN"

    def _report_error(self, error):
        self.send({"type": "state", "state": "error", "tool": None})   # first: other states clear the text
        print(f"[DAS] Error: {console_line(error, self.ctx.private)}")     # full detail: console only
        self.send({"type": "error", "message": friendly_message(error)})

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

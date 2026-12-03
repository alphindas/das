"""The main story: sleep -> wake -> listen -> understand -> think -> speak.

Barge-in: if you interrupt while DAS is thinking or talking, the reply stops and
DAS goes straight back to listening (no second wake word needed).
"""

import re
import time

from backend import config
from backend.audio.player import Player
from backend.audio.record import MicError, Microphone, SileroVAD, record_command
from backend.audio.stt import speech_to_text
from backend.audio.wake import load_wake_model, wait_for_wake_word
from backend.brain.agent import Agent
from backend.errors import console_line, friendly_message
from backend.observability.latency import TurnTimer
from backend.safety.approve import ApprovalGate
from backend.tools.executor import Executor
from backend.turn import Turn

ERROR_SHOW_SECONDS = 2.0     # how long the orb stays in the error state
MIC_RETRY_SECONDS = 3        # when the microphone cannot be opened (start-up, unplugged)
WAKING_SECONDS = 0.3         # lets the "waking" flash play; the mic keeps buffering meanwhile
TEST_PHRASE = "test approval"


class Assistant:
    def __init__(self):
        self.ui = None                       # set by attach_ui()
        self.gate = ApprovalGate(self.send)
        self.executor = Executor()
        self.state = "sleeping"
        self.mic = None
        self.player = None

    # ---------- talking to the UI ----------
    def attach_ui(self, ui):
        self.ui = ui

    def send(self, message):
        if self.ui is not None:
            self.ui.send(message)

    def set_state(self, name):
        self.state = name
        self.send({"type": "state", "state": name, "tool": None})

    def levels(self):
        """(mic, speech) loudness for the UI. Each is only non-zero in its own state."""
        mic = self.mic.level if self.mic and self.state in ("listening", "approval") else 0.0
        speech = self.player.level if self.player and self.state in ("speaking", "approval") else 0.0
        return mic, speech

    def show_error(self, error):
        print(f"[DAS] Error: {console_line(error)}")       # full detail: console only
        self.send({"type": "state", "state": "error", "tool": None})   # first: other states clear the text
        self.send({"type": "error", "message": friendly_message(error)})
        self.state = "error"
        time.sleep(ERROR_SHOW_SECONDS)

    # ---------- the loop ----------
    def run(self):
        self.agent = Agent()
        self.wake = load_wake_model()
        self.vad = SileroVAD()
        self.mic = Microphone()
        self.player = Player()
        self.open_microphone_when_ready()     # the speaker is opened per reply, see Player.start()
        self.mic.watch_devices()
        print(f"[DAS] Ready (barge-in: {config.BARGE_IN}). Press Ctrl+C to quit.")

        barged_in = False
        preroll = None
        try:
            while True:
                try:
                    barged_in, preroll = self.one_round(barged_in, preroll)
                except MicError as e:
                    barged_in = False
                    self.show_error(e)
                    try:
                        self.mic.restart()
                    except Exception as restart_error:   # try again on the next loop
                        print(f"[DAS] Could not reopen the microphone: {restart_error}")
                except Exception as e:                    # keep DAS alive if one request fails
                    barged_in = False
                    self.show_error(e)
        except KeyboardInterrupt:
            print("\n[DAS] Bye!")
        finally:
            self.set_state("sleeping")
            self.player.stop()
            self.player.close()
            self.mic.stop()

    def open_microphone_when_ready(self):
        """Open the mic. Right after Windows login the audio system may not be ready yet, so
        do not crash: show the error orb and try again every few seconds."""
        while True:
            try:
                self.mic.start()
                return
            except Exception as e:
                print(f"[DAS] The microphone is not ready ({type(e).__name__}); trying again.")
                self.show_error(e)
                time.sleep(MIC_RETRY_SECONDS)
                try:
                    self.mic._refresh()           # forget the old device list
                except Exception:
                    pass

    def one_round(self, barged_in, preroll):
        """One wake -> listen -> answer round. Returns (barged_in, preroll) for the next one."""
        timer = TurnTimer()

        if barged_in:
            self.set_state("listening")            # already awake: no wake word needed
        else:
            self.set_state("sleeping")
            timer.set("wake", wait_for_wake_word(self.wake, self.mic))
            self.set_state("waking")
            time.sleep(WAKING_SECONDS)
            self.set_state("listening")

        recording = record_command(self.mic, self.vad, preroll=preroll)
        if recording is None:
            print("[DAS] Didn't hear anything.")
            return False, None
        audio, quiet_seconds = recording
        speech_end_at = time.perf_counter() - quiet_seconds
        timer.set("vad", quiet_seconds * 1000)

        self.set_state("thinking")
        timer.start("stt")
        timer.count("stt_calls")
        text, lang = speech_to_text(audio)
        timer.stop("stt")
        for stage in ("wake", "vad", "stt"):
            self.send_latency(timer, stage)
        if not text:
            return False, None
        self.send({"type": "caption", "who": "user", "text": text, "lang": lang, "final": True})

        turn = Turn(self.agent, self.player, self.mic, self.wake, self.vad,
                    self.send, timer, lang, speech_end_at, gate=self.gate, executor=self.executor)
        self.player.start()       # opening takes 0.25-0.4 s; it overlaps with the LLM thinking
        try:
            if config.DEV and self.is_test_phrase(text):
                # Runs the hidden test tool through the real approval path (spoken + buttons).
                result = turn.run(script_tool="test_action")
            else:
                result = turn.run(user_text=text)
        finally:
            self.player.close()   # closed again before we listen for the wake word
            # Mail and calendar turns are private: no words of them reach the console.
            if turn.ctx.private:
                print(f"[You ({lang})] (hidden: mail/calendar turn)")
            else:
                print(f"[You ({lang})] {text}")

        if turn.ctx.private:
            print("[DAS] (reply hidden: mail/calendar turn)")
        else:
            print(f"[DAS] {result.spoken}{'…' if result.barge_in else ''}")
        timer.finish()
        for stage in ("llm_first_token", "tts_first_audio", "total"):
            self.send_latency(timer, stage)
        if result.error is not None:
            time.sleep(ERROR_SHOW_SECONDS)

        if result.barge_in:
            # "voice" mode keeps the last 0.5 s so your first words are not lost.
            # In "wake" mode that audio is the wake word itself, which is not part of the command.
            return True, (self.mic.recent() if config.BARGE_IN == "voice" else None)
        return False, None

    def send_latency(self, timer, stage):
        if stage in timer.values:
            self.send({"type": "latency", "stage": stage, "ms": timer.values[stage]})

    @staticmethod
    def is_test_phrase(text):
        """DAS_DEV only: saying "test approval" shows the Approve / Cancel buttons."""
        return re.sub(r"[^a-z ]", "", text.lower()).strip() == TEST_PHRASE

# Decisions



\## Phase 1 - Voice loop (2026-12-01)



\*\*What:\*\* Wake word -> record -> speech-to-text -> LLM -> text-to-speech, in one file (das.py).



\*\*Decisions\*\*

\- Runs natively on Windows (Python 3.11), not WSL. Why: direct access to mic, speakers,

&#x20; desktop UI and PC control. WSL was tried as an option but needs extra audio setup.

\- Wake word: openWakeWord. Why: free, runs on CPU, lets me train my own "Hey DAS" model.

&#x20; Alternative: Porcupine (good, but needs an account key and limits custom words on free tier).

\- Speech-to-text: Sarvam saaras:v4 with language auto-detect. Why: strong on Malayalam and

&#x20; mixed Malayalam-English. Alternative: Whisper (weaker on Malayalam, kept as an English fallback idea).

\- LLM: Groq, openai/gpt-oss-120b, reasoning\_effort="low". Why: free tier and very fast. Low

&#x20; reasoning keeps replies quick and stops hidden "thinking" from using up the token limit.

\- Text-to-speech: Sarvam bulbul:v3, voice "shubh", replies in the language I spoke.

\- End of speech: simple loudness check (stop after 1.2 s of quiet). Known weakness: noisy rooms.

&#x20; Plan: replace with silero-vad in Phase 2.

\- Memory: last 20 messages + system prompt, in RAM only (lost on restart).


## Phase 3 - Particle UI (2026-12-01)

**What:** Electron + React + Three.js desktop app in `ui/`, with a demo mode. Built
before the Phase 2 backend restructure so the look could be judged first. No Python
code changed. The wake word stays "Hey Jarvis": training "Hey DAS" is blocked
because Colab moved to Python 3.13 and piper-phonemize has no wheel for it.

**Decisions**

- Plain JavaScript. Why: simpler to set up and explain. Alternative: TypeScript
  (catches message mistakes earlier, but more to learn and explain).
- Plain Three.js in one React component. Why: the 60 fps loop is explicit and React
  never re-renders per frame. Alternative: react-three-fiber (shorter, more hidden).
- Orb: 20,000 points moved by a vertex shader on the GPU. Each of the 8 states has a
  weight that fades towards 0 or 1, and shape and colour are the weighted mix. Why:
  smooth even if the state changes in the middle of a fade. Alternative: blend only
  "previous" and "current" state (simpler, but jumps when interrupted).
- Ring spin angle is added up in JavaScript. Why: "time x speed" in the shader makes
  the rings jump when the token rate changes.
- Colours are written to the screen as they are. Converting them again in the shader
  turned orange into yellow.
- Window: dark, frameless, 480x720, resizable, minimum 380x560. Alternative: a
  transparent floating orb (striking, but awkward on Windows).
- Closing the window hides it to the tray. "Always on top" and "Start with Windows"
  are off by default. Start with Windows runs the last built copy (`npm run build`).
- Demo mode is only on when asked for (`npm run demo`, tray or Settings) and is never
  saved. It sends the same messages as the backend, so both use one code path.
- Build tool: electron-vite. Malayalam font is bundled, so it works offline.
- Electron: contextIsolation on, nodeIntegration off, sandbox on, strict Content
  Security Policy, no browser permissions.
- Only the message format was fixed (`docs/ARCHITECTURE.md`); no backend yet.
  Alternative: a small temporary server around das.py (rewritten in Phase 2 anyway).

**Security: protecting the WebSocket**

- Risk: any website in the browser can connect to `ws://127.0.0.1:8765` and could
  send a fake "approve".
- Decision: the backend makes a random token at every startup, saves it to
  `%LOCALAPPDATA%\DAS\ws_token`, and accepts a connection only if the `Origin` header
  is allowed **and** the first message carries that token.
- **Status: the UI side is built. The backend must enforce this in Phase 2.** Nothing
  checks it yet.
- Token as first message. Why: keeps it out of URLs and logs. Alternatives: `?token=`
  in the URL (gets logged); the WebSocket subprotocol header (misuses that field).
  Browsers cannot set custom headers on a WebSocket.
- Token file in LocalAppData. Why: per-user and outside the repo, so it cannot be
  committed. `DAS_WS_TOKEN` overrides it for testing.
- The built UI is served as `app://das`, not `file://`. Why: gives an Origin that web
  pages and local HTML files cannot use.
- Added `approval_resolved` to the messages, so a spoken "yes" in the backend can
  also remove the on-screen buttons.


## Phase 2 - Backend restructure + speed (2026-12-02)

**What:** `das.py` (untouched) became the `backend/` package: streaming LLM + TTS by
sentence, barge-in, silero-vad, a latency line per turn, and the WebSocket server the
Phase 3 UI connects to. The WebSocket security rules from Phase 3 are now enforced by
the backend (this closes the "not enforced yet" status of that entry).

**Decisions**

- **Barge-in by wake word (default), by voice as an option (`DAS_BARGE_IN=voice`).**
  Why: with speakers, DAS's own voice reaches the mic. A voice-activity trigger would
  make DAS interrupt itself. The wake-word model is trained to ignore most speech and
  is far less likely to fire on DAS's voice. Voice mode is only safe with headphones.
  Alternative: echo cancellation (hard on Windows, a lot to explain).
- **silero-vad as an ONNX file, run with onnxruntime, no torch.** Why: torch is
  about 2 GB and we only need one small model. The model file is downloaded once and
  checked against a SHA-256, into `backend/models/` (not committed).
  Alternative: the `silero-vad` pip package (pulls in torch).
- **Plain threads for the voice work, asyncio only for the WebSocket server.** Why:
  the mic, speaker and `requests` calls are blocking, so threads are the simplest fit.
  WebSocket handling is naturally asyncio. They meet at one place:
  `call_soon_threadsafe`. Alternative: everything in asyncio (needs async versions of
  every library call).
- **`websockets` library, not FastAPI.** Why: we only need one WebSocket endpoint; it
  has the Origin check built in. CLAUDE.md now says so too. FastAPI can be added in Phase 4
  if HTTP endpoints are needed.
- **One REST call to Sarvam per sentence, not Sarvam's streaming TTS.** Why: simple
  and easy to cancel between sentences; each sentence is short, so the first one is
  ready quickly. Cost: more requests (counted as `tts_calls` in the latency log), and
  a small gap between sentences is possible. Alternative: the streaming WebSocket TTS
  (lower first-audio time, more code and state to manage). Re-check with real numbers
  in Phase 9.
- **Local fallbacks (faster-whisper, Piper) deferred.** Why: Sarvam has been reliable
  in tests, and the fallbacks need big downloads. Without them, a Sarvam outage shows
  an error state and DAS stays quiet. To do before Phase 9.
- **History keeps only what was spoken, plus "…".** After a barge-in the model must
  not think it said things the user never heard. A barge-in before any audio stores
  just "…".
- **Reasoning never leaves the LLM class.** Only `delta.content` is spoken, shown or
  stored. Reasoning pieces are counted for the token rate only.
- **Date in the system prompt, rebuilt every turn (fix).** The model said Joe Biden is
  the current US president and insisted when corrected. It now gets today's date, is
  told its knowledge is old, to say "I can't check live information yet" for anything
  that may have changed, and to accept corrections. Real web search comes in Phase 4.
- **Latency stages** are defined in `docs/ARCHITECTURE.md`. `total` is "you stopped
  talking" to "first sound", because that is the wait the user feels.

**Choices made without asking (small, easy to change)**

- The port is bound with `SO_EXCLUSIVEADDRUSE` before the token is written, so a busy
  port never overwrites the token of a running DAS.
- After a failed turn the orb stays in the error state for 2 seconds.
- The "waking" state is shown for 0.3 s (the mic keeps buffering, nothing is lost).
- Threads that are stuck in a web request get 2 s to stop; after that DAS carries on
  and throws their result away.
- Spoken "yes" for approvals is not built; only the buttons (and the DAS_DEV test
  phrase). It arrives with the tools in Phase 4.

**Wake-word bug fix (2026-12-02)**

- Symptom: "Hey Jarvis" needed 2-3 tries with `backend.main`, but worked first time with das.py.
- Checked and ruled out, with measurements: frames are 1280 int16 mono samples at 16 kHz, as
  in das.py; none dropped (no overflow flags, no queue backlog, even with the UI animating);
  in order and real time; `reset()` called once per wait. Recording the room with a
  das.py-style stream and the backend Microphone at the same time gives identical samples.
  Offline, both paths give identical scores (now a test: `tests/test_wake.py`).
- Suspected next: the backend kept a speaker stream open all the time (das.py never has it
  open while listening for the wake word). Tested with a real voice A/B
  (6 tries each): das.py style 0/6, mic + open speaker 0/6, mic without speaker 1/6, with
  peaks of 0.25-0.5 in all three. So the speaker stream was **not** the cause.
- **Real cause:** Alphin's "Hey Jarvis" scores 0.25-0.5 with the stock `hey_jarvis` model,
  just under the 0.5 threshold, in every setup. The earlier first-try wakes with das.py were
  luck near the edge, not a difference in code.
- **Fix:** `DAS_WAKE_THRESHOLD=0.3` in `.env`. It now wakes reliably. Risk: more false
  wakes; watch for them. Alternative: keep 0.5 and train a model on his voice (below).
- Kept anyway: the speaker is opened for each reply and closed before DAS sleeps. It
  matches das.py, costs about 50 ms hidden behind the LLM's thinking, and means nothing is
  playing while DAS listens.
- Kept: `DAS_WAKE_DEBUG=1` prints the peak wake score once per second when above 0.1, and
  `tests/test_wake.py` checks the backend gives exactly das.py's scores for the same audio.

**Follow-ups**

- Custom verifier trained on Alphin's voice (openWakeWord's `custom_verifier_models`), so
  the threshold can go back up without missed wakes. Or the custom "hey_das" model, once
  training works again.
- Local fallbacks for STT and TTS (faster-whisper, Piper), before Phase 9.

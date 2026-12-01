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

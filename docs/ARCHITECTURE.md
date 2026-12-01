# DAS architecture

The Python backend does the voice work (mic, speech-to-text, LLM, voice). The
desktop UI only **shows** what is happening and collects your on-screen
Approve / Cancel. They talk over one WebSocket on this PC.

```
backend (Python, Phase 2)  <--- ws://127.0.0.1:8765/ws --->  ui (Electron)
```

**Status:** the UI is built. `backend/main.py` does not exist yet. Everything the
backend must do below is a requirement for Phase 2 and is **not enforced yet**.
Until then, use the UI's demo mode.

## UI overview

| Part | File | Job |
|---|---|---|
| Electron main | `ui/src/main/index.js` | Window, tray, desktop settings, reads the token, serves the built UI as `app://das` |
| Preload | `ui/src/preload/index.js` | The only bridge between the page and Electron |
| App | `ui/src/renderer/src/App.jsx` | Connects either demo or backend, passes data to the screen |
| UI state | `ui/src/renderer/src/appState.js` | What each message changes |
| Real connection | `ui/src/renderer/src/connection/socket.js` | Authenticates, reconnects |
| Demo | `ui/src/renderer/src/connection/demo.js` | Fake backend that sends the same messages |
| Orb | `ui/src/renderer/src/orb/` | 20,000 particles, moved on the GPU |

Electron safety settings: `contextIsolation: true`, `nodeIntegration: false`,
`sandbox: true`, a Content Security Policy that only allows network access to the
backend (plus the Vite dev server in dev mode), no new windows, no navigation,
and all browser permissions (mic, camera and so on) denied.

Run it from the `ui` folder: `npm install`, then `npm run demo` (demo) or
`npm run dev` (waits for the backend).

## Security: who may connect

### The problem

Any website open in your browser can try `new WebSocket('ws://127.0.0.1:8765/ws')`.
The browser's cross-site (CORS) protection does **not** block WebSockets. Without
checks, a web page could read your captions, or send a fake `approve` and make DAS
send an email.

### What the backend must do (Phase 2)

1. **Listen on `127.0.0.1` only**, never `0.0.0.0`. If port 8765 is already taken,
   stop with a clear error.
2. **Make a new random token at every startup:** `secrets.token_urlsafe(32)`.
   Write it to `%LOCALAPPDATA%\DAS\ws_token` **before** opening the port. Write to
   a temporary file first, then `os.replace`, so the UI never reads half a token.
   Delete the file on a clean exit. Never print or log the token, and never put it
   in the repo.
3. **Check the `Origin` header before accepting** the connection (reject with
   HTTP 403). Allow only:
   - `app://das` (the built UI)
   - `http://localhost:5173` (dev server), **only** when the backend runs in dev
     mode (`DAS_DEV=1`)

   Reject everything else, including a missing Origin, `null` (any website can
   produce it using a sandboxed iframe) and `file://`.
4. **Require the token as the first message**, within 3 seconds:
   `{"type":"auth","token":"..."}`. Compare with `secrets.compare_digest`. If it
   is wrong, late or not an `auth` message, close with code **4401**. Before this
   succeeds, send nothing and act on nothing.
5. **After success**, send `{"type":"auth_ok"}`, then the current `state` and any
   approvals still waiting.

Both checks are needed. The Origin check stops web pages, because a page cannot
fake its Origin. Other programs can fake any Origin, so they are stopped by the
token.

### Approval rules (backend)

- Each approval gets a new, unique id (for example `secrets.token_hex(8)`).
- Accept `approve` only for an id that is waiting **right now**, and only **once**.
- Only the JSON value `true` for `ok` means yes. Anything else means no.
- No answer, a timeout or a lost connection never means yes.
- When an approval is settled in any way (button, spoken "yes", timeout), send
  `approval_resolved`.

### What the UI does (built now)

- The Electron main process reads the token. It uses the `DAS_WS_TOKEN`
  environment variable if set (meant for testing), otherwise the file
  `%LOCALAPPDATA%\DAS\ws_token`. A leftover `DAS_WS_TOKEN` overrides the file and
  will get the connection rejected.
- It reads the token again before **every** attempt, so a backend restart needs
  no UI restart.
- It sends the token as the first message. It is not put in the URL, because URLs
  often get logged.
- It ignores every message until `auth_ok`, and sends nothing but `auth` before it.
- It sends one answer per approval, even on a double click. Neither button has
  focus by default. Pending approvals expire when the connection drops.
- Demo mode never opens the connection, and switching modes clears the screen, so
  fake and real data never mix.
- All backend text is shown as plain text, never as HTML.

### What this does not protect against

A program already running **as your Windows user** can read the token file. Also,
if another program takes port 8765 while the backend is not running, the UI will
send it whatever token is in the file, and that program could then show fake
captions or approvals. Clicking Approve there reaches only that program, not DAS.
The token it learned stops working when the backend next starts and makes a new one.

## Message format

Each WebSocket message is one JSON object with a `type`. The UI ignores unknown
types and unknown states.

### Backend to UI

| Message | Meaning |
|---|---|
| `{"type":"auth_ok"}` | Token accepted |
| `{"type":"state","state":S,"tool":T}` | Change the orb. `S`: `sleeping`, `waking`, `listening`, `thinking`, `tool`, `speaking`, `approval`, `error`. `T` is used only with `tool`: `mail`, `browser`, `calendar`, `pc`, `code`, `jobs` |
| `{"type":"levels","mic":0.4,"speech":0}` | Loudness from 0 to 1, about 30 times a second. The backend scales raw audio to this range. If these stop for 250 ms, the UI treats it as silence |
| `{"type":"tokens","rate":180}` | LLM tokens per second (rings spin faster, up to 500) |
| `{"type":"caption","who":"user","text":"...","lang":"ml-IN","final":false}` | `who`: `user` or `das`. `lang`: `en-IN` or `ml-IN`. `text` is the **whole caption so far**, not just the new words. Send `final: true` on the last one |
| `{"type":"tool_call","name":"mail.search_inbox","ms":842}` | A tool finished |
| `{"type":"latency","stage":"stt","ms":640}` | Time for one stage: `wake`, `stt`, `llm_first_token`, `tts_first_audio`, ... |
| `{"type":"approval","id":"...","text":"Send this email to ...?"}` | Ask for a yes. The text should say exactly what will happen. Also send `state: approval` |
| `{"type":"approval_resolved","id":"...","ok":false}` | The approval is settled; the UI removes the buttons |
| `{"type":"error","message":"..."}` | Error text. Send `state: error` **first**, because changing to any other state clears the message |

### UI to backend

| Message | Meaning |
|---|---|
| `{"type":"auth","token":"..."}` | Must be first |
| `{"type":"approve","id":"...","ok":true}` | The button the user pressed |
| `{"type":"settings","values":{...}}` | **Not sent yet.** Reserved for wake sensitivity, voice, language and mic in Phase 2 |

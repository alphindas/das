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
  matches das.py, costs about 0.25-0.4 s to open (measured) hidden behind the LLM's thinking, and means nothing is
  playing while DAS listens.
- Kept: `DAS_WAKE_DEBUG=1` prints the peak wake score once per second when above 0.1, and
  `tests/test_wake.py` checks the backend gives exactly das.py's scores for the same audio.

**Follow-ups**

- Custom verifier trained on Alphin's voice (openWakeWord's `custom_verifier_models`), so
  the threshold can go back up without missed wakes. Or the custom "hey_das" model, once
  training works again.
- Local fallbacks for STT and TTS (faster-whisper, Piper), before Phase 9.


## Phase 4 - Tools + safety (2026-12-02)

**What:** DAS can now do things. The LLM calls tools (streaming, in `backend/brain/agent.py`);
tools are plain Python functions with a JSON schema and a risk level, listed in one place
(`backend/tools/registry.py`). PC tools, web tools, spoken + on-screen approvals, the
injection guard, the `tool` orb state, and tool-choice evals. Details: `docs/ARCHITECTURE.md`
("Tools and safety").

**The most important point: how DAS is protected from prompt injection**

- **Regex detection is only an early warning.** `guard.find_injection` looks for known
  phrases ("ignore previous instructions", fake SYSTEM lines, ...). Attackers can rephrase,
  translate or hide text, so a miss proves nothing and it must never be relied on.
- **The real protection** is structural and does not depend on recognising any wording:
  1. text from the web, search results and the clipboard is wrapped as DATA and sets the
     turn's **untrusted flag**;
  2. once the flag is set, **every action tool needs approval** (spoken or button) in that
     turn, and **external** tools (send, delete, buy, post) always need it, flag or not;
  3. the approval question says exactly what will happen, and only a clear yes counts.
  So even if a page fully convinces the model to "open the calculator" or "send my files",
  the user hears the question first.
- Known gaps, not fixed in this phase: (a) a read tool is never asked about, so a page could
  make the model `read_page` an attacker's URL with conversation text in the address
  (data leaves through the request; nothing sensitive is in the context yet, but mail and
  memory later will be); (b) the model's spoken summary of a bad page becomes history, and
  history is not marked untrusted; (c) a tool call that happens before the untrusted text
  is read in the same round is not covered. Candidates for a later phase: ask before
  `read_page` to a host that is not in the user's words or the search results once the
  flag is set.

**Decisions**

- **MCP: later, not now.** DAS is one program and is the only user of its tools. Plain
  functions are faster (no extra process or protocol), easier to test and to explain.
  MCP pays off if the tools must be shared with other programs (Claude Code or Desktop) or
  when reusing ready-made servers (GitHub, Gmail). Each tool module has the same shape
  (name, schema, function), so wrapping one as an MCP server later is a small step.
  Revisit in Phase 7 or 8.
- **Web search: Tavily free tier** (1,000 searches a month, no card, made for AI agents).
  Results come back to our code, so the guard can wrap them. Alternatives: DuckDuckGo via
  an unofficial library (no key, but can break or be rate-limited and is a grey area);
  Groq's built-in browser search (free for now, but Groq feeds results straight into the
  model, so the guard never sees them); Brave (since Feb 2026 a $5 monthly credit that
  needs a card and has no spending cap). Pages are read locally with `requests` +
  `trafilatura`. Limit to remember: 1,000 searches a month; a missing or used-up key is a
  tool error and DAS says it can't check live information.
- **Three risk levels** (`read`, `local`, `external`) instead of "every action asks".
  Why: "volume up" and "open Notepad" asking every time would be unusable by voice.
  The untrusted flag is what keeps `local` actions safe. Alternative: strict two levels
  (safest, many "yes" answers).
- **The untrusted flag lasts for one turn and then resets.** Tool results are not kept in
  history, only what DAS said. Known gap (b) above.
- **Spoken approvals: DAS finishes speaking, says the question, closes the speaker, flushes
  the mic, then listens.** Why: with speakers, DAS's own voice ("...yes please...") or what
  was said while it talked could be heard as an answer. Barge-in is off during the question.
  Unclear or silence: asked again **once**, then no. Words: yes/yeah/yep/okay/haan/sheri/
  shari/ശരി/athe/അതെ and no/nope/cancel/stop/venda/വേണ്ട/illa/ഇല്ല (plus "not", "never",
  "nah"). Answers longer than 4 words, or a mix of yes and no ("yes no", "not okay"), are
  unclear. Questions are in English for now; Malayalam answers are understood.
- **The 4-tool-call limit** ends with one more model round without tools, told to say that
  it stopped and why, so the message comes in the user's language.
- **`open_path`:** inside the user folder, `D:\das` and `DAS_ALLOWED_FOLDERS` (additive).
  Real path after `..`/symlink/junction resolution. A long list of program and script
  extensions is refused, including the requested ones plus `.url .pif .application .msp
  .dll .sys .gadget` (added by me: Windows runs or installs those too). `.lnk` shortcuts are
  refused outright (simpler and safer than following them). Opened with `os.startfile`, never
  a shell string.
- **`open_app`** is an allow-list of six apps (Notepad, Calculator, File Explorer, Chrome,
  VS Code, Settings); the model picks a name, never a path. **`open_site`** is a fixed table
  of five sites; the model picks a name, never an address.
- **`read_page`** cannot reach our own network: the host name is resolved, every address
  must be public, redirects are followed by hand and re-checked at every hop, and the real
  connection peer is checked as well. Remaining gap: a DNS answer that changes between our
  check and the connection (rebinding); the peer check after connecting covers the common
  case when urllib3 exposes the socket.
- **Search results are untrusted too** (titles, snippets, URLs): wrapped by the guard and
  they set the flag.
- **Volume** uses Windows media keys (no extra package): about 2% per step, 5 steps by
  default. "Set to 40%" would need `pycaw`; left out. **Screenshot** is saved to
  `Pictures\DAS` and the path is read back; the LLM cannot see images.
- **Evals** (`evals/run_evals.py`): 24 commands (the 20 planned, 3 of them `open_site`, plus 4 chit-chat ones that
  must use no tool; about half in Malayalam), run 3 times each, mean accuracy with min and max. Text-level only: tools are not run and speech
  recognition is not involved (Malayalam STT accuracy is Phase 9). Result on 2026-12-02: **mean 100%
  (min 100%, max 100%)** over 3 runs of 24 commands (`evals/results-2026-12-02.json`). Read this
  with care: the commands are clear one-step requests, so a perfect score shows the tool
  descriptions work, not that DAS handles ambiguous or multi-step requests. Phase 9
  expands the set to 50+ with harder cases.

**Choices made without asking (small, easy to change)**

- The tool timeout is the timeout of each tool's own network call (15 s at most); there is
  no separate watchdog thread.
- A guard hit is shown by adding "(possible prompt injection)" to the `tool_call` name in the
  side panel, instead of a new message type (the UI needed no change).
- In the approval state the orb's mic and speech levels are both sent.
- The DAS_DEV "test approval" phrase now runs a hidden fake external tool through the real
  path, so it tests the spoken answers as well as the buttons.


**Phase 4 test-run fixes (2026-12-02)**

Four problems found while testing Phase 4 by voice.

1. **Spoken answers were often "unclear" on the first try.**
   - *Measured cause:* after DAS's last sound there were about 150-180 ms of silence inside
     Sarvam's clip, then `close()` on the speaker took about 245 ms, then my own 250 ms
     pause, and after that everything in the mic queue was thrown away. That is about
     650 ms in which a quick "Yes." was deleted. On the second try you wait for
     "Please say yes or no.", so you answer later and it worked. (This also explains
     "test approval" failing twice: a long question invites an immediate answer.)
   - *Also fixed:* the VAD rules for a command (0.2 s of speech needed, a 0.1 s dip resets
     it) can miss a short "no" or a two-syllable "sheri". Answers now use 0.1 s, 0.3 s and stop
     after 0.8 s of quiet.
   - *Fix:* the question's trailing silence is cut; there is no pause and no flush-all any
     more. Only audio captured **while DAS's voice was audible** (plus 0.1 s of echo) is
     dropped (`Microphone.keep_recent`); an answer that started after that is kept. The
     rule "ignore anything heard while DAS is still talking" still holds; the speaker is
     still closed before listening.
   - *Diagnostics:* every try prints one line: what STT heard (exact text), its language code,
     what `parse_answer` returned and why, how much audio was dropped and kept, and the VAD
     peak. If a try still fails, that line shows whether it was silence, a misspelling or a
     misunderstanding.
   - *Spellings:* the word lists now include Malayalam spellings of English words (യെസ്,
     ഓക്കേ, ഒക്കെ, നോ, കാൻസൽ), more Malayalam forms (ശെരി, വേണ്ടാ, ഹാ) and Devanagari
     (हाँ, हां, नहीं), because Sarvam picks the script from the language it detects. I could
     not record real clips here, so these are likely spellings, not observed ones: add what the
     log lines show. Not a cause I could prove from this PC: whether Sarvam mishears very short
     clips; the log line will show it.
   - Correction to an earlier note: opening the speaker takes 230-400 ms here, not 50 ms.
     It still overlaps with the LLM's thinking at the start of a turn, but the second
     approval prompt ("Please say yes or no.") now starts about a quarter of a second later.
2. **A plain URL in the clipboard was flagged as "tool-name".** The gist URL's file name
   contained a tool name (for example `read_page`), and `\b` treats "." and "/" as word
   edges. Web addresses are now removed before the patterns run (only "send ... to
   <address>" still sees them). Orders written next to a URL are still caught. The warning
   text no longer tells the model to refuse: it may still use the text as information
   (for example a URL you asked it to read), and the page it reads is wrapped and checked on its
   own. The system prompt says the same.
3. **Negative and inflated latency with approvals.**
   - `llm_first_token` was measured to the first *word*, which in a "read the clipboard and
     open Notepad" turn arrives only after the tool and your answer. It now stops at the
     first thing the model sends in its **first request** (a word or the start of a tool
     call).
   - `total` subtracted the whole approval time. When the first sound was the question
     itself, that made it negative. Now only the time the **user** spent answering (from
     the end of DAS's question until the answer) is recorded, and only the part before the
     first sound is subtracted. Result is never below zero.
   - `tts_first_audio` is timed from the first speech request of the turn, including the
     approval question (it went negative when the first request came after the question).
4. **The warning names its source.** It says "the web page text below" or "the clipboard text
   below" and to say it came from there. The console line and the side-panel entry name the source
   too ("possible prompt injection in the web page"). The model had mixed them up.

Tests: `tests/test_phase4_fixes.py` (real-looking STT spellings, the dropped-answer
timeline, the gist URL, source names, and latency with approvals).

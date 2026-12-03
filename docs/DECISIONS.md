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

## Phase 5 - Email + calendar (2026-12-02)

**What:** DAS can check Gmail, read a mail, send an email, look at the calendar and create an
event. Tools are in `backend/tools/mail_calendar.py`; the Google login is in
`backend/tools/google_auth.py`. Reading is a `read` tool. Sending and creating are `external`:
they always ask first (spoken question + on-screen card).

**Decisions (Alphin's, D1-D10)**

- **D1 Consent screen stays in "Testing" (changed from "In production").** Alphin first chose
  "In production", but publishing needs a verified domain for the home page / privacy-policy
  links, and there is none. Cost: **the refresh token ends after 7 days, so re-run
  `python -m backend.tools.google_auth` weekly.** DAS says so when the login has expired.
  Possible later fix: a GitHub Pages site verified in Google Search Console, then publish.
  Only the listed test user (Alphin's own account) can log in, which is fine for a personal app.
- **D2 Scopes: `gmail.readonly` + `gmail.send` (+ `calendar.events`).** The smallest set that
  does the job. No delete, no archive, no label changes. Alternative: `gmail.modify`.
- **D3 Drafts are on screen only.** DAS writes the text, shows it on the approval card, and sends
  only after "yes". Nothing is saved to Gmail Drafts (that would also change something outside
  the PC). Alternative: `gmail.compose`.
- **D4 Refresh token in Windows Credential Manager** (`keyring`, name `DAS` / `google`),
  encrypted with the Windows login. A token file would be a plain-text key to the mailbox.
  Only the refresh token and the scope list are stored (Credential Manager has a size limit).
- **D5 Contacts: `secrets/contacts.json`** (gitignored), `{"priya": "priya@example.com"}`.
  Replies use the address in the original mail. Alternative: Google Contacts (one more scope).
- **D6 Short spoken question, full text on the card.** The question says the exact address, the
  subject and the word count. The card shows the whole mail.
- **D7 Personal events only, no guests.** Google emails guests, so inviting people is a
  "send" in disguise. **Follow-up:** attendees, still behind approval, with every address listed.
- **D8 Official Google libraries** (`google-api-python-client`, `google-auth-oauthlib`): they
  handle token refresh correctly.
- **D9 Primary calendar only.**
- **D10 Timezone from Windows (`tzlocal`), override with `DAS_TIMEZONE` in `.env`.** The system
  prompt now also has the current time and timezone ("in two hours" needs it).

**Privacy trade-off (known and accepted):** to summarise a mail, its text is sent to **Groq**
(the LLM provider), as any text DAS reasons about is. The LLM is remote because the GPU has
4 GB. Anything in your mailbox that you ask DAS to read can therefore leave this PC. Alternative:
a local model, too weak for this on 4 GB.

**Nothing private in logs or on the console.** `logs/latency.jsonl` holds only timings and
counts (unchanged). Tools are marked `private`; when one runs, the voice loop prints
"(reply hidden)" instead of the spoken text, and the `[You]` line is hidden too. Google errors
become a short message with an HTTP status (never a subject, address or query). The approval
question and card go to the UI only.

**Safety design**

- Mail and calendar text is untrusted (anyone can mail or invite you): wrapped as DATA, guard
  warning, and the turn's untrusted flag, as for web pages.
- **The recipient is never decided by the model when replying.** `prepare` reads the original
  mail and takes the address from it (the `Reply-To` header if present, like a mail program,
  else `From`). If `Reply-To` differs from `From`, the spoken question and the card both say
  so, with both addresses. For a new mail, `to` is an address or a contact name; either way
  the question shows the exact address.
- What you approve is what runs: a new `prepare` step turns the model's arguments into final
  ones *before* the question; the question, the card and the action all use them.
- **Closed a Phase 4 gap:** once a mail or calendar tool has run in a turn, web tools
  (`web_search`, `read_page`) ask first. Otherwise an injected email could make the model
  leak mail text through a search query or a page address.
- Recipients with newlines (header injection) and subjects with newlines are refused. One
  recipient per mail; no Cc/Bcc.

**Not done:** attendees (D7), attachments (listed by name, never opened), forward/delete/archive,
mail Gmail returns as HTML-only is shown as crude text.

**Evals and rate limits.** The first Phase 5 eval runs hit Groq's rate limit and counted those
failures as wrong answers (a fake 78%, then 0%), and one run overwrote the Phase 4 results file.
`evals/run_evals.py` now: waits and retries on a rate limit (using the `retry-after` header when
Groq sends one, never longer than 90 s per wait); pauses 1 s between calls; counts calls that stay
rate limited as **not measured**, never as misses; stops early if 3 calls in a row are not
measured (quota used up); prints **INVALID RUN** and saves nothing if more than 20% of the calls
are not measured; and saves to a new `results-<date>-<time>.json` that never replaces a file.
Alternative considered: a fixed long sleep between calls. It makes every run slow even when
there is no problem. The numbers for the 10 new commands are still to be measured
(`python -m evals.run_evals --runs 1`, after the quota resets).

**Day-6 login warning.** Because of D1 (Testing mode), the login date is stored next to the
refresh token. From day 6, DAS prints a warning at startup and the UI shows an amber banner
(a new `notice` message, asked again every time the UI connects, so it disappears after a fresh
login). Day 7 or later says the login has probably ended. Logins stored before this change have
no date and get no warning until the next login. The check never raises: a keyring problem must
not stop DAS from starting. Alternative: only warn when a mail tool fails (too late, mid-request).

**Friendly error captions.** Raw API errors can contain organisation ids, limits and request ids,
so the UI never shows them. `backend/errors.py` maps an error to one sentence: a rate limit (HTTP
429) says "I've hit today's usage limit, try again later."; a rejected key, no internet and
everything else have their own short sentences. The full error still goes to the console (for a
mail or calendar turn, only its type, to keep private text out). Alternative: show the first
line of the error. It is useful, but it leaks account details onto a screen that may be shared.

**Model: hit Groq's daily token limit on `gpt-oss-120b`; switched to `gpt-oss-20b`** for testing,
with `DAS_LLM_MODEL=openai/gpt-oss-20b` in `.env` (no code change). The 20B model is weaker at
choosing tools and at Malayalam, so eval numbers from it are not comparable with 120B numbers:
note the model name in the results file (it is saved there). The tool list is also longer now
(mail and calendar), which uses more tokens on every request.
**Follow-up (Phase 9): `brain/router.py`** to send simple requests to the small model and only
use the big one when needed. That is also the real fix for the daily limit.

## WhatsApp drafts (2026-12-02, between Phase 5 and Phase 8)

**New build order: WhatsApp -> 8 -> 9 -> 7 -> 6.** Phase 7 (coding help) and Phase 6 (job agent)
are postponed until after memory/briefing and the proof phase (evals, numbers, demo), because
the proof phase needs a finished, measurable assistant and neither of those two is needed for
it. `CLAUDE.md` is updated to match.

**What:** `open_site` can open WhatsApp Web (`whatsapp`; Malayalam name വാട്സ്ആപ്പ്). A new tool
`whatsapp_draft(contact, text)` (risk `local`) opens WhatsApp Web's chat link
`https://web.whatsapp.com/send?phone=<number>&text=<text>`, so the chat opens with the message
typed in. **DAS never sends: Alphin presses Send.** (First version used the desktop app and
`wa.me`; see "Change" below.) Files: `backend/tools/whatsapp.py`, `backend/tools/contacts.py`.

**Rules**

- **The phone number comes only from `secrets/contacts.json`.** The model passes a contact
  *name*; a number in the arguments is refused, and an extra `phone` argument is rejected by the
  schema. A web page or an email cannot supply a number, because nothing but the file is read.
  The number is looked up in `prepare`, before any question, so the question shows the exact number.
- **Approval:** the existing rule. It is `local`, so it asks only when untrusted text (a web page,
  the clipboard, an email) was read earlier in the same turn; the question then names the contact
  and the number, and the card shows the whole text. Otherwise it just opens the draft: nothing
  leaves the PC until Alphin presses Send in WhatsApp.
- The message is URL-encoded, so the text cannot change the address (tested with `&phone=` and `#`).
- Marked `private`: the message and contact stay off the console, like mail.
- `contacts.json` changed shape, **backward compatible**: an entry is the old plain email string,
  or `{"email": "...", "phone": "+91..."}`. Phone numbers must be international format; others are
  ignored. Email and WhatsApp share one loader.

**Why there is no full WhatsApp automation (reading chats, sending by itself)**

- There is **no official API for personal accounts**. The WhatsApp Business / Cloud API is for
  registered businesses with their own number and approved message templates, not for someone's
  own chats.
- The ways to automate a personal account (reverse-engineered libraries, WhatsApp Web scraping,
  UI-clicking bots) **break WhatsApp's terms of service and risk a permanent ban** of the number
  Alphin uses every day. They also break whenever WhatsApp changes, and a bot that reads chats
  would be reading untrusted text with the power to send, which is the worst case for prompt
  injection.
- A draft opened by an official link keeps a human in the loop for every message, which also fits
  the rule that DAS asks before anything leaves the PC.

**Privacy note:** opening the link makes the browser request `web.whatsapp.com` with the message
in the address, so WhatsApp (Meta) sees the draft text and the number when the link opens, as it
would when anyone opens such a link.

**Not done:** reading WhatsApp messages (not possible officially), groups, sending to a number
that is not in `contacts.json`, attachments. Evals: 3 new commands (ids 35-37); not yet measured
(see the rate-limit note above).

**Change: WhatsApp Web only, no desktop app (2026-12-02).**

- *Why:* on Alphin's PC the desktop app's `whatsapp:` link does nothing, but Windows still reports
  the launch as accepted, so DAS said "opened WhatsApp" when nothing happened. A protocol launch
  has no way to tell us whether the app really started, so it cannot be made reliable.
- **WhatsApp is removed from the `open_app` allow-list** (back to six apps). "Open WhatsApp" now
  uses `open_site` with `https://web.whatsapp.com`.
- **`whatsapp_draft` uses `https://web.whatsapp.com/send?phone=<digits>&text=<url-encoded>`**
  instead of `wa.me`. `wa.me` first shows a page that pops up "open the desktop app?"; the Web
  link opens the chat directly in the browser. The rules are unchanged: the number comes only from
  `secrets/contacts.json`, the text is URL-encoded (it cannot add a parameter or change the address),
  nothing is ever sent, Alphin presses Send, and it asks first only if untrusted text was read.
  Alphin must be logged in to WhatsApp Web (QR code) once; if not, WhatsApp Web shows the login
  page and keeps the draft link, which is why the result says "opened WhatsApp Web", not "sent".
- **DAS never says something opened unless the launch call succeeded.** `launch_in_browser`
  (in `pc.py`, shared by `open_site` and `whatsapp_draft`) checks what `webbrowser.open` returns:
  `False` becomes a tool error, "Could not start the browser. Nothing was opened.". The system
  prompt also says: never say something was opened, sent or done unless the tool result says so,
  and tell the user when a result starts with "Error". Limit: when Windows accepts the request the
  call returns `True`; DAS cannot see whether the page then loaded. A browser launch is far more
  reliable than an app protocol, but this check is "the launch was accepted", not proof.
- Evals: #37 now expects `open_site` (was `open_app`), and #38 ("Open WhatsApp") was added.
- Alternative kept for later: the desktop app, once there is a launch that can be verified (for
  example starting the app's real `.exe` and checking the process exists).


## Start at login: hidden backend, tray, self-healing (2026-12-02)

**What:** DAS starts when Alphin logs in to Windows, with no terminal. The Electron app starts the
Python backend itself as a hidden child process, restarts it if it crashes, stops it on Quit,
shows the error orb when it is down, and sits in the tray (Sleeping) until the tray icon is
clicked. The microphone now recovers by itself after sleep and when the default mic changes.
Details: `docs/ARCHITECTURE.md` ("Running at login"). Files: `ui/src/main/backend.js`,
`ui/src/main/restart-policy.js`, `ui/src/main/index.js`, `backend/main.py`,
`backend/audio/record.py`, `backend/audio/devices.py`, `backend/observability/console_log.py`.

**Decisions**

- **Electron owns the backend** (it runs `D:\das\.venv\Scripts\python.exe -m backend.main` with no
  console window, `DAS_DEV=0`). Alternatives: Task Scheduler or a startup shortcut for Python
  (two things to start, nothing to show the error orb or a Quit item), a Windows service (cannot
  use the microphone in the user session). One app that starts at login keeps the tray, the status
  and Quit in one place. It only does this in a production run: not `npm run dev`, not `--demo`.
- **A life line instead of pid files.** Electron keeps the child's stdin open and never writes to it.
  When the pipe closes (Quit, or Electron crashed or was killed) the backend sees end-of-input and
  shuts down cleanly. So a DAS can never be left running unseen holding the microphone and the port.
  Quit closes the pipe first (the backend removes its token file), then force-kills with
  `taskkill /T /F` after 5 s.
- **Exit codes are a contract** (`backend/main.py`): `3` = the port is taken, another DAS is
  running: the UI simply uses that one and nothing is restarted; `4` = cannot start (`.env` or an
  API key missing): the tray shows the reason and nothing is restarted, because restarting cannot
  fix a missing file; anything else = crash.
- **Restart policy** (`restart-policy.js`): pauses of 2, 4, 8, 16, then 30 s, so about four tries in
  the first minute. After 8 quick crashes in a row it stops and waits for "Restart DAS" in the tray
  (and tries once more after the PC wakes up). A backend that ran for a minute counts as healthy and
  resets the count. Alternative: restart forever every 30 s (hides a broken install).
- **Start with Windows is not turned on silently.** It is the existing login item, now started with
  `--hidden` (tray only, no window). Alphin turns it on with `npm run autostart:on` (or the Settings /
  tray toggle) and off with `npm run autostart:off`. It runs `electron.exe` with the `ui` folder; there
  is **no installer yet** (electron-builder would add a large dependency and code signing questions),
  so the project must stay at `D:\das` with its `.venv`. Follow-up if wanted: package an installer.
- **The window opens from the tray icon.** "Pop up when DAS wakes" is a saved setting, **off by
  default**; it uses `showInactive` (no focus steal) and hides the window again when DAS sleeps,
  unless Alphin opened it himself.
- **Logs:** with `DAS_LOG_TO_FILE=1` (set by Electron) everything the backend prints goes to
  `logs/backend.log`, which rotates at 256 KB and keeps 2 older files (under 1 MB in total). It is
  exactly what would have gone to the console, so the same privacy rules hold (no mail, calendar or
  WhatsApp text; private turns print "(reply hidden)"). Electron keeps only the last 30 lines in
  memory to explain a crash, and writes start/exit lines (plus the last lines of a crash) to
  `logs/supervisor.log`.
- **Microphone recovery** (`Microphone` in `record.py`), only while DAS waits for the wake word, when
  no speaker is open: (1) a stream that delivers nothing is reopened once, quietly, before any error;
  (2) a gap of 10 s or more between reads means the laptop was asleep: reopen; (3) a check every 15 s
  asks a fresh helper process which microphone is the default now, and reopens the stream when that
  changed (headphones plugged in or out). A helper process is needed because PortAudio makes its
  device list once and never updates it; reopening also rebuilds that list. If the microphone is not
  ready right after login, the backend retries every 3 s instead of crashing. The UI reconnects at
  once when Windows resumes (`powerMonitor`); the tray has **Restart DAS** as the manual fallback.
- **Only one DAS:** the existing exclusive port bind (the backend) plus Electron's single-instance
  lock. A second launch just shows the first window, and Windows starting DAS at login does not pop
  up a window that is already running.

**Found by running the real thing:** the first version read the life line with
`sys.stdin.buffer.read()` in a thread. When the backend then exited with code 3 (port taken), Python
died with a fatal error at shutdown (the thread held the reader's lock), so Electron saw a crash and
would have restarted a backend that can never start. Fixed with a raw `os.read`, and a regression
test (`test_exiting_with_a_code_while_the_life_line_is_open_keeps_the_exit_code`).

**Not verified on the real PC (cannot be done here):** the tray menu and balloon, the real login at
Windows start, a real sleep/resume, plugging headphones in, and the pop-up on wake. Those are
covered by unit tests with fakes only (supervisor with a fake Python, microphone with a fake sound
card). A DAS was already running during development, so a full second backend was not started;
the supervisor was checked against the real `python.exe` on the "port taken" path (exit code 3).

### Fix: login entry quoted the app path twice (2026-12-02)

**Found by a real restart:** Windows showed "Unable to find Electron app at C:\WINDOWS\System32\"D:\das\ui"".
The Run value was `"...\electron.exe" "\"D:\das\ui\"" --hidden`. Our code wrapped the folder in quotes and
Electron's `setLoginItemSettings` quoted it again, so the path reached Electron with literal quote marks
and was resolved against System32 (the working directory at login).

**Fix:** `ui/src/main/login-item.js` builds the entry from plain, absolute values with no quote marks of
our own; Electron adds the quotes. The supervisor's `projectDir`, Python path and log path are made
absolute too (nothing depends on the working directory). Tests (`ui/tests/login-item.test.mjs`) check the
exact registered command line, including a path with a space, and that the double-quote form is caught.
`npm run autostart:status` now reads the real Run value from the registry, prints it, and reports
PROBLEM if it contains `\"`. Unit tests could not catch this before because they never looked at what
Electron writes; the registry check does.

// Demo mode: a fake backend that cycles through every orb state.
// It sends exactly the same messages the real backend will send, so the rest of
// the UI cannot tell the difference. Nothing here touches the network.
//
// All names, mails and numbers below are made up.

const LEVEL_INTERVAL_MS = 33 // about 30 times a second

const TURNS = [
  {
    lang: 'ml-IN',
    question: 'ഇന്ന് എനിക്ക് പുതിയ മെയിൽ എന്തെങ്കിലും വന്നിട്ടുണ്ടോ?',
    answer: 'ഉണ്ട്, ഇന്ന് മൂന്ന് പുതിയ മെയിലുകൾ വന്നിട്ടുണ്ട്. അതിൽ ഒന്ന് ഇന്റർവ്യൂവിനെക്കുറിച്ചാണ്.',
    approval: 'recruiter@example.com-ലേക്ക് ഈ മറുപടി അയക്കട്ടെ?'
  },
  {
    lang: 'en-IN',
    question: 'Do I have any new mail about the interview?',
    answer: 'Yes, one new mail. They want to meet on Thursday at eleven. Shall I draft a reply?',
    approval: 'Send this reply to recruiter@example.com?'
  }
]

// The order matches STATES in states.js, so keys 1-8 select these.
const STEPS = [
  { state: 'sleeping', ms: 6000 },
  { state: 'waking', ms: 2200 },
  { state: 'listening', ms: 5500 },
  { state: 'thinking', ms: 5500 },
  { state: 'tool', ms: 5500 },
  { state: 'speaking', ms: 6500 },
  { state: 'approval', ms: 7000 },
  { state: 'error', ms: 4500 },
  { state: 'alarm', ms: 5000 }
]

// A random-looking, speech-like volume between 0 and 1.
function fakeVoiceLevel(seconds) {
  const syllables = Math.abs(Math.sin(seconds * 7.3) * Math.sin(seconds * 3.1 + 1.0))
  const pause = Math.sin(seconds * 1.7) > -0.75 ? 1 : 0.1
  return Math.min(1, (syllables * 0.9 + Math.random() * 0.2) * pause)
}

export function createDemoSource({ onMessage, onPaused }) {
  let stepIndex = 0
  let turnIndex = 0
  let paused = false
  let timers = []
  let stepTimer = null
  let levelTimer = null
  let pendingApproval = null
  let approvalCount = 0

  function later(ms, action) {
    timers.push(setTimeout(action, ms))
  }

  function clearStep() {
    timers.forEach(clearTimeout)
    timers = []
    clearTimeout(stepTimer)
    clearInterval(levelTimer)
    onMessage({ type: 'levels', mic: 0, speech: 0 })
    onMessage({ type: 'tokens', rate: 0 })
    onMessage({ type: 'alert_end', id: 'demo-alarm' })
    // An approval nobody answered counts as "no".
    resolveApproval(false)
  }

  function resolveApproval(ok) {
    if (!pendingApproval) return
    onMessage({ type: 'approval_resolved', id: pendingApproval, ok })
    pendingApproval = null
  }

  // Send a caption growing word by word, the way live speech-to-text would.
  function streamCaption(who, text, lang, durationMs) {
    const words = text.split(' ')
    const gap = durationMs / words.length
    words.forEach((_, i) => {
      later(i * gap, () => {
        onMessage({
          type: 'caption',
          who,
          text: words.slice(0, i + 1).join(' '),
          lang,
          final: i === words.length - 1
        })
      })
    })
  }

  function sendLevels(kind) {
    const startedAt = performance.now()
    levelTimer = setInterval(() => {
      const level = fakeVoiceLevel((performance.now() - startedAt) / 1000)
      onMessage({
        type: 'levels',
        mic: kind === 'mic' ? level : 0,
        speech: kind === 'speech' ? level : 0
      })
    }, LEVEL_INTERVAL_MS)
  }

  function sendLatency(stage, ms) {
    onMessage({ type: 'latency', stage, ms })
  }

  function playScript(state) {
    const turn = TURNS[turnIndex % TURNS.length]

    if (state === 'waking') {
      sendLatency('wake', 180)
    } else if (state === 'listening') {
      sendLevels('mic')
      streamCaption('user', turn.question, turn.lang, 4000)
    } else if (state === 'thinking') {
      sendLatency('stt', 640)
      // Token rate speeds up, so you can see the rings spin faster.
      for (let i = 0; i <= 20; i++) {
        later(i * 250, () => onMessage({ type: 'tokens', rate: i * 25 }))
      }
      later(900, () => sendLatency('llm_first_token', 310))
    } else if (state === 'tool') {
      onMessage({ type: 'state', state: 'tool', tool: 'mail' })
      later(2400, () => onMessage({ type: 'tool_call', name: 'mail.search_inbox', ms: 842 }))
    } else if (state === 'speaking') {
      sendLatency('tts_first_audio', 470)
      sendLevels('speech')
      streamCaption('das', turn.answer, turn.lang, 5200)
    } else if (state === 'approval') {
      approvalCount += 1
      pendingApproval = `demo-${approvalCount}`
      onMessage({ type: 'approval', id: pendingApproval, text: turn.approval })
    } else if (state === 'error') {
      onMessage({ type: 'error', message: 'Demo error: could not reach the speech service.' })
    }
  }

  function playStep(index) {
    clearStep()
    stepIndex = index
    const step = STEPS[index]

    // The tool state is sent by playScript, together with the tool's name.
    // "alarm" is not a backend state: while something rings the backend says "speaking" and
    // sends an alert, and the screen shows the alarm look.
    if (step.state === 'alarm') {
      onMessage({ type: 'state', state: 'speaking' })
      onMessage({ type: 'alert', id: 'demo-alarm', kind: 'alarm', text: 'Demo alarm' })
    } else if (step.state !== 'tool') onMessage({ type: 'state', state: step.state })
    playScript(step.state)

    if (!paused) scheduleNext(step.ms)
  }

  function scheduleNext(ms) {
    clearTimeout(stepTimer)
    stepTimer = setTimeout(() => {
      const next = (stepIndex + 1) % STEPS.length
      if (next === 0) turnIndex += 1 // switch language each time round
      playStep(next)
    }, ms)
  }

  playStep(0)

  return {
    send(message) {
      if (message.type === 'approve' && message.id === pendingApproval) {
        resolveApproval(message.ok)
        onMessage({
          type: 'caption',
          who: 'das',
          text: message.ok ? 'Demo: approved. Nothing was sent.' : 'Demo: cancelled.',
          lang: 'en-IN',
          final: true
        })
      }
      return true
    },
    jumpTo(index) {
      if (index >= 0 && index < STEPS.length) playStep(index)
    },
    togglePause() {
      paused = !paused
      if (paused) clearTimeout(stepTimer)
      else scheduleNext(1500)
      onPaused(paused)
    },
    stop() {
      timers.forEach(clearTimeout)
      clearTimeout(stepTimer)
      clearInterval(levelTimer)
    }
  }
}

// Everything the UI shows, and how each backend message changes it.
//
// Mic/speech levels and token rate are NOT here: they arrive ~30 times a second
// and go straight to the orb (see App.jsx), without re-rendering React.
//
// Text from the backend may come from emails or web pages. It is only ever shown
// as plain text (React escapes it). It is never run or treated as HTML.

import { STATE_IDS } from './orb/states'

const MAX_HISTORY = 200
const MAX_TOOL_CALLS = 100
const MAX_APPROVALS = 50

export const initialUiState = {
  orbState: 'sleeping',
  tool: null,
  errorMessage: '',
  notice: '', // a banner from the backend (for example: your Google login ends soon)
  history: [], // { key, who, text, lang, final }
  toolCalls: [], // { key, name, ms }
  latency: {}, // stage name -> latest ms
  usage: null, // Sarvam estimate and Groq model status, for the side panel
  alert: null, // what is ringing: { id, kind, text }
  followUp: false, // conversation mode: waiting for your next request, no wake word needed
  memories: null, // how many things DAS remembers (null: not told yet)
  approvals: [], // { id, text, details (optional full text), status: pending | sending | approved | cancelled | expired }
  nextKey: 1
}

function keepLast(list, max) {
  return list.length > max ? list.slice(list.length - max) : list
}

function addCaption(ui, message) {
  if (typeof message.text !== 'string') return ui
  if (message.who !== 'user' && message.who !== 'das') return ui

  const entry = {
    who: message.who,
    text: message.text,
    lang: message.lang === 'ml-IN' ? 'ml-IN' : 'en-IN',
    final: message.final === true
  }

  // A caption that is not final yet is replaced by the next one from the same speaker.
  const last = ui.history[ui.history.length - 1]
  if (last && !last.final && last.who === entry.who) {
    const history = [...ui.history.slice(0, -1), { ...entry, key: last.key }]
    return { ...ui, history }
  }

  const history = keepLast([...ui.history, { ...entry, key: ui.nextKey }], MAX_HISTORY)
  return { ...ui, history, nextKey: ui.nextKey + 1 }
}

function setApprovalStatus(ui, id, status) {
  return {
    ...ui,
    approvals: ui.approvals.map((a) => (a.id === id ? { ...a, status } : a))
  }
}

function applyMessage(ui, message) {
  switch (message.type) {
    case 'state':
      if (!STATE_IDS.includes(message.state)) return ui
      return {
        ...ui,
        orbState: message.state,
        tool: message.state === 'tool' ? String(message.tool ?? '') : null,
        errorMessage: message.state === 'error' ? ui.errorMessage : ''
      }

    case 'caption':
      return addCaption(ui, message)

    case 'tool_call': {
      const call = { key: ui.nextKey, name: String(message.name), ms: Number(message.ms) || 0 }
      return {
        ...ui,
        toolCalls: keepLast([...ui.toolCalls, call], MAX_TOOL_CALLS),
        nextKey: ui.nextKey + 1
      }
    }

    case 'latency':
      return {
        ...ui,
        latency: { ...ui.latency, [String(message.stage)]: Number(message.ms) || 0 }
      }

    case 'approval': {
      if (typeof message.id !== 'string' || typeof message.text !== 'string') return ui
      // Ignore repeats. The exception: one that expired because the connection
      // dropped may be sent again by the backend, and is then open again.
      const known = ui.approvals.find((a) => a.id === message.id)
      if (known && known.status !== 'expired') return ui
      const details = typeof message.details === 'string' ? message.details.slice(0, 8000) : ''
      // Choice buttons ("Morning" / "Evening") instead of Approve / Cancel.
      const choices = (Array.isArray(message.choices) ? message.choices : [])
        .filter((c) => typeof c?.value === 'string' && typeof c?.label === 'string')
        .slice(0, 4)
      const approval = { id: message.id, text: message.text, details, choices, status: 'pending' }
      const others = ui.approvals.filter((a) => a.id !== message.id)
      return { ...ui, approvals: keepLast([...others, approval], MAX_APPROVALS) }
    }

    case 'approval_resolved': {
      const done = message.ok === true ? 'approved' : 'cancelled'
      return setApprovalStatus(ui, message.id, typeof message.choice === 'string' ? message.choice : done)
    }

    case 'alert': {
      if (typeof message.id !== 'string') return ui
      const alert = {
        id: message.id,
        kind: String(message.kind),
        text: String(message.text ?? '').slice(0, 500)
      }
      return { ...ui, alert }
    }

    case 'follow_up':
      return { ...ui, followUp: message.on === true }

    case 'memory':
      return { ...ui, memories: Number.isInteger(message.count) && message.count >= 0 ? message.count : null }

    case 'alert_end':
      return ui.alert?.id === message.id ? { ...ui, alert: null } : ui

    case 'notice':
      return { ...ui, notice: typeof message.text === 'string' ? message.text.slice(0, 500) : '' }

    case 'usage': {
      const sarvam = message.sarvam ?? {}
      return {
        ...ui,
        usage: {
          remaining: typeof sarvam.remaining === 'number' ? sarvam.remaining : null,
          sttSeconds: Number(sarvam.stt_seconds_today) || 0,
          ttsChars: Number(sarvam.tts_chars_today) || 0,
          groq: (Array.isArray(message.groq) ? message.groq : [])
            .slice(0, 5)
            .map((row) => ({ model: String(row?.model), status: String(row?.status) }))
        }
      }
    }

    case 'error':
      return { ...ui, errorMessage: String(message.message ?? 'Something went wrong.') }

    default:
      return ui
  }
}

export function uiReducer(ui, action) {
  switch (action.type) {
    case 'message':
      return applyMessage(ui, action.message)

    // The user clicked Approve, Cancel or a choice. The backend confirms with
    // approval_resolved; until then the buttons stay disabled.
    case 'approval_sending':
      return {
        ...ui,
        approvals: ui.approvals.map((a) =>
          a.id === action.id && a.status === 'pending' ? { ...a, status: 'sending' } : a
        )
      }

    // Connection lost: whatever was waiting for an answer can't be answered now.
    case 'disconnected':
      return {
        ...ui,
        orbState: 'sleeping',
        tool: null,
        errorMessage: '',
        notice: '', // asked again by the backend when we reconnect
        alert: null, // also sent again, if it is still ringing
        followUp: false,
        memories: null,
        approvals: ui.approvals.map((a) =>
          a.status === 'pending' || a.status === 'sending' ? { ...a, status: 'expired' } : a
        )
      }

    // Switching between demo and real: never mix fake data with real data.
    case 'reset':
      return initialUiState

    default:
      return ui
  }
}

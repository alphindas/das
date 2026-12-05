import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import Orb from './orb/Orb'
import ToolIcon from './orb/ToolIcon'
import { STATES, stateIndex } from './orb/states'
import { createSocketSource } from './connection/socket'
import { createDemoSource } from './connection/demo'
import { initialUiState, uiReducer } from './appState'
import TitleBar from './components/TitleBar'
import Captions from './components/Captions'
import ApprovalBar from './components/ApprovalBar'
import AlertBar from './components/AlertBar'
import SidePanel from './components/SidePanel'
import Settings from './components/Settings'
import TextInput from './components/TextInput'

const STATUS_NOTES = {
  offline: 'Backend offline, retrying…',
  no_token: 'No backend token yet. Is the backend running?',
  rejected: 'Backend refused the connection token, retrying…',
  online: ''
}

function clamp01(value) {
  const number = Number(value)
  return Number.isFinite(number) ? Math.min(1, Math.max(0, number)) : 0
}

export default function App() {
  const [ui, dispatch] = useReducer(uiReducer, initialUiState)
  const [settings, setSettings] = useState(null)
  const [status, setStatus] = useState('offline')
  const [demoPaused, setDemoPaused] = useState(false)
  const [openPanel, setOpenPanel] = useState(null) // null, 'activity' or 'settings'
  // The Python backend, started and watched by the Electron main process (production only).
  const [backend, setBackend] = useState({ state: 'stopped', message: '' })

  const sourceRef = useRef(null) // the demo or the real connection
  const answeredRef = useRef(new Set()) // approval ids already answered
  // Fast-changing values the orb reads every frame. Not React state on purpose.
  const liveRef = useRef({ mic: 0, speech: 0, tokenRate: 0, levelsAt: 0, fps: 0 })

  // Desktop settings are owned by the Electron main process.
  useEffect(() => {
    window.das.getSettings().then(setSettings)
    return window.das.onSettingsChanged(setSettings)
  }, [])

  const demo = settings?.demo

  useEffect(() => {
    window.das.getBackendStatus().then((status) => status && setBackend(status))
    return window.das.onBackendStatus(setBackend)
  }, [])

  // The PC woke up: reconnect now instead of waiting for the next retry.
  useEffect(() => window.das.onResume(() => sourceRef.current?.reconnect?.()), [])
  useEffect(() => window.das.onWifiOn(() => sourceRef.current?.send({ type: 'wifi_on' })), [])
  useEffect(
    () => window.das.onConversationEnd(() => sourceRef.current?.send({ type: 'conversation_end' })),
    []
  )

  // Start either the demo or the real connection, never both.
  useEffect(() => {
    if (demo === undefined) return undefined // settings not loaded yet

    const live = liveRef.current
    Object.assign(live, { mic: 0, speech: 0, tokenRate: 0, levelsAt: 0 })
    dispatch({ type: 'reset' })
    answeredRef.current.clear()

    function handleMessage(message) {
      if (message.type === 'levels') {
        live.mic = clamp01(message.mic)
        live.speech = clamp01(message.speech)
        live.levelsAt = performance.now()
        return
      }
      if (message.type === 'tokens') {
        live.tokenRate = Math.max(0, Number(message.rate) || 0)
        return
      }
      if (message.type === 'state' && message.state !== 'thinking') live.tokenRate = 0
      // The main process shows the Windows notifications.
      if (!demo && message.type === 'alert') window.das.reportAlert(message)
      if (!demo && message.type === 'missed') window.das.reportMissed(message.items)
      dispatch({ type: 'message', message })
    }

    function handleStatus(next) {
      setStatus(next)
      if (next !== 'online') {
        live.tokenRate = 0
        answeredRef.current.clear()
        dispatch({ type: 'disconnected' })
      }
    }

    let source
    if (demo) {
      setStatus('demo')
      setDemoPaused(false)
      source = createDemoSource({ onMessage: handleMessage, onPaused: setDemoPaused })
    } else {
      setStatus('offline')
      source = createSocketSource({
        getToken: () => window.das.getBackendToken(),
        onMessage: handleMessage,
        onStatus: handleStatus
      })
    }
    sourceRef.current = source

    return () => {
      source.stop()
      sourceRef.current = null
    }
  }, [demo])

  // Keys: Esc closes panels. In demo mode, 1-8 jump to a state and Space pauses.
  useEffect(() => {
    function onKeyDown(event) {
      if (event.key === 'Escape') {
        setOpenPanel(null)
        return
      }
      if (!demo || event.repeat || event.ctrlKey || event.altKey || event.metaKey) return
      if (event.target.closest('input[type="text"]')) return // typing, not demo keys

      if (event.key >= '1' && event.key <= '8') {
        sourceRef.current?.jumpTo(Number(event.key) - 1)
      } else if (event.key === ' ' && !event.target.closest('button, input, select')) {
        event.preventDefault()
        sourceRef.current?.togglePause()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [demo])

  const sendAnswer = useCallback((id, message) => {
    // One answer per approval. This is checked here, not only by disabling the
    // buttons, because two very fast clicks can arrive before React re-renders.
    if (answeredRef.current.has(id)) return
    answeredRef.current.add(id)

    // Mark it first: the demo answers immediately, and a second click must not
    // send a second answer.
    dispatch({ type: 'approval_sending', id })
    const sent = sourceRef.current?.send(message)
    if (!sent) dispatch({ type: 'disconnected' })
  }, [])

  const answerApproval = useCallback(
    (id, ok) => sendAnswer(id, { type: 'approve', id, ok }),
    [sendAnswer]
  )
  const chooseAnswer = useCallback(
    (id, value) => sendAnswer(id, { type: 'choose', id, value }),
    [sendAnswer]
  )

  const actOnAlert = useCallback((id, action) => {
    const sent = sourceRef.current?.send({ type: 'alert_action', id, action })
    if (!sent) dispatch({ type: 'disconnected' })
  }, [])

  // "Keep listening after a reply" lives here; the backend is told each time it connects.
  useEffect(() => {
    if (status === 'online' && settings) {
      sourceRef.current?.send({ type: 'conversation', on: settings.conversation })
    }
  }, [status, settings?.conversation])

  // Confirmed in Settings; the backend then sends the new count.
  const forgetEverything = useCallback(() => {
    const sent = sourceRef.current?.send({ type: 'memory_forget_all', confirmed: true })
    if (!sent) dispatch({ type: 'disconnected' })
  }, [])

  const sendText = useCallback(
    (text) => Boolean(sourceRef.current?.send({ type: 'text', text, speak: settings?.speakTyped === true })),
    [settings?.speakTyped]
  )

  // Backend crashed, cannot start, or keeps failing: show the error orb with the reason, even
  // though there is no connection to tell us. (When it is running again its own state takes over.)
  const backendDown =
    !demo && status !== 'online' && ['waiting', 'failed', 'config'].includes(backend.state)
  const orbState = backendDown ? 'error' : ui.orbState
  const errorMessage = backendDown ? backend.message : ui.errorMessage

  // Tell the main process the orb state, so "Pop up when DAS wakes" can show the window.
  useEffect(() => {
    if (!demo && status === 'online') window.das.reportOrbState(ui.orbState)
  }, [demo, status, ui.orbState])

  const stateInfo = STATES[stateIndex(orbState)]
  const waiting = ui.approvals.filter((a) => a.status === 'pending' || a.status === 'sending')

  let note = STATUS_NOTES[status] ?? ''
  if (status !== 'online' && status !== 'demo') {
    if (backend.state === 'starting') note = 'DAS is starting…'
    else if (backend.state === 'external') note = 'Using the DAS that is already running.'
  }
  if (status === 'demo') {
    note = demoPaused ? 'Demo paused · Space resumes · 1–8 jump' : 'Demo · 1–8 jump · Space pauses'
  }

  function togglePanel(name) {
    setOpenPanel((current) => (current === name ? null : name))
  }

  return (
    <div className="app" data-state={orbState} style={{ '--accent': stateInfo.color }}>
      <TitleBar
        demo={Boolean(demo)}
        openPanel={openPanel}
        waitingCount={waiting.length}
        onToggle={togglePanel}
      />

      {ui.notice && <p className="notice-bar">{ui.notice}</p>}
      {settings?.hotkeyOk === false && (
        <p className="notice-bar">
          The hotkey {settings.hotkey.replace('Control', 'Ctrl')} is used by another program. Pick
          another one in Settings.
        </p>
      )}
      <main className="stage">
        <div className="orb-area">
          <div className="halo" />
          <Orb state={orbState} liveRef={liveRef} />
          <ToolIcon tool={ui.tool} visible={orbState === 'tool'} />
        </div>

        <div className="status">
          <span className="status-label">{stateInfo.label}</span>
          <span className="status-note">{note}</span>
        </div>

        <AlertBar alert={ui.alert} onAction={actOnAlert} />
        <ApprovalBar waiting={waiting} onAnswer={answerApproval} onChoose={chooseAnswer} />
        <Captions history={ui.history} errorMessage={errorMessage} followUp={ui.followUp} />
        <TextInput connected={status === 'online' || status === 'demo'} onSend={sendText} />
      </main>

      {openPanel === 'activity' && (
        <SidePanel
          ui={ui}
          liveRef={liveRef}
          onAnswer={answerApproval}
          onChoose={chooseAnswer}
          onClose={() => setOpenPanel(null)}
        />
      )}
      {openPanel === 'settings' && settings && (
        <Settings
          settings={settings}
          memories={status === 'online' ? ui.memories : null}
          onForgetEverything={forgetEverything}
          onClose={() => setOpenPanel(null)}
        />
      )}
    </div>
  )
}

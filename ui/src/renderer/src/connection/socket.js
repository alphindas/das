// The real connection to the DAS backend, with automatic reconnect.
// The message format is described in docs/ARCHITECTURE.md.
//
// Statuses reported through onStatus:
//   'offline'  - backend not reachable, will retry
//   'no_token' - no token found yet (backend has never started), will retry
//   'rejected' - backend refused our token, will retry with a freshly read one
//   'online'   - connected and authenticated

export const BACKEND_URL = 'ws://127.0.0.1:8765/ws'

const AUTH_TIMEOUT_MS = 5000
const MAX_RETRY_MS = 5000
const BAD_TOKEN_CODE = 4401

export function createSocketSource({ getToken, onMessage, onStatus }) {
  let socket = null
  let authenticated = false
  let stopped = false
  let retryTimer = null
  let authTimer = null
  let retryDelay = 1000

  function scheduleRetry() {
    clearTimeout(retryTimer)
    retryTimer = setTimeout(connect, retryDelay)
    retryDelay = Math.min(MAX_RETRY_MS, retryDelay * 2)
  }

  async function connect() {
    if (stopped) return

    // Read the token each time: the backend makes a new one when it restarts.
    let token = null
    try {
      token = await getToken()
    } catch (error) {
      console.error('Could not read the backend token:', error)
    }
    if (stopped) return

    if (!token) {
      onStatus('no_token')
      scheduleRetry()
      return
    }

    const ws = new WebSocket(BACKEND_URL)
    socket = ws

    ws.onopen = () => {
      // The token must be the very first message. It is not put in the URL,
      // because URLs often end up in server logs.
      ws.send(JSON.stringify({ type: 'auth', token }))
      authTimer = setTimeout(() => ws.close(), AUTH_TIMEOUT_MS)
    }

    ws.onmessage = (event) => {
      if (stopped) return
      let message
      try {
        message = JSON.parse(event.data)
      } catch {
        return
      }
      if (!message || typeof message.type !== 'string') return

      // Ignore everything until the backend confirms the token.
      if (!authenticated) {
        if (message.type === 'auth_ok') {
          clearTimeout(authTimer)
          authenticated = true
          retryDelay = 1000
          onStatus('online')
        }
        return
      }
      onMessage(message)
    }

    ws.onclose = (event) => {
      clearTimeout(authTimer)
      authenticated = false
      if (stopped) return
      onStatus(event.code === BAD_TOKEN_CODE ? 'rejected' : 'offline')
      scheduleRetry()
    }
  }

  connect()

  return {
    // Returns false if the message could not be sent.
    send(message) {
      if (!authenticated || socket?.readyState !== WebSocket.OPEN) return false
      socket.send(JSON.stringify(message))
      return true
    },
    // The PC woke up: drop the old connection (it may be dead) and connect again now.
    reconnect() {
      if (stopped) return
      clearTimeout(retryTimer)
      clearTimeout(authTimer)
      retryDelay = 1000
      const old = socket
      socket = null
      authenticated = false
      if (old) {
        old.onclose = null // do not schedule a second retry for the one we are closing
        old.close()
      }
      connect()
    },
    stop() {
      stopped = true
      clearTimeout(retryTimer)
      clearTimeout(authTimer)
      socket?.close()
    }
  }
}

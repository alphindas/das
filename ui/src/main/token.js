// Reads the secret token that lets the UI connect to the backend.
// See "Security" in docs/ARCHITECTURE.md.

import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'

export function tokenFilePath() {
  const localAppData = process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local')
  return join(localAppData, 'DAS', 'ws_token')
}

// Called before every connection attempt, because the backend makes a new
// token each time it starts. Returns null if there is no token yet.
export function readBackendToken() {
  const fromEnv = process.env.DAS_WS_TOKEN?.trim()
  if (fromEnv) return fromEnv

  try {
    return readFileSync(tokenFilePath(), 'utf8').trim() || null
  } catch {
    return null
  }
}

// npm run autostart:on | autostart:off | autostart:status
// Asks the Electron app to change the Windows "start at login" entry (only Electron's own API
// writes it in the exact form Electron reads back), then prints what it did.

import { spawnSync } from 'node:child_process'
import { existsSync, readFileSync, rmSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import electronPath from 'electron'

const mode = process.argv[2]
if (!['on', 'off', 'status'].includes(mode)) {
  console.error('Usage: node scripts/autostart.mjs on|off|status')
  process.exit(2)
}

const uiDir = join(dirname(fileURLToPath(import.meta.url)), '..')
const localAppData = process.env.LOCALAPPDATA || join(homedir(), 'AppData', 'Local')
const resultFile = join(localAppData, 'DAS', 'autostart-result.txt')
rmSync(resultFile, { force: true })

const run = spawnSync(electronPath, [uiDir, `--autostart=${mode}`], { cwd: uiDir, windowsHide: true })
if (run.error) {
  console.error(`Could not run Electron: ${run.error.message}`)
  process.exit(1)
}
if (!existsSync(resultFile)) {
  console.error('Electron did not report a result. Try again, or use the tray menu "Start with Windows".')
  process.exit(1)
}
const text = readFileSync(resultFile, 'utf8')
console.log(text)

// The exact value Windows has in the Run key (read straight from the registry, not via Electron).
const RUN_KEY = 'HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run'
const reg = spawnSync('reg', ['query', RUN_KEY, '/v', 'com.das.assistant'], {
  encoding: 'utf8',
  windowsHide: true
})
let bad = false
if (reg.status === 0) {
  const line = reg.stdout.split(/\r?\n/).find((l) => l.includes('REG_SZ')) || ''
  const value = line.replace(/^\s*\S+\s+REG_SZ\s+/, '')
  console.log(`Run value (${RUN_KEY}\\com.das.assistant):`)
  console.log(value)
  if (value.includes('\\"')) {
    bad = true
    console.log('PROBLEM: the value has a quote inside a quote (\\"). Windows will not find the app.')
    console.log('Fix: npm run autostart:off, then npm run autostart:on')
  }
} else {
  console.log('Run value: (none, nothing is registered)')
}
process.exit(text.startsWith('NOT CHANGED') || bad ? 1 : 0)

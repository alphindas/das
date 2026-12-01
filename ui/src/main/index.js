// Electron main process: the window, the tray icon, desktop settings,
// and the few things the UI is not allowed to do by itself.

import { app, BrowserWindow, Menu, Tray, ipcMain, net, protocol, session } from 'electron'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { isAbsolute, join, relative } from 'node:path'
import { pathToFileURL } from 'node:url'
import { readBackendToken } from './token'
import { createDasIcon } from './icon'

// The built UI is served from app://das instead of file://.
// That gives it its own Origin, which the backend can check. A web page cannot
// use this Origin, while "file://" would be shared by any HTML file on the PC.
const APP_ORIGIN = 'app://das'
const RENDERER_DIR = join(__dirname, '../renderer')

// Set by `electron-vite dev`. When it is set, we load from the dev server.
const DEV_URL = app.isPackaged ? undefined : process.env.ELECTRON_RENDERER_URL

let mainWindow = null
let tray = null
let isQuitting = false

// demo is never saved: you must ask for it each time (--demo flag or a toggle).
let demoMode = process.argv.includes('--demo')
let alwaysOnTop = false

// Must run before the app is ready.
protocol.registerSchemesAsPrivileged([
  { scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true } }
])

// ---------- saved settings ----------

function settingsPath() {
  return join(app.getPath('userData'), 'settings.json')
}

function loadSavedSettings() {
  try {
    const saved = JSON.parse(readFileSync(settingsPath(), 'utf8'))
    alwaysOnTop = saved.alwaysOnTop === true
  } catch {
    // First run, or a damaged file: keep the defaults.
  }
}

function saveSettings() {
  try {
    mkdirSync(app.getPath('userData'), { recursive: true })
    writeFileSync(settingsPath(), JSON.stringify({ alwaysOnTop }, null, 2))
  } catch (error) {
    console.error('Could not save settings:', error.message)
  }
}

// ---------- start with Windows ----------

// What Windows should run at login. When the app is not packaged into an .exe,
// that is electron.exe plus the path to this ui folder (quoted, for spaces).
function loginItem() {
  return {
    path: process.execPath,
    args: app.isPackaged ? [] : [`"${app.getAppPath()}"`]
  }
}

// At login there is no dev server, so a built copy of the UI must exist.
function autoStartAvailable() {
  return app.isPackaged || existsSync(join(RENDERER_DIR, 'index.html'))
}

function getSettings() {
  return {
    demo: demoMode,
    alwaysOnTop,
    autoStart: app.getLoginItemSettings(loginItem()).openAtLogin,
    autoStartAvailable: autoStartAvailable()
  }
}

// One place that changes settings, used by both the tray menu and the UI.
function changeSetting(key, value) {
  const on = value === true

  if (key === 'demo') {
    demoMode = on
  } else if (key === 'alwaysOnTop') {
    alwaysOnTop = on
    mainWindow?.setAlwaysOnTop(on)
    saveSettings()
  } else if (key === 'autoStart') {
    if (on && !autoStartAvailable()) return
    app.setLoginItemSettings({ ...loginItem(), openAtLogin: on })
  } else {
    return
  }

  refreshTrayMenu()
  mainWindow?.webContents.send('settings:changed', getSettings())
}

// ---------- window ----------

function showWindow() {
  if (!mainWindow) return
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.show()
  mainWindow.focus()
}

function toggleWindow() {
  if (mainWindow?.isVisible() && !mainWindow.isMinimized()) {
    mainWindow.hide()
  } else {
    showWindow()
  }
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 480,
    height: 720,
    minWidth: 380,
    minHeight: 560,
    resizable: true,
    frame: false,
    show: false,
    backgroundColor: '#05070d',
    title: 'DAS',
    icon: createDasIcon(),
    alwaysOnTop,
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true
    }
  })

  mainWindow.once('ready-to-show', () => mainWindow.show())

  // The close button hides DAS to the tray. "Quit" in the tray really exits.
  mainWindow.on('close', (event) => {
    if (!isQuitting) {
      event.preventDefault()
      mainWindow.hide()
    }
  })

  mainWindow.on('show', refreshTrayMenu)
  mainWindow.on('hide', refreshTrayMenu)

  // The UI never needs to open new windows or navigate anywhere else.
  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  mainWindow.webContents.on('will-navigate', (event) => event.preventDefault())

  if (DEV_URL) {
    mainWindow.loadURL(DEV_URL)
  } else {
    mainWindow.loadURL(`${APP_ORIGIN}/index.html`)
  }
}

// ---------- tray ----------

function refreshTrayMenu() {
  if (!tray) return
  const menu = Menu.buildFromTemplate([
    { label: mainWindow?.isVisible() ? 'Hide DAS' : 'Show DAS', click: toggleWindow },
    {
      label: 'Demo mode',
      type: 'checkbox',
      checked: demoMode,
      click: (item) => changeSetting('demo', item.checked)
    },
    {
      label: 'Always on top',
      type: 'checkbox',
      checked: alwaysOnTop,
      click: (item) => changeSetting('alwaysOnTop', item.checked)
    },
    { type: 'separator' },
    { label: 'Quit', click: () => app.quit() }
  ])
  tray.setContextMenu(menu)
}

function createTray() {
  tray = new Tray(createDasIcon())
  tray.setToolTip('DAS')
  tray.on('click', toggleWindow)
  refreshTrayMenu()
}

// ---------- serving the built UI ----------

function serveAppFiles() {
  protocol.handle('app', (request) => {
    const url = new URL(request.url)
    if (url.host !== 'das') return new Response('Not found', { status: 404 })

    // Refuse any path that would escape the renderer folder.
    const filePath = join(RENDERER_DIR, decodeURIComponent(url.pathname))
    const inside = relative(RENDERER_DIR, filePath)
    if (!inside || inside.startsWith('..') || isAbsolute(inside)) {
      return new Response('Not found', { status: 404 })
    }
    return net.fetch(pathToFileURL(filePath).toString())
  })
}

// ---------- messages from the UI ----------

// Only answer our own page.
function isFromOurUi(event) {
  const frameUrl = event.senderFrame?.url ?? ''
  const allowed = DEV_URL ? new URL(DEV_URL).origin : APP_ORIGIN
  return frameUrl === allowed || frameUrl.startsWith(`${allowed}/`)
}

function registerIpc() {
  ipcMain.on('window:minimize', (event) => {
    if (isFromOurUi(event)) mainWindow?.minimize()
  })
  ipcMain.on('window:close', (event) => {
    if (isFromOurUi(event)) mainWindow?.close()
  })
  ipcMain.handle('settings:get', (event) => (isFromOurUi(event) ? getSettings() : null))
  ipcMain.on('settings:set', (event, key, value) => {
    if (isFromOurUi(event)) changeSetting(key, value)
  })
  ipcMain.handle('backend:token', (event) => (isFromOurUi(event) ? readBackendToken() : null))
}

// ---------- startup ----------

// Only one DAS at a time. A second launch just shows the first window.
if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', showWindow)

  app.whenReady().then(() => {
    app.setAppUserModelId('com.das.assistant')

    // The UI needs no camera, mic, location or other permissions.
    // (The Python backend records the mic, not this window.)
    session.defaultSession.setPermissionRequestHandler((_contents, _permission, done) => done(false))
    session.defaultSession.setPermissionCheckHandler(() => false)

    loadSavedSettings()
    serveAppFiles()
    registerIpc()
    createWindow()
    createTray()
  })

  app.on('before-quit', () => {
    isQuitting = true
  })
}

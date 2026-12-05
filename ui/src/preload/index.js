// The only bridge between the web page and Electron. The page runs sandboxed
// with no Node.js access, so it can only do what is listed here.

import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('das', {
  minimize: () => ipcRenderer.send('window:minimize'),
  close: () => ipcRenderer.send('window:close'),

  openLogs: () => ipcRenderer.send('app:open-logs'),

  // Shown or hidden (minimized counts as hidden): drawing stops while hidden.
  isWindowVisible: () => ipcRenderer.invoke('window:is-visible'),
  onWindowVisible: (callback) => {
    const listener = (_event, visible) => callback(visible === true)
    ipcRenderer.on('window:visible', listener)
    return () => ipcRenderer.removeListener('window:visible', listener)
  },

  getSettings: () => ipcRenderer.invoke('settings:get'),
  setSetting: (key, value) => ipcRenderer.send('settings:set', key, value),
  onSettingsChanged: (callback) => {
    const listener = (_event, settings) => callback(settings)
    ipcRenderer.on('settings:changed', listener)
    return () => ipcRenderer.removeListener('settings:changed', listener)
  },

  getBackendToken: () => ipcRenderer.invoke('backend:token'),

  // The Python backend, started and watched by the main process.
  getBackendStatus: () => ipcRenderer.invoke('backend:status'),
  onBackendStatus: (callback) => {
    const listener = (_event, status) => callback(status)
    ipcRenderer.on('backend:status', listener)
    return () => ipcRenderer.removeListener('backend:status', listener)
  },

  // The global hotkey was pressed: put the cursor in the text box.
  onFocusInput: (callback) => {
    const listener = () => callback()
    ipcRenderer.on('input:focus', listener)
    return () => ipcRenderer.removeListener('input:focus', listener)
  },

  // Tray: "Turn Wi-Fi on". The page passes it to the backend.
  onWifiOn: (callback) => {
    const listener = () => callback()
    ipcRenderer.on('wifi:on', listener)
    return () => ipcRenderer.removeListener('wifi:on', listener)
  },

  // The window was closed or hidden by you. The page passes it to the backend.
  onConversationEnd: (callback) => {
    const listener = () => callback()
    ipcRenderer.on('conversation:end', listener)
    return () => ipcRenderer.removeListener('conversation:end', listener)
  },

  // The PC woke up from sleep.
  onResume: (callback) => {
    const listener = () => callback()
    ipcRenderer.on('power:resume', listener)
    return () => ipcRenderer.removeListener('power:resume', listener)
  },

  // Tell the main process the orb state, so it can pop the window up when DAS wakes.
  reportOrbState: (state) => ipcRenderer.send('app:orb-state', state),

  // Reminders and alarms: the main process shows the Windows notification.
  reportAlert: (alert) => ipcRenderer.send('app:alert', alert),
  reportMissed: (items) => ipcRenderer.send('app:missed', items)
})

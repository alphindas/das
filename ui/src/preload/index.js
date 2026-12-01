// The only bridge between the web page and Electron. The page runs sandboxed
// with no Node.js access, so it can only do what is listed here.

import { contextBridge, ipcRenderer } from 'electron'

contextBridge.exposeInMainWorld('das', {
  minimize: () => ipcRenderer.send('window:minimize'),
  close: () => ipcRenderer.send('window:close'),

  getSettings: () => ipcRenderer.invoke('settings:get'),
  setSetting: (key, value) => ipcRenderer.send('settings:set', key, value),
  onSettingsChanged: (callback) => {
    const listener = (_event, settings) => callback(settings)
    ipcRenderer.on('settings:changed', listener)
    return () => ipcRenderer.removeListener('settings:changed', listener)
  },

  getBackendToken: () => ipcRenderer.invoke('backend:token')
})

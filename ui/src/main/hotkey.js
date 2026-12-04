// The global hotkey that opens DAS with the cursor in the text box.
//
// Not Ctrl+Space: Windows uses it to switch an input method on and off, and VS Code for
// suggestions. Not Ctrl+Alt+<letter>: Ctrl+Alt is the same as AltGr, which keyboard layouts
// such as Malayalam InScript use to type letters.

export const HOTKEY_OFF = 'off'
export const HOTKEYS = ['Control+Alt+Space', 'Control+Alt+Shift+Space', 'Control+Alt+Enter', HOTKEY_OFF]
export const DEFAULT_HOTKEY = HOTKEYS[0]

// Only a hotkey from the list is ever used, whatever the settings file or the page says.
export function cleanHotkey(value) {
  return HOTKEYS.includes(value) ? value : DEFAULT_HOTKEY
}

// Returns false if Windows would not give us the key (another program has it).
export function registerHotkey(globalShortcut, accelerator, onPress) {
  globalShortcut.unregisterAll()
  if (accelerator === HOTKEY_OFF) return true
  try {
    return globalShortcut.register(accelerator, onPress) === true
  } catch {
    return false
  }
}

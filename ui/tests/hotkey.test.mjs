// The global hotkey, with a fake Electron globalShortcut.
import test from 'node:test'
import assert from 'node:assert/strict'
import { cleanHotkey, registerHotkey, DEFAULT_HOTKEY, HOTKEYS } from '../src/main/hotkey.js'

function fakeShortcut(result) {
  const calls = []
  return {
    calls,
    unregisterAll: () => calls.push('unregisterAll'),
    register: (key, callback) => {
      calls.push(key)
      if (result instanceof Error) throw result
      return result
    }
  }
}

test('the default is Ctrl+Alt+Space, and Ctrl+Space is never offered', () => {
  assert.equal(DEFAULT_HOTKEY, 'Control+Alt+Space')
  assert.ok(!HOTKEYS.includes('Control+Space'))
})

test('only a listed hotkey is accepted', () => {
  assert.equal(cleanHotkey('off'), 'off')
  assert.equal(cleanHotkey('Control+Alt+Enter'), 'Control+Alt+Enter')
  assert.equal(cleanHotkey('Control+Space'), DEFAULT_HOTKEY)
  assert.equal(cleanHotkey(undefined), DEFAULT_HOTKEY)
})

test('a taken key is reported, and the old one is always released', () => {
  for (const [result, expected] of [[true, true], [false, false], [new Error('bad'), false]]) {
    const shortcut = fakeShortcut(result)
    assert.equal(registerHotkey(shortcut, DEFAULT_HOTKEY, () => {}), expected)
    assert.deepEqual(shortcut.calls, ['unregisterAll', DEFAULT_HOTKEY])
  }
})

test('off registers nothing', () => {
  const shortcut = fakeShortcut(true)
  assert.equal(registerHotkey(shortcut, 'off', () => {}), true)
  assert.deepEqual(shortcut.calls, ['unregisterAll'])
})

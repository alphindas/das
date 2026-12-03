// The Windows login entry. A real bug: our own quotes + Electron's quotes = "\"D:\das\ui\"".
import test from 'node:test'
import assert from 'node:assert/strict'
import { isAbsolute } from 'node:path'
import { loginItemFor, checkLoginItem, runValueFor } from '../src/main/login-item.js'

const EXE = 'D:\\das\\ui\\node_modules\\electron\\dist\\electron.exe'

test('unpackaged: the registered command line is exactly electron.exe, the plain ui path, --hidden', () => {
  const item = loginItemFor({ execPath: EXE, appPath: 'D:\\das\\ui', isPackaged: false })
  assert.equal(runValueFor(item), `"${EXE}" D:\\das\\ui --hidden`)
  assert.deepEqual(item.args, ['D:\\das\\ui', '--hidden'])
  assert.deepEqual(checkLoginItem(item), [])
})

test('a path with a space is quoted exactly once (by Electron), never by us', () => {
  const item = loginItemFor({ execPath: EXE, appPath: 'D:\\my apps\\das\\ui', isPackaged: false })
  assert.equal(item.args[0], 'D:\\my apps\\das\\ui') // plain: no quote marks in the value we pass
  assert.equal(runValueFor(item), `"${EXE}" "D:\\my apps\\das\\ui" --hidden`)
  assert.ok(!runValueFor(item).includes('\\"'))
})

test('packaged: only --hidden', () => {
  const item = loginItemFor({ execPath: 'D:\\DAS\\DAS.exe', appPath: 'D:\\DAS\\resources\\app.asar', isPackaged: true })
  assert.equal(runValueFor(item), '"D:\\DAS\\DAS.exe" --hidden')
})

test('a relative app path is made absolute (the working directory at login is System32)', () => {
  const item = loginItemFor({ execPath: EXE, appPath: '.', isPackaged: false })
  assert.ok(isAbsolute(item.args[0]))
})

test('checkLoginItem catches the double-quote bug and relative paths', () => {
  assert.match(checkLoginItem({ path: EXE, args: ['"D:\\das\\ui"', '--hidden'] }).join(), /quote/)
  assert.match(checkLoginItem({ path: EXE, args: ['ui', '--hidden'] }).join(), /not absolute/)
})

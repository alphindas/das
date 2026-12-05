import { test } from 'node:test'
import assert from 'node:assert/strict'
import { boundsFor, cleanBounds, cleanMode, minimumFor } from '../src/main/window-state.js'

const SCREEN = { x: 0, y: 0, width: 1920, height: 1040 }
const SECOND = { x: 1920, y: 0, width: 1280, height: 984 }

test('the first start is a centred dashboard', () => {
  assert.equal(cleanMode(undefined), 'dashboard')
  assert.equal(cleanMode('huge'), 'dashboard')
  assert.deepEqual(boundsFor('dashboard', undefined, [SCREEN]), { x: 320, y: 160, width: 1280, height: 720 })
  assert.deepEqual(boundsFor('compact', undefined, [SCREEN]), { x: 720, y: 160, width: 480, height: 720 })
})

test('a remembered position comes back, also on the second screen', () => {
  const saved = { x: 2000, y: 40, width: 500, height: 700 }
  assert.deepEqual(boundsFor('compact', saved, [SCREEN, SECOND]), saved)
})

test('a position on a screen that is gone is dropped', () => {
  const saved = { x: 2000, y: 40, width: 500, height: 700 }
  assert.deepEqual(boundsFor('compact', saved, [SCREEN]), { x: 710, y: 170, width: 500, height: 700 })
})

test('the window is never bigger than the screen', () => {
  const small = { x: 0, y: 0, width: 1280, height: 672 } // 1920x1080 at 150%
  assert.deepEqual(boundsFor('dashboard', undefined, [small]), { x: 0, y: 0, width: 1280, height: 672 })
  assert.deepEqual(minimumFor('dashboard', small), [960, 600])
  assert.deepEqual(minimumFor('compact', { width: 300, height: 500 }), [300, 500])
})

test('broken saved values are ignored', () => {
  assert.deepEqual(cleanBounds({ compact: { x: 1 }, dashboard: 'no', other: {} }), {})
  assert.deepEqual(cleanBounds(null), {})
})

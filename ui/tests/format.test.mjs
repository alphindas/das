import { test } from 'node:test'
import assert from 'node:assert/strict'
import * as format from '../src/renderer/src/panels/format.js'

test('a value that is not there is a dash, never a number', () => {
  for (const write of [format.percent, format.share, format.rate, format.tokens, format.duration, format.milliseconds]) {
    assert.equal(write(null), '—')
    assert.equal(write(undefined), '—')
    assert.equal(write(NaN), '—')
  }
  assert.equal(format.modelName(undefined), '—')
  assert.equal(format.alertTime(null), null)
})

test('numbers are written short', () => {
  assert.equal(format.percent(23.4), '23%')
  assert.equal(format.share(0.914), '91%')
  assert.equal(format.rate(1229), '1.2 KB/s')
  assert.equal(format.rate(3 * 1024 * 1024), '3.0 MB/s')
  assert.equal(format.tokens(88123), '88K')
  assert.equal(format.duration(130), '2m 10s')
  assert.equal(format.milliseconds(1800), '1.8 s')
  assert.equal(format.modelName('openai/gpt-oss-20b'), 'gpt-oss-20b')
})

test('used up says when it is back', () => {
  assert.equal(format.backIn(1000 + 3 * 3600, 1000), 'back in ~3 h')
  assert.equal(format.backIn(1000 + 600, 1000), 'back in ~10 min')
  assert.equal(format.backIn(null, 1000), '')
  assert.equal(format.backIn(900, 1000), '')
})

test('an alert says today, tomorrow or the day', () => {
  const now = new Date(2026, 11, 5, 9, 15)
  assert.equal(format.alertTime(new Date(2026, 11, 5, 18, 0).toISOString(), now).when, 'today')
  assert.equal(format.alertTime(new Date(2026, 11, 6, 6, 0).toISOString(), now).when, 'tomorrow')
  assert.match(format.alertTime(new Date(2026, 11, 9, 6, 0).toISOString(), now).when, /9 Dec/)
})

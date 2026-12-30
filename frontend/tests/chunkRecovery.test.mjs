import assert from 'node:assert/strict'
import test from 'node:test'
import {
  getPendingRoutePath,
  isChunkLoadError,
  recoverFromChunkError,
  setPendingRoutePath,
} from '../src/utils/chunkRecovery.ts'

function createStorage() {
  const map = new Map()
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
    clear: () => map.clear(),
  }
}

test('isChunkLoadError recognizes dynamic import and Vite preload failures without matching normal errors', () => {
  assert.equal(
    isChunkLoadError(new TypeError('Failed to fetch dynamically imported module: https://x/assets/VideoWatch-abc.js')),
    true,
  )
  assert.equal(isChunkLoadError(new Error('Importing a module script failed.')), true)
  assert.equal(isChunkLoadError(new Error('Unable to preload CSS for /assets/VideoWatch-abc.css')), true)
  assert.equal(isChunkLoadError(new Error('Loading chunk VideoWatch failed')), true)
  assert.equal(isChunkLoadError(new Error('Network timeout')), false)
  assert.equal(isChunkLoadError(null), false)
})

test('recoverFromChunkError navigates to the pending target once and prevents rapid reload loops', () => {
  globalThis.sessionStorage = createStorage()
  globalThis.window = { location: { href: 'http://localhost:8088/' } }

  setPendingRoutePath('/video/0359802dae494a77ad9e4fa7acb7eb89')
  assert.equal(getPendingRoutePath(), '/video/0359802dae494a77ad9e4fa7acb7eb89')

  const navigated = []
  assert.equal(
    recoverFromChunkError(undefined, (url) => navigated.push(url), 1000),
    true,
  )
  assert.deepEqual(navigated, ['/video/0359802dae494a77ad9e4fa7acb7eb89'])

  // Same target within 15s cooldown must NOT trigger an infinite reload loop
  assert.equal(
    recoverFromChunkError('/video/0359802dae494a77ad9e4fa7acb7eb89', (url) => navigated.push(url), 5000),
    false,
  )
  assert.equal(navigated.length, 1)

  // Different target or after cooldown recovers again
  assert.equal(
    recoverFromChunkError('/video/0359802dae494a77ad9e4fa7acb7eb89', (url) => navigated.push(url), 20000),
    true,
  )
  assert.equal(navigated.length, 2)
  setPendingRoutePath(null)
})

import assert from 'node:assert/strict'
import test from 'node:test'
import { createBrowserPresence } from '../src/utils/browserPresence.ts'

test('only a live port in the current account supplies a chat proof', async t => {
  let user = '7'
  const ports = []
  const states = []
  const challenge = { extensionId: 'a'.repeat(32), presenceTicket: 't'.repeat(43) }
  const presence = createBrowserPresence(async () => challenge, value => states.push(value))
  t.after(() => { presence.stop(); delete globalThis.window; delete globalThis.localStorage })
  globalThis.localStorage = { getItem: () => user }
  globalThis.window = {}
  presence.start()
  assert.equal(await presence.current(), undefined)
  window.chrome = { runtime: { connect(id, options) {
    assert.equal(id, challenge.extensionId)
    assert.equal(options.name, 'easyjob-browser-presence-v1')
    const port = {
      onMessage: { addListener(fn) { port.message = fn } },
      onDisconnect: { addListener(fn) { port.lost = fn } },
      disconnect() { port.closed = true },
      postMessage(data) { port.sent = data },
    }
    ports.push(port)
    return port
  } } }
  presence.start()
  const first = presence.current()
  await Promise.resolve()
  assert.deepEqual(ports[0].sent, { ticket: challenge.presenceTicket })
  ports[0].message({ presenceId: 'x'.repeat(43) })
  assert.equal(await first, 'x'.repeat(43))
  user = '8'
  assert.equal(await presence.current(), undefined)
  presence.start()
  await Promise.resolve()
  assert.ok(ports[0].closed)
  ports[0].message({ presenceId: 'x'.repeat(43) })
  assert.equal(states.at(-1), false)
  ports[1].message({ presenceId: 'y'.repeat(43) })
  assert.equal(await presence.current(), 'y'.repeat(43))
  ports[1].lost()
  assert.equal(await presence.current(), undefined)
  assert.equal(states.at(-1), false)
  presence.start()
  await Promise.resolve()
  assert.equal(ports.length, 3)
  presence.stop()
  assert.ok(ports[2].closed)
})

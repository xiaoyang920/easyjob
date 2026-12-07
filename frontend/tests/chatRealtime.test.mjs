import assert from 'node:assert/strict'
import { test } from 'node:test'
import { build } from 'esbuild'

const source = (await build({
  stdin: {
    contents: "export * from './src/utils/chatRealtime.ts'; export * from './src/utils/eventBus.ts'; export { signOutSession } from './src/utils/authSession.ts'",
    resolveDir: process.cwd(),
  },
  bundle: true, write: false, format: 'esm',
})).outputFiles[0].text
let fixtureId = 0

const settle = () => new Promise(resolve => setImmediate(resolve))
const token = id => 'header.' + btoa(JSON.stringify({ exp: Date.now() / 1000 + 1800, jti: id })) + '.signature'
const renewed = value => Response.json({ code: 200, data: { token: value, userId: '7' } })

async function fixture(t, refresh) {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  t.mock.method(Math, 'random', () => 0)
  const initialToken = token('initial')
  const storage = new Map([['token', initialToken], ['userId', '7']])
  const window = new EventTarget()
  window.location = { href: 'https://easyjob.test/chat' }
  globalThis.window = window
  globalThis.localStorage = {
    getItem: key => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key),
  }
  const requests = []
  globalThis.fetch = async (url, init) => {
    if (url === '/api/auth/logout') return Response.json({ code: 200 })
    assert.equal(url, '/api/auth/refresh')
    requests.push(init.headers.Authorization)
    return refresh(requests.length)
  }
  const sockets = []
  globalThis.WebSocket = class {
    static OPEN = 1

    constructor(_url, protocols) {
      this.token = atob(protocols[1].split('.')[1].replace(/-/g, '+').replace(/_/g, '/'))
      sockets.push(this)
    }
    close() { this.onclose?.({ code: 1000 }) }
  }
  const transport = await import('data:text/javascript;base64,' + Buffer.from(source + '\n// fixture ' + (++fixtureId)).toString('base64'))
  const events = []
  t.after(transport.subscribeChatEvents(event => events.push(event)))
  await settle()
  assert.equal(sockets[0].token, initialToken)
  const tick = async ms => { t.mock.timers.tick(ms); await settle() }
  return { events, initialToken, requests, sockets, storage, tick, transport, window }
}

test('chat backs off after network drops and repeated policy closes', async t => {
  const firstRenewal = token('first-renewal')
  const secondRenewal = token('second-renewal')
  const { sockets, requests, tick } = await fixture(t, attempt => renewed(attempt === 1 ? firstRenewal : secondRenewal))
  sockets[0].onclose({ code: 1006 })
  await tick(799)
  assert.equal(sockets.length, 1)
  await tick(1)
  sockets[1].onclose({ code: 1006 })
  await tick(1599)
  assert.equal(sockets.length, 2)
  await tick(1)
  assert.equal(requests.length, 0)

  sockets[2].onclose({ code: 1008 })
  await settle()
  assert.equal(sockets[3].token, firstRenewal)
  sockets[3].onclose({ code: 1008 })
  await tick(3199)
  assert.equal(requests.length, 1)
  await tick(1)
  assert.equal(sockets[4].token, secondRenewal)
})

test('chat retries forced refresh after 503 and a timeout, then receives messages again', async t => {
  const newToken = token('recovered')
  const { events, initialToken, requests, sockets, storage, tick } = await fixture(t, attempt => {
    if (attempt === 1) return new Response('<html>Unavailable</html>', { status: 503 })
    if (attempt === 2) throw new DOMException('Request timed out', 'TimeoutError')
    return renewed(newToken)
  })
  sockets[0].onclose({ code: 1008 })
  await settle()
  assert.equal(storage.get('token'), initialToken)
  await tick(799)
  assert.equal(requests.length, 1)
  await tick(1)
  assert.equal(requests.length, 2)
  assert.equal(sockets.length, 1)
  await tick(1599)
  assert.equal(requests.length, 2)
  await tick(1)
  assert.deepEqual(requests, Array(3).fill('Bearer ' + initialToken))
  assert.equal(sockets[1].token, newToken)
  sockets[1].onopen()
  sockets[1].onmessage({ data: '{"type":"message"}' })
  assert.deepEqual(events.map(event => event.type), ['disconnected', 'connected', 'message'])
})

test('chat resumes forced refresh on coming online and stops after HTTP 401', async t => {
  const { requests, sockets, storage, tick, window } = await fixture(t, attempt =>
    new Response(null, { status: attempt === 1 ? 503 : 401 }))
  sockets[0].onclose({ code: 1008 })
  await settle()
  window.dispatchEvent(new Event('offline'))
  await tick(120_000)
  assert.equal(requests.length, 1)

  window.dispatchEvent(new Event('online'))
  await settle()
  assert.equal(requests.length, 2)
  assert.equal(storage.has('token'), false)
  window.dispatchEvent(new Event('online'))
  await tick(120_000)
  assert.equal(requests.length, 2)
  assert.equal(sockets.length, 1)
})

test('chat logout cancels a pending reconnect', async t => {
  const { requests, sockets, storage, tick, transport } = await fixture(t, () => new Response(null, { status: 503 }))
  sockets[0].onclose({ code: 1008 })
  await settle()
  await transport.signOutSession()
  await tick(120_000)
  assert.equal(storage.has('token'), false)
  assert.equal(requests.length, 1)
  assert.equal(sockets.length, 1)
})

test('a late chat page receives the current presence snapshot from the shared socket', async t => {
  const { sockets, transport, tick } = await fixture(t, () => { throw new Error('Unexpected refresh') })
  const first = sockets[0]
  first.readyState = WebSocket.OPEN
  first.onopen()
  first.onmessage({ data: JSON.stringify({ type: 'online_users', userIds: ['8'] }) })
  first.onmessage({ data: JSON.stringify({ type: 'online', userId: '9' }) })
  first.onmessage({ data: JSON.stringify({ type: 'offline', userId: '8' }) })
  const late = []
  t.after(transport.subscribeChatEvents(event => late.push(event)))
  await settle()
  assert.deepEqual(late, [{ type: 'connected' }, { type: 'online_users', userIds: ['9'] }])
  assert.equal(sockets.length, 1)
  first.onclose({ code: 1006 })
  await tick(800)
  const second = sockets[1]
  second.readyState = WebSocket.OPEN
  second.onopen()
  const reconnected = []
  t.after(transport.subscribeChatEvents(event => reconnected.push(event)))
  await settle()
  assert.deepEqual(reconnected, [{ type: 'connected' }])
  second.onmessage({ data: JSON.stringify({ type: 'online_users', userIds: [] }) })
  assert.deepEqual(reconnected.at(-1), { type: 'online_users', userIds: [] })
})

import assert from 'node:assert/strict'
import { test } from 'node:test'
import { build } from 'esbuild'

const authStub = {
  name: 'chat-auth',
  setup(builder) {
    builder.onResolve({ filter: /^\.\/authSession$/ }, () => ({ namespace: 'chat-auth', path: 'authSession' }))
    builder.onLoad({ filter: /.*/, namespace: 'chat-auth' }, () => ({
      contents: 'export const { ensureAccessToken, recoverAccessToken, openAuthenticatedSocket } = globalThis.chatAuth',
    }))
  },
}

test('chat retries with backoff, rechecks a rejected credential once, and stops on expiry', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  t.mock.method(Math, 'random', () => 0)
  globalThis.window = new EventTarget()
  globalThis.localStorage = { getItem: key => key === 'token' ? 'chat-token' : '7' }
  const sockets = []
  let recoveries = 0
  globalThis.chatAuth = {
    ensureAccessToken: async () => 'chat-token',
    recoverAccessToken: async () => { recoveries++; return 'renewed-token' },
    openAuthenticatedSocket: (_path, token) => {
      const socket = { token, close() { this.onclose?.({ code: 1000 }) } }
      sockets.push(socket)
      return socket
    },
  }
  const { outputFiles } = await build({
    stdin: {
      contents: "export * from './src/utils/chatRealtime.ts'; export * from './src/utils/eventBus.ts'",
      resolveDir: process.cwd(),
    },
    plugins: [authStub], bundle: true, write: false, format: 'esm',
  })
  const transport = await import('data:text/javascript;base64,' + Buffer.from(outputFiles[0].text).toString('base64'))
  const stop = transport.subscribeChatEvents(() => {})
  await Promise.resolve()
  assert.equal(sockets.length, 1)
  sockets[0].onclose({ code: 1006 })
  t.mock.timers.tick(799)
  await Promise.resolve()
  assert.equal(sockets.length, 1)
  t.mock.timers.tick(1)
  await Promise.resolve()
  assert.equal(sockets.length, 2)
  sockets[1].onclose({ code: 1006 })
  t.mock.timers.tick(800)
  await Promise.resolve()
  assert.equal(sockets.length, 2)
  t.mock.timers.tick(800)
  await Promise.resolve()
  assert.equal(sockets.length, 3)
  sockets[2].onclose({ code: 1008 })
  await Promise.resolve()
  assert.equal(recoveries, 1)
  assert.equal(sockets[3].token, 'renewed-token')
  sockets[3].onclose({ code: 1008 })
  t.mock.timers.tick(120_000)
  await Promise.resolve()
  assert.equal(sockets.length, 4)
  transport.eventBus.emit(transport.EVENT_AUTH_CHANGED)
  await Promise.resolve()
  assert.equal(sockets.length, 5)
  sockets[4].onclose({ code: 1006 })
  transport.eventBus.emit(transport.EVENT_AUTH_EXPIRED)
  t.mock.timers.tick(120_000)
  await Promise.resolve()
  assert.equal(sockets.length, 5)
  stop()
})

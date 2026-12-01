import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile, writeFile, unlink } from 'node:fs/promises'
import { fileURLToPath, pathToFileURL } from 'node:url'
import ts from 'typescript'

test('notification reconnect has one owner, backs off and fences previous accounts', async () => {
  const store = new Map([['userId', '7'], ['token', 'qa']])
  const timers = new Map()
  const sources = []
  let next = 0, calls = 0, pending, handshake
  globalThis.localStorage = { getItem: key => store.get(key) ?? null }
  globalThis.window = {
    setTimeout(fn, delay) { timers.set(++next, { fn, delay }); return next },
    clearTimeout: id => timers.delete(id)
  }
  globalThis.__notifyQa = {
    request: { get: async () => { calls++; return pending ?? { data: 0 } } },
    fetch: async (url, { signal }) => {
      assert.equal(url, '/api/notification/stream')
      if (handshake) await handshake
      signal.throwIfAborted()
      const body = new ReadableStream({
        start(controller) {
          sources.push(controller)
          signal.addEventListener('abort', () => controller.error(signal.reason), { once: true })
        }
      })
      return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } })
    }
  }
  const input = new URL('../src/utils/notification.ts', import.meta.url)
  const output = fileURLToPath(new URL(`.notify-qa-${process.pid}.mjs`, import.meta.url))
  const source = (await readFile(input, 'utf8'))
    .replace("import request from './request'", 'const request = globalThis.__notifyQa.request')
    .replace("import { authenticatedFetch } from './authSession'", 'const authenticatedFetch = globalThis.__notifyQa.fetch')
    .replace("from './agentStream'", "from '../src/utils/agentStream.ts'")
  await writeFile(output, ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext }
  }).outputText)
  const tick = () => new Promise(resolve => setImmediate(resolve))
  let service
  try {
    service = await import(pathToFileURL(output).href)
    const first = service.connectNotifyStream()
    await service.connectNotifyStream()
    assert.equal(sources.length, 1)
    sources[0].error(new Error('disconnected'))
    await first
    assert.equal([...timers.values()][0].delay, 5000)
    await service.connectNotifyStream()
    assert.equal(sources.length, 1, 'page mounts cannot bypass reconnect backoff')
    const timer = [...timers.values()][0]
    timers.clear()
    timer.fn()
    await tick()
    assert.equal(sources.length, 2)
    sources[1].error(new Error('disconnected again'))
    await tick()
    assert.equal([...timers.values()][0].delay, 10000)
    service.closeNotifyStream()
    assert.equal(timers.size, 0)

    let releaseHandshake
    handshake = new Promise(resolve => { releaseHandshake = resolve })
    const connecting = service.connectNotifyStream()
    service.closeNotifyStream()
    releaseHandshake()
    await connecting
    assert.equal(sources.length, 2, 'logout fences an in-flight handshake')
    assert.equal(timers.size, 0)

    let resolveCount
    pending = new Promise(resolve => { resolveCount = resolve })
    const firstCount = service.fetchNotifyUnreadCount()
    const secondCount = service.fetchNotifyUnreadCount()
    assert.equal(calls, 1)
    store.set('userId', '8')
    resolveCount({ data: 5 })
    await Promise.all([firstCount, secondCount])
    assert.equal(service.notifyUnreadCount.value, 0, 'old account result is ignored')
  } finally {
    service?.closeNotifyStream()
    await unlink(output)
    delete globalThis.__notifyQa
    delete globalThis.window
    delete globalThis.localStorage
  }
})

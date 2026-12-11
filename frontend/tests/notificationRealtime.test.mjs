import test from 'node:test'
import assert from 'node:assert/strict'
import { readFile, writeFile, unlink } from 'node:fs/promises'
import ts from 'typescript'

test('notification refresh batches signals, catches up after an in-flight read and fences account changes', async () => {
  const store = new Map([['userId', '7'], ['token', 'test']])
  const counts = []
  globalThis.localStorage = { getItem: key => store.get(key) ?? null }
  globalThis.__notificationRequest = { get: path => {
    assert.equal(path, '/notification/unread-count')
    return new Promise(resolve => counts.push(data => resolve({ data })))
  } }
  const input = new URL('../src/utils/notification.ts', import.meta.url)
  const output = new URL(`.notification-realtime-${process.pid}.mjs`, import.meta.url)
  const source = (await readFile(input, 'utf8'))
    .replace("import request from './request'", 'const request = globalThis.__notificationRequest')
    .replace("from './eventBus'", "from '../src/utils/eventBus.ts'")
  await writeFile(output, ts.transpileModule(source, {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext }
  }).outputText)
  const tick = () => new Promise(resolve => setImmediate(resolve))
  let service
  try {
    service = await import(output.href)
    const initialCount = service.fetchNotifyUnreadCount()
    const duplicateCount = service.fetchNotifyUnreadCount()
    await tick()
    assert.equal(counts.length, 1)

    const before = service.notificationRefresh.value
    const timers = new Map()
    let nextTimer = 0
    const originalSetTimeout = globalThis.setTimeout
    const originalClearTimeout = globalThis.clearTimeout
    globalThis.setTimeout = callback => { timers.set(++nextTimer, callback); return nextTimer }
    globalThis.clearTimeout = id => { timers.delete(id) }
    try {
      service.scheduleNotificationRefresh()
      service.scheduleNotificationRefresh(true)
      service.scheduleNotificationRefresh(true)
      assert.equal(timers.size, 1)
      const [id, callback] = [...timers.entries()][0]
      timers.delete(id)
      callback()
      assert.notEqual(service.notificationRefresh.value, before)
      assert.deepEqual(service.notificationRefresh.value, { received: true })
      assert.equal(counts.length, 1)

      counts[0](2)
      await tick()
      assert.equal(counts.length, 2)
      counts[1](4)
      await Promise.all([initialCount, duplicateCount])
      assert.equal(service.notifyUnreadCount.value, 4)

      const stale = service.fetchNotifyUnreadCount()
      await tick()
      service.scheduleNotificationRefresh(true)
      service.resetNotifyState()
      assert.equal(timers.size, 0)
      store.set('token', 'new-session-for-same-user')
      const current = service.fetchNotifyUnreadCount()
      await tick()
      counts[3](1)
      await current
      counts[2](10)
      await stale
      assert.equal(service.notifyUnreadCount.value, 1)
    } finally {
      service.resetNotifyState()
      globalThis.setTimeout = originalSetTimeout
      globalThis.clearTimeout = originalClearTimeout
    }
  } finally {
    await unlink(output)
    delete globalThis.localStorage
    delete globalThis.__notificationRequest
  }
})

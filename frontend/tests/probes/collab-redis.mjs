import { strict as assert } from 'node:assert'
import { existsSync } from 'node:fs'
import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'

export async function redisProbe({ owner, path, pages, insert, version, synced, control, head }) {
  const [a, b] = pages
  const signal = (name) => writeFile(join(control, 'redis.' + name), '')
  async function until(test, label, timeout = 30000) {
    const deadline = performance.now() + timeout
    while (!(await test())) {
      if (performance.now() > deadline) throw Error('Timed out waiting for ' + label)
      await sleep(100)
    }
  }
  const wait = (name) => until(() => existsSync(join(control, 'redis.' + name)), name)
  const post = (action) => owner.send('/api/collab' + path + action, 'POST', head())
  const restore = (target) => post('/versions/' + target + '/restore')
  const original = await synced(0)
  await owner.api(path + '/versions', 'POST', { ...head(), title: '故障测试起点' })
  await signal('migrate')
  await wait('durable')
  await signal('hold')
  await wait('blocked')
  const start = performance.now()
  await insert(b, '[bh-1]')
  await version(b, 1)
  await wait('held')
  await sleep(Math.max(0, 600 - (performance.now() - start)))
  const t = performance.now()
  await insert(b, '[bh-2]')
  await version(b, 2)
  const ack = Math.round(performance.now() - t)
  assert.ok(ack < 1200, 'Second ACK blocked for ' + ack + 'ms')
  const edited = await synced(2)
  assert.match(edited.content[0].content[0].text, /\[bh-2\]\[bh-1\]/)
  console.log(
    'Redis blackhole second ACK ms',
    ack,
    'both synced ms',
    Math.round(performance.now() - start),
  )
  assert.equal((await (await post('/submit')).json()).code, 409)
  assert.equal((await (await restore(0)).json()).code, 409)
  assert.deepEqual(await synced(2), edited)
  await signal('release')
  // Confirm control traffic works again without opening another browser session.
  async function recover(target) {
    await until(
      async () => {
        const res = await restore(target)
        if (res.status() === 503) return false
        const result = await res.json()
        if (result.code === 409) return false
        assert.equal(result.code, 200, result.message)
        return true
      },
      'cross-instance restore',
      45000,
    )
  }
  await recover(0)
  assert.deepEqual(await synced(3), original)
  await recover(2)
  assert.deepEqual(await synced(4), edited)
  console.log('Partition blocked submit and restore, then both nodes restored successfully')
  await signal('kill')
  await wait('down')
  await insert(a, '[offline]')
  const doc = await synced(5)
  const failed = await post('/submit')
  assert.equal(failed.status(), 503)
  assert.match((await failed.json()).message, /请求校验暂不可用/)
  await signal('restart')
  await wait('up')
  await until(async () => {
    const res = await owner.send('/api/collab/access', 'GET')
    if (res.status() === 503) return false
    assert.equal(res.status(), 200)
    return (await res.json()).data === true
  }, 'AOF-backed login')
  await recover(0)
  assert.deepEqual(await synced(6), original)
  await recover(5)
  assert.deepEqual(await synced(7), doc)
  console.log('Redis SIGKILL, 503, AOF login and control recovery verified')
}

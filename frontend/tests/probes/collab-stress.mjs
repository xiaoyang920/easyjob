import { strict as assert } from 'node:assert'
import { createHash } from 'node:crypto'
import { existsSync } from 'node:fs'
import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'

const control = process.env.TEST_CONTROL
const seconds = Number(process.env.COLLAB_STRESS_SECONDS)
const hash = (value) => createHash('sha256').update(JSON.stringify(value)).digest('hex')
const all = (pages, fn) => Promise.all(pages.map(fn))

async function insert(page, label, target = 0) {
  await page.locator('.ProseMirror[contenteditable="true"]').evaluate(
    (el, { text, target }) => {
      if (target) {
        const status = document.querySelector('.collab-actions output, .network output')
        const timing = (window.draftTiming = { target, input: Date.now() })
        const observer = new MutationObserver(() => {
          if (status.dataset.version === String(target)) {
            timing.visible = Date.now()
            observer.disconnect()
          }
        })
        observer.observe(status, { attributes: true, attributeFilter: ['data-version'] })
      }
      const editor = el.editor
      editor.view.dispatch(editor.state.tr.insertText(text, 1, 1))
    },
    { text: label, target },
  )
}

async function soak(pages, synced, frames) {
  const start = performance.now()
  let round = 0,
    nextLog = 60,
    length = 0
  const latencies = []
  let doc
  do {
    const started = Date.now()
    const now = performance.now()
    const attempts = frames.submit
    const labels = pages.map((_, i) => '[' + i + '.' + round + ']')
    await all(pages, (page, i) => insert(page, labels[i], (round + 1) * pages.length))
    doc = await synced(++round * pages.length, started)
    const text = doc.content[0].content[0].text
    length += labels.join('').length
    assert.equal(text.length, length + '仅供测试'.length)
    assert.ok(labels.every((s) => text.includes(s)))
    latencies.push(performance.now() - now)
    if (latencies.at(-1) > 2000)
      console.log(
        'Slow round',
        round,
        Math.round(latencies.at(-1)),
        'ms, submits',
        frames.submit - attempts,
      )
    const elapsed = (performance.now() - start) / 1000
    if (elapsed >= nextLog) {
      console.log(
        'Synchronized',
        Math.floor(elapsed),
        's, rounds',
        round,
        'version',
        round * pages.length,
      )
      nextLog += 60
    }
    const remaining = Math.min(2000 - (performance.now() - now), (seconds - elapsed) * 1000)
    if (remaining > 0) await sleep(remaining)
  } while (performance.now() - start < seconds * 1000)
  doc = await synced(round * pages.length)
  assert.equal(doc.content[0].content[0].text.replace(/\[\d+\.\d+\]/g, ''), '仅供测试')
  assert.equal(doc.content[1].content[0].text, '协作加粗')
  const observed = doc.content[0].content[0].text.match(/\[\d+\.\d+\]/g)
  const actual = new Set(observed)
  assert.equal(actual.size, round * pages.length)
  for (let i = 0; i < round; i++)
    for (let j = 0; j < pages.length; j++) assert.ok(actual.has('[' + j + '.' + i + ']'))
  latencies.sort((a, b) => a - b)
  const quantile = (p) => Math.round(latencies[Math.ceil(latencies.length * p) - 1])
  console.log(
    'Soak',
    JSON.stringify({
      seconds: (performance.now() - start) / 1000,
      round,
      users: pages.length,
      p50ms: quantile(0.5),
      p95ms: quantile(0.95),
      maxms: quantile(1),
    }),
  )
}

export async function stress({ login, version, origin }) {
  const users = []
  const count = Number(process.env.TEST_USERS)
  if (process.env.TEST_BURST === '1') {
    const start = performance.now()
    users.push(...(await Promise.all(Array.from({ length: count }, (_, i) => login(i + 1)))))
    console.log('Concurrent logins', count, Math.round(performance.now() - start), 'ms')
    await all(users, async ({ page }, i) => {
      const res = await page.request.post(origin + '/api/auth/refresh', {
        headers: { 'X-Auth-Refresh': '1', Origin: origin },
      })
      assert.equal(res.status(), 200, 'refresh')
      assert.equal(String((await res.json()).data.userId), String(i + 1))
    })
    console.log('Concurrent refreshes', count)
  } else {
    // Stay within the real shared-IP sign-in budget. Everyone opens the document together.
    for (let i = 1; i <= count; i++) {
      if ((count - i + 1) % 20 === 0 && i > 1) {
        console.log('Staging logins across rate-limit windows')
        await sleep(61000)
      }
      users.push(await login(i))
    }
  }
  const owner = users[0]
  const { session } = await owner.api('', 'POST', { articleId: 42, revisionId: 5, lockVersion: 0 })
  const path = '/' + session
  const { token } = await owner.api(path + '/sharing', 'PUT', { enabled: true })
  for (let i = 1; i < users.length; i++) {
    await users[i].api(path + '/join', 'POST', { token })
    await owner.api(path + '/members/' + (i + 1), 'PUT', { role: 'EDITOR' })
  }
  const pages = users.map((u) => u.page)
  const submits = []
  const frames = { pull: 0, submit: 0, presence: 0 }
  let measuring = false
  let disconnects = 0,
    authLimited = 0
  const second = process.env.TEST_SECOND_GATEWAY
  const routed = new Set()
  for (const [index, page] of pages.entries()) {
    if (second && index % 2) {
      await page.addInitScript((port) => {
        window.WebSocket = class extends WebSocket {
          constructor(...args) {
            if (String(args[0]).endsWith('/ws/draft'))
              args[0] = 'ws://127.0.0.1:' + port + '/ws/draft'
            super(...args)
          }
        }
      }, second)
      page.on('websocket', (socket) => {
        const url = new URL(socket.url())
        if (url.pathname === '/ws/draft' && url.port === second) routed.add(index)
      })
    }
    if (index === 0 && process.env.COLLAB_STRESS === 'leader') {
      // Drop a real committed reply before the editor sees it. The retry must
      // recover via the operation log rather than append the same label twice.
      await page.addInitScript(() => {
        window.WebSocket = class extends WebSocket {
          constructor(...args) {
            super(...args)
            if (!String(args[0]).endsWith('/ws/draft')) return
            this.addEventListener('message', (event) => {
              if (window.droppedDraftAck) return
              const frame = JSON.parse(event.data)
              if (
                frame.type === 'commit' &&
                [frame, ...(frame.following ?? [])].some((b) => b.author === '1')
              ) {
                window.droppedDraftAck = true
                event.stopImmediatePropagation()
                this.close()
              }
            })
          }
        }
      })
    }
    if (process.env.COLLAB_STRESS === 'soak') {
      page.on('console', (msg) => {
        if (/^Draft close code [0-9]+ at [0-9]+$/.test(msg.text()))
          console.log(msg.text(), 'client', index)
      })
      await page.addInitScript(() => {
        window.WebSocket = class extends WebSocket {
          constructor(...args) {
            super(...args)
            if (!String(args[0]).endsWith('/ws/draft')) return
            this.addEventListener('close', (event) =>
              console.log('Draft close code ' + event.code + ' at ' + Date.now()),
            )
            this.addEventListener('message', (event) => {
              const timing = window.draftTiming
              if (!timing || timing.reply) return
              const frame = JSON.parse(event.data)
              if (
                frame.type === 'commit' &&
                (frame.following?.at(-1) ?? frame).version === timing.target
              )
                timing.reply = Date.now()
            })
          }
          send(message) {
            const timing = window.draftTiming
            if (
              timing &&
              !timing.sent &&
              typeof message === 'string' &&
              message.includes('"submit"')
            )
              timing.sent = Date.now()
            super.send(message)
          }
        }
      })
    }
    page.setDefaultTimeout(45000)
    page.on('response', (response) => {
      if (response.status() === 429 && new URL(response.url()).pathname.startsWith('/api/auth/'))
        authLimited++
    })
    page.on('websocket', (socket) => {
      if (!socket.url().endsWith('/ws/draft')) return
      socket.on('close', () => disconnects++)

      socket.on('framesent', ({ payload }) => {
        const packet = JSON.parse(payload.toString())
        if (measuring && Object.hasOwn(frames, packet.type)) frames[packet.type]++
        if (['faults', 'leader'].includes(process.env.COLLAB_STRESS) && packet.type === 'submit')
          submits.push(packet)
      })
    })
  }
  let result
  const stages = []
  async function synced(number, started) {
    const traces = []
    const docs = await all(pages, async (page) => {
      await version(page, number)
      const { doc, timing } = await page
        .locator('.ProseMirror[contenteditable="true"]')
        .evaluate((el) => ({ doc: el.editor.getJSON(), timing: window.draftTiming }))
      if (started) traces.push(timing)
      return doc
    })
    if (started) {
      const elapsed = (key) => Math.max(...traces.map((t) => t[key])) - started
      assert.ok(traces.every((t) => t?.target === number && t.sent && t.reply && t.visible))
      const row = [
        number,
        started,
        elapsed('input'),
        elapsed('sent'),
        elapsed('reply'),
        elapsed('visible'),
        Date.now() - started,
      ]
      stages.push(row)
      console.log('Stages', ...row)
    }
    const hashes = new Set(docs.map(hash))
    assert.equal(hashes.size, 1, 'Divergence at version ' + number)
    result = { version: number, hash: hash(docs[0]) }
    return docs[0]
  }
  await all(pages, async (page, index) => {
    if (process.env.COLLAB_STRESS === 'leader' && index === 1) {
      await page.goto(origin + '/draft-box')
      await page.getByRole('link', { name: '多人协作', exact: true }).click()
      await page.getByRole('button', { name: '分享给我的' }).click()
      await page.getByRole('link', { name: /内测文章.*可编辑/ }).click()
      await page.waitForURL(origin + '/collab/' + session)
      console.log('Invited editor reopened document from draft directory')
    } else await page.goto(origin + '/collab/' + session)
  })
  await synced(0)
  if (second)
    assert.equal(routed.size, Math.floor(users.length / 2), 'Unexpected second gateway user count')
  console.log(users.length, 'independent Chromium users ready', new Date().toISOString())
  console.log('Draft sockets closed during startup', disconnects)
  disconnects = 0
  if (process.env.COLLAB_STRESS === 'soak') {
    await writeFile(join(control, 'begin'), '')
    while (!existsSync(join(control, 'measuring'))) await sleep(25)
    measuring = true
    await soak(pages, synced, frames)
    measuring = false
    await writeFile(join(control, 'end'), '')
    while (!existsSync(join(control, 'measured'))) await sleep(25)
    console.log('Writing frames', JSON.stringify(frames))
    console.log('Draft sockets closed during writing', disconnects)
    assert.equal(authLimited, 0, 'Authentication throttled during page startup or editing')
  } else if (process.env.COLLAB_STRESS === 'leader') {
    const [author, editor] = pages
    const btn = (page, name) => page.getByRole('button', { name, exact: true })
    await btn(editor, '批注').click()
    await editor.getByText('暂无待处理批注', { exact: true }).waitFor()
    await author
      .locator('.ProseMirror')
      .evaluate((el) => el.editor.commands.setTextSelection({ from: 1, to: 5 }))
    await btn(author, '添加批注').click()
    await author.getByLabel('批注内容').fill('请确认这句话')
    await author.getByLabel('提及成员').selectOption('2')
    await btn(author, '发表批注').click()
    await editor.getByText('请确认这句话', { exact: false }).waitFor()
    await btn(editor, '@ 我的').click()
    await btn(editor, '回复').click()
    await editor.getByLabel('批注内容').fill('已核对，保留')
    await btn(editor, '发送回复').click()
    await author.getByText('已核对，保留', { exact: true }).waitFor()
    console.log('Comment, mention and reply received across two gateways')
    await all(pages, (page, i) => insert(page, '[' + i + ']'))
    const before = await synced(pages.length)
    assert.equal(await pages[0].evaluate(() => window.droppedDraftAck), true)
    assert.equal(before.content[0].content[0].text.split('[0]').length, 2)
    console.log('Dropped ACK recovered with one copy of the edit')
    const highlight = (page) => page.locator('.ProseMirror .draft-quote')
    assert.equal(
      await highlight(editor)
        .allTextContents()
        .then((parts) => parts.join('')),
      '仅供测试',
    )
    console.log('Live comment highlight follows concurrent edits')
    const started = performance.now()
    await writeFile(join(control, 'leader.request'), '')
    const seen = (name) => existsSync(join(control, 'leader.' + name))
    while (!seen('a') && !seen('b')) await sleep(20)
    const survivor = seen('a') ? 1 : 0
    const marker = '[换主]'
    const queued = performance.now()
    await insert(pages[survivor], marker)
    await version(pages[survivor], pages.length + 1)
    console.log('Surviving client confirmed ms', Math.round(performance.now() - queued))
    while (!seen('restarted')) await sleep(20)
    before.content[0].content[0].text = marker + before.content[0].content[0].text
    assert.deepEqual(await synced(pages.length + 1), before)
    const attempts = submits.filter((p) => JSON.stringify(p.steps).includes(marker))
    assert.equal(new Set(attempts.map((p) => p.op)).size, 1)
    console.log(
      'Leader failover ms',
      Math.round(performance.now() - started),
      'attempts',
      attempts.length,
    )
    await insert(pages[1 - survivor], '[重连]')
    before.content[0].content[0].text = '[重连]' + before.content[0].content[0].text
    assert.deepEqual(await synced(pages.length + 2), before)
    const other = pages[2]
    await other.getByRole('button', { name: /^(添加)?批注$/ }).click()
    await highlight(other).first().waitFor()
    assert.equal((await highlight(other).allTextContents()).join(''), '仅供测试')
    if (!(await author.getByRole('complementary', { name: '文档批注' }).isVisible()))
      await author.getByRole('button', { name: /^(添加)?批注$/ }).click()
    await btn(author, '解决').click()
    await other.getByText('暂无待处理批注', { exact: true }).waitFor()
    await highlight(other).first().waitFor({ state: 'detached' })
    await btn(author, '已解决').click()
    await btn(author, '重新打开').click()
    await highlight(other).first().waitFor()
    assert.equal((await highlight(other).allTextContents()).join(''), '仅供测试')
    console.log('Comment reopened on original phrase after failover')
  } else if (process.env.COLLAB_STRESS === 'redis') {
    const { redisProbe } = await import('./collab-redis.mjs')
    await redisProbe({ owner, path, pages, insert, version, synced, control, head: () => result })
    assert.equal(disconnects, 0, 'Existing draft sockets must survive short Redis failures')
  } else if (process.env.COLLAB_STRESS === 'faults') {
    const { faults } = await import('./collab-faults.mjs')
    await faults({ pages, synced, insert, submits, control })
  } else throw Error('Unknown probe')
  await writeFile(join(control, 'result.json'), JSON.stringify({ ...result, stages }))
}

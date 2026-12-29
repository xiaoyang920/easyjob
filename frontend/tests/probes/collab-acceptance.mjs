// Runs against the deployed assets with disposable accounts, SQL and login keys.
import { strict as assert } from 'node:assert'
import { expect } from '@playwright/test'
import { writeFile } from 'node:fs/promises'
import { existsSync } from 'node:fs'
import { fixture, edit, verifyRich } from './collab-faults.mjs'
import { join } from 'node:path'

const button = (page, name) => page.getByRole('button', { name, exact: true })
const body = (page) => page.locator('.ProseMirror')
const status = (page) => page.locator('.collab-actions output').first()
const editable = (page, value) =>
  expect(body(page)).toHaveAttribute('contenteditable', String(value), { timeout: 15000 })
const synced = (page) => expect(status(page)).toHaveText('已同步', { timeout: 15000 })

export async function acceptance({ login, origin, dist, requestSuggestion }) {
  const owner = await login(1)
  const editor = await login(2)
  const a = owner.page
  const b = editor.page
  for (const account of [owner, editor]) assert.equal(await account.api('/access'), true)
  const result = await owner.send('/api/article/create', 'POST', {
    title: '协作验收',
    contentType: 1,
    status: 0,
    categoryId: '98123',
    isOriginal: 1,
    content: '<p>同段输入</p><p><strong>协作加粗</strong></p>',
  })
  const draft = await result.json()
  assert.equal(draft.code, 200, draft.message)
  const id = draft.data.articleId
  assert.match(String(id), /^\d+$/)
  console.log('Two logins, both pilot checks and draft creation passed')
  // Keep a handle to the actual transport for a deterministic disconnect later.
  const gateway = process.env.TEST_SECOND_GATEWAY || ''
  let changed = 0,
    longestPull = 0
  let measuring = false,
    revokeAt = 0,
    revokedMs = 0
  const sent = new Map(),
    latencies = []
  if (gateway) {
    a.on('websocket', (socket) => {
      if (!socket.url().endsWith('/ws/draft')) return
      socket.on('framesent', ({ payload }) => {
        if (!measuring) return
        const frame = JSON.parse(payload)
        if (frame.type === 'submit') sent.set(frame.op, performance.now())
      })
    })
    a.on('request', (req) => {
      if (
        req.method() === 'PUT' &&
        new URL(req.url()).pathname.endsWith('/members/2') &&
        req.postDataJSON().role === 'REVOKE'
      )
        revokeAt = performance.now()
    })
  }
  b.on('websocket', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    if (gateway) assert.equal(new URL(socket.url()).port, gateway)
    socket.on('close', () => {
      if (revokeAt && !revokedMs) revokedMs = performance.now() - revokeAt
    })
    socket.on('framereceived', ({ payload }) => {
      const frame = JSON.parse(payload)
      if (frame.type === 'changed') changed++
      if (frame.type === 'commit')
        longestPull = Math.max(longestPull, 1 + (frame.following?.length ?? 0))
      if (frame.type === 'commit' && sent.has(frame.op)) {
        latencies.push(performance.now() - sent.get(frame.op))
        sent.delete(frame.op)
      }
    })
  })
  await b.addInitScript((port) => {
    window.WebSocket = class extends WebSocket {
      constructor(...args) {
        if (port && String(args[0]).endsWith('/ws/draft'))
          args[0] = 'ws://127.0.0.1:' + port + '/ws/draft'
        super(...args)
        if (this.url.endsWith('/ws/draft')) window.draftSocket = this
      }
    }
  }, gateway)
  await a.goto(origin + '/create-article?id=' + id)
  await expect(body(a)).toContainText('同段输入')
  const articleUrl = a.url()
  await button(a, '分享').click()
  await synced(a)
  assert.equal(a.url(),articleUrl)
  await a.getByLabel('链接访问范围').selectOption('link')
  // Use the actual link from the dialog without overwriting the host clipboard.
  await a.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }))
  await button(a, '复制分享链接').click()
  const invite = await a.getByLabel('手动复制链接').inputValue()
  const room = invite.split('/join#')[0]
  assert.match(room, /\/collab\/[a-f0-9-]+$/)
  const session = new URL(room).pathname.slice('/collab'.length)
  const token = new URL(invite).hash.slice(1)
  assert.ok(token && invite === room + '/join#' + token)
  await b.goto(invite)
  await expect(b).toHaveURL(room)
  await editable(b, false)
  const role = a.getByLabel('编辑的权限', { exact: true })
  await expect(role).toHaveValue('LINK', { timeout: 12000 })
  await role.selectOption('EDITOR')
  await editable(b, true)
  await button(a, '关闭分享').click()
  await expect(b.getByLabel('文章标题')).toHaveValue('协作验收')
  await expect(b.getByLabel('文章标题')).not.toBeEditable()
  await expect(b.locator('.editor-sidebar')).toHaveCount(0)
  const savedSettings=a.waitForResponse(res=>res.request().method()==='PUT' &&
    new URL(res.url()).pathname==='/api/collab'+session+'/settings')
  await a.getByLabel('文章标题').fill('协作验收更新')
  await a.keyboard.press('ControlOrMeta+s')
  const settings=await (await savedSettings).json()
  assert.equal(settings.code,200,settings.message)
  assert.deepEqual(await editor.api(session+'/settings'),{title:'协作验收更新'})
  await expect(body(a)).toContainText('同段输入')
  console.log('In-place title save, shared link, read-only join and individual editor grant passed')
  await button(a, '查看在线成员 编辑').click({ timeout: 12000 })
  await button(a, '管理权限').click()
  await expect(role).toBeFocused()
  await expect(role).toHaveValue('EDITOR')
  await button(a, '关闭分享').click()
  await body(a).evaluate(el => el.editor.view.focus())
  await expect(b.locator('.peer-caret[data-user="1"]')).toHaveCount(1, { timeout: 8000 })
  await button(b, '查看在线成员 作者').click()
  await expect(button(b, '管理权限')).toHaveCount(0)
  await button(b, '定位光标').click()
  await expect(b.getByText('对方当前没有可定位的光标')).toHaveCount(0)
  // An open tab with focus in the title must keep its last caret past the roster TTL.
  await a.getByLabel('文章标题').focus()
  await b.waitForTimeout(6600)
  await expect(b.locator('.peer-caret[data-user="1"]')).toHaveCount(1)
  console.log('Online avatar permissions, cursor navigation and idle heartbeat passed')
  const pages = [a, b]
  const doc = (page) => body(page).evaluate((el) => el.editor.getJSON())
  async function converge() {
    await expect
      .poll(
        async () => {
          const versions = await Promise.all(pages.map((p) => status(p).getAttribute('data-version')))
          return (
            versions[0] !== null &&
            versions[0] === versions[1] &&
            JSON.stringify(await doc(a)) === JSON.stringify(await doc(b))
          )
        },
        { timeout: 15000 },
      )
      .toBe(true)
    return doc(a)
  }
  if (gateway) {
    await expect(a.locator('.collab-actions .peer')).toHaveAttribute('title', '编辑', { timeout: 8000 })
    await expect(b.locator('.collab-actions .peer')).toHaveAttribute('title', '作者', { timeout: 8000 })
    await body(a).evaluate((el) => el.editor.view.focus())
    await expect(b.locator('.peer-caret[data-name="作者"]')).toHaveCount(1, { timeout: 8000 })
    assert.ok(changed > 0, 'Missing cross-instance grant notification')
    changed = 0
    console.log('Cross-instance grant, online names and cursor passed')
  }
  const ime = await Promise.all(
    pages.map(async (page) => {
      const cdp = await page.context().newCDPSession(page)
      await body(page).evaluate((el) => {
        el.editor.commands.setTextSelection(2)
        el.editor.view.focus()
      })
      await cdp.send('Input.imeSetComposition', { text: 'zh', selectionStart: 2, selectionEnd: 2 })
      return cdp
    }),
  )
  const words = ['中文甲', '中文乙']
  await Promise.all(ime.map((cdp, i) => cdp.send('Input.insertText', { text: words[i] })))
  for (const page of pages) for (const word of words) await expect(body(page)).toContainText(word)
  const initial = await converge()
  assert.match(initial.content[0].content[0].text, /^同(中文甲中文乙|中文乙中文甲)段输入$/)
  if (gateway) assert.ok(changed > 0, 'Missing cross-instance document notification')
  console.log('Two simultaneous Chromium IME compositions converged')

  if (process.env.COLLAB_TEST_LONG === '1') {
    const size = await body(a).evaluate(el => el.editor.state.doc.content.size)
    // Stay below the individual WebSocket frame limit while constructing the document.
    for (let i = 0; i < 5; i++) {
      await body(a).evaluate(el => {
        const { state, view } = el.editor
        const paragraphs = Array.from({ length: 50 }, () =>
          state.schema.nodes.paragraph.create(null, state.schema.text('长文输入验证'.repeat(33) + '正文')),
        )
        view.dispatch(state.tr.insert(state.doc.content.size, paragraphs))
      })
      await converge()
    }
    const input = [], remote = []
    for (let i = 0; i < 30; i++) {
      const target = Number(await status(a).getAttribute('data-version')) + 1
      await status(b).evaluate((el, target) => {
        window.peerReceipt = new Promise((resolve, reject) => {
          const observer = new MutationObserver(() => {
            if (Number(el.dataset.version) !== target) return
            observer.disconnect()
            clearTimeout(timer)
            resolve(Date.now())
          })
          const timer = setTimeout(() => {
            observer.disconnect()
            reject(Error('Long document sync timeout'))
          }, 10000)
          observer.observe(el, { attributes: true, attributeFilter: ['data-version'] })
        })
      }, target)
      const [start, elapsed] = await body(a).evaluate(el => {
        const { state, view } = el.editor
        const start = Date.now(), before = performance.now()
        view.dispatch(state.tr.insertText('测', state.doc.content.size - 1))
        return [start, performance.now() - before]
      })
      input.push(elapsed)
      remote.push((await b.evaluate(() => window.peerReceipt)) - start)
      await expect(status(a)).toHaveAttribute('data-version', String(target))
    }
    await converge()
    const percentiles = values => {
      values.sort((a,b) => a-b)
      return [0.5, 0.95].map(q => values[Math.ceil(values.length * q)-1].toFixed(1)).join('/')
    }
    console.log('50k Chinese chars, 30 edits, p50/p95 ms, local dispatch', percentiles(input),
      'peer confirmed', percentiles(remote))
    // One paragraph, six Shift+Enter breaks. The author comments on line four,
    // the other editor promotes only line six to H2 and then undoes that edit.
    await body(a).evaluate(el => {
      const { state, view } = el.editor
      const lines = ['一', '二', '三', '四', '五', '第六行', '七']
      const content = lines.flatMap((text, i) => [
        ...(i ? [state.schema.nodes.hardBreak.create()] : []), state.schema.text(text),
      ])
      view.dispatch(state.tr.insert(state.doc.content.size, state.schema.nodes.paragraph.create(null, content)))
    })
    const seven = await converge()
    async function pick(page, offset, length) {
      await body(page).evaluate((el, {offset, length}) => {
        const e = el.editor
        const from = e.state.doc.content.size - e.state.doc.lastChild.nodeSize + 1 + offset
        e.view.focus()
        e.commands.setTextSelection({from, to: from + length})
        e.commands.scrollIntoView()
      }, {offset, length})
    }
    await pick(a, 6, 1)
    await button(a, '添加批注').click()
    await a.getByLabel('批注内容').fill('保留第四行')
    await button(a, '发表批注').click()
    await expect(a.getByText('保留第四行', {exact:true})).toBeVisible()
    await button(a, '关闭批注').click()
    for (const page of pages) await expect(body(page).locator('.draft-quote')).toHaveText('四')
    await pick(b, 10, 3)
    await b.getByLabel('段落样式').selectOption('2')
    await converge()
    for (const page of pages) {
      await expect(body(page).locator('h2')).toHaveText('第六行')
      await expect(body(page).locator('.draft-quote')).toHaveText('四')
      await expect(body(page).locator('p').last()).toHaveText('七')
    }
    await button(b, '撤销').click()
    assert.ok(JSON.stringify(await converge()) === JSON.stringify(seven), 'Undo must restore all seven lines')
    await expect(body(a).locator('.draft-quote')).toHaveText('四')
    console.log('Peer formatting of line six, comment on line four and single undo passed')
    await body(a).evaluate((el, size) => {
      const { state, view } = el.editor
      view.dispatch(state.tr.delete(size, state.doc.content.size))
    }, size)
    assert.deepEqual(await converge(), initial)
  }

  const { panel, response } = await requestSuggestion(a)
  const sse = await response
  assert.equal(sse.status(), 200)
  await expect.poll(() => existsSync(join(dist, '..', 'pending')), { timeout: 20000 }).toBe(true)
  await body(b).evaluate((el) => {
    const { state, view } = el.editor
    view.dispatch(state.tr.insertText('改', state.doc.firstChild.nodeSize + 3))
  })
  await expect(body(a)).toContainText('协作改加粗')
  await converge()
  await writeFile(join(dist, '..', 'continue'), '')
  const stream = await sse.text()
  assert.ok(stream.includes('__EDITOR_EDITS__:') && stream.includes('[DONE]'))
  await expect(panel).toContainText('选区已变化')
  await button(panel, '应用修改').click()
  await expect(panel).toContainText('已保留最新内容')
  await expect(body(a)).not.toContainText('作者采纳')
  console.log('Stale AI suggestion rejected after a real peer changed its selection')

  await body(a).evaluate(
    (el, fixture) => el.editor.commands.insertContentAt(el.editor.state.doc.content.size, fixture),
    fixture,
  )
  await expect(body(b).locator('td')).toHaveCount(4)
  await converge()
  await Promise.all([body(a).evaluate(edit, 0), body(b).evaluate(edit, 1)])
  await expect(body(b).locator('td')).toHaveCount(6)
  await expect(body(a)).toContainText('表格丙')
  await converge()
  await Promise.all([body(a).evaluate(edit, 2), body(b).evaluate(edit, 3)])
  await expect(body(b)).toContainText('// 注释')
  await expect(body(a).locator('img[alt="协作配图"]')).toHaveJSProperty('naturalWidth', 1)
  await converge()
  await body(b).evaluate(edit, 4)
  await expect(body(a)).toContainText('新增子项')
  verifyRich(await converge())
  console.log('Concurrent table, code, inline image and nested list passed')
  if (process.env.TEST_HISTORY) {
    // Exercise the actual collaboration toolbar and remote rendering.
    await body(b).evaluate((el) => {
      const e = el.editor
      e.chain().insertContentAt(e.state.doc.content.size, { type: 'paragraph' }).focus('end').run()
    })
    await b.keyboard.insertText('/h2')
    await b.getByRole('option', { name: /二级标题/ }).click()
    await b.keyboard.insertText('协作目录')
    await expect(body(a).locator('h2')).toHaveText('协作目录')
    await expect(a.locator('.editor-toc .toc-entry')).toHaveText('协作目录')
    await converge()
    await body(b).evaluate((el) => {
      const e = el.editor,
        end = e.state.doc.content.size - 1
      e.commands.setTextSelection({ from: end - 4, to: end })
    })
    await button(b, '链接').click()
    await b.locator('.el-message-box input').fill('https://example.org/read')
    await b.locator('.el-message-box input').press('Enter')
    await expect(body(a).locator('h2 a')).toHaveAttribute('href', 'https://example.org/read')
    await converge()
    await b.route('**/file/upload-article-image', (route) =>
      route.fulfill({
        json: { code: 200, data: { url: '/uploads/pilot.png' } },
      }),
    )
    await body(b).evaluate((el) => el.editor.commands.focus('end'))
    const picker = b.waitForEvent('filechooser')
    await button(b, '上传图片').click()
    await (
      await picker
    ).setFiles({ name: '插图.png', mimeType: 'image/png', buffer: Buffer.from('fixture') })
    await expect(body(a).locator('img[alt="插图.png"]')).toHaveCount(1)
    console.log('Shared slash menu, outline, link and fixture upload synchronized')
    const named = await converge()
    await expect(button(b, '版本历史')).toHaveCount(0)
    const forbidden = await editor.send('/api/collab' + session + '/versions', 'GET')
    assert.equal((await forbidden.json()).code, 403)
    await button(a, '版本历史').click()
    await a.getByLabel('版本名称').fill('双人初稿')
    await button(a, '保存版本').click()
    await expect(a.getByText('当前版本已保留')).toBeVisible()
    await button(a, '关闭版本历史').click()
    await body(b).evaluate((el) =>
      el.editor.view.dispatch(el.editor.state.tr.insertText('恢复前修改', 1)),
    )
    await expect(body(a)).toContainText('恢复前修改')
    const modified = await converge()
    async function restore(title, expected) {
      await button(a, '版本历史').click()
      await a.getByRole('button', { name: new RegExp(title) }).click()
      await expect(a.locator('dialog pre')).toContainText('协作改加粗')
      await button(a, '恢复此版本').click()
      await button(a, '确认恢复').click()
      await expect(a.getByRole('dialog', { name: '版本历史' })).toBeHidden({ timeout: 12000 })
      await expect.poll(() => doc(b)).toEqual(expected)
      assert.deepEqual(await converge(), expected)
    }
    async function signal(request, response) {
      await writeFile(join(dist, '..', request), '')
      await expect.poll(() => existsSync(join(dist, '..', response)), { timeout: 45000 }).toBe(true)
    }
    const dynamic = process.env.TEST_MEMBERSHIP
    if (dynamic) {
      await signal('scale-out', 'scaled')
      await b.evaluate(() => {
        const socket = window.draftSocket
        const send = socket.send.bind(socket)
        socket.send = (payload) => {
          if (JSON.parse(payload).type === 'drain_ack') {
            socket.send = send
            window.releaseVote = () => send(payload)
            return
          }
          send(payload)
        }
      })
      const blocked = a.waitForResponse(
        (res) => new URL(res.url()).pathname === '/api/collab' + session + '/submit',
      )
      await button(a, '提交审核').click()
      await button(a, '确认送审').click()
      await b.waitForFunction(() => !!window.releaseVote)
      await signal('voting', 'joined')
      await b.evaluate(() => window.releaseVote())
      assert.equal((await (await blocked).json()).code, 409)
      await Promise.all(pages.map((page) => editable(page, true)))
      assert.deepEqual(await converge(), modified)
      await signal('rolled-back', 'clean')
      console.log('Roster change during ACK rolled back submission and preserved the active draft')
    }
    await restore('双人初稿', named)
    if (dynamic) {
      await signal('crash-idle', 'crashed')
      const blocked = a.waitForResponse(
        (res) => new URL(res.url()).pathname === '/api/collab' + session + '/submit',
      )
      await button(a, '提交审核').click()
      await button(a, '确认送审').click()
      assert.equal((await (await blocked).json()).code, 409)
      await Promise.all(pages.map((page) => editable(page, true)))
      assert.deepEqual(await converge(), named)
      console.log('Missing process vote blocked submission despite extra Redis subscriber')
      await signal('missing-vote', 'replaced')
    }
    await restore('查看并撤销上次恢复', modified)
    if (dynamic) await signal('scale-in', 'scaled-in')
    console.log('Owner-only version save, preview, restore and undo via automatic backup passed')
  }
  if (gateway) {
    measuring = true
    for (let i = 1; i <= 20; i++) {
      await body(a).evaluate(
        (el, i) => el.editor.view.dispatch(el.editor.state.tr.insertText('[' + i + ']', 1)),
        i,
      )
      await expect(body(b)).toContainText('[' + i + ']')
      await converge()
    }
    measuring = false
    assert.equal(latencies.length, 20)
    latencies.sort((l, r) => l - r)
    console.log(
      '20 cross-instance submit-to-peer-commit samples (ms), p95/max',
      Math.ceil(latencies[18]),
      Math.ceil(latencies[19]),
    )
  }
  await button(a, '分享').click()
  changed = 0
  await role.selectOption('VIEWER')
  await editable(b, false)
  await expect(status(b)).toContainText('只读')
  if (gateway) assert.ok(changed > 0, 'Missing downgrade notification')
  await role.selectOption('EDITOR')
  await editable(b, true)
  await button(a, '移除编辑').click()
  await expect(status(b)).toContainText('没有访问权限', { timeout: 12000 })
  await editable(b, false)
  if (gateway) {
    assert.ok(revokedMs > 0, 'Missing remote socket close')
    console.log('Member removal request to remote WebSocket close (ms)', Math.ceil(revokedMs))
  }
  const rejected = await editor.send('/api/collab' + session + '/join', 'POST', { token })
  assert.equal((await rejected.json()).code, 403)
  await a.getByLabel('用户 ID', { exact: true }).fill('2')
  await a.getByLabel('新成员权限').selectOption('EDITOR')
  await button(a, '添加成员').click()
  await expect(role).toHaveValue('EDITOR')
  await button(a, '关闭分享').click()
  await b.reload()
  await editable(b, true)
  await converge()
  console.log(
    'Downgrade, restoration, revocation, denied link replay and explicit re-invite passed',
  )

  await b.context().setOffline(true)
  await b.evaluate(() => window.draftSocket.close())
  await expect(status(b)).toContainText('离线只读')
  longestPull = 0
  if (process.env.TEST_HISTORY) {
    for (let i = 0; i < 10; i++) {
      const old = await status(a).getAttribute('data-version')
      await body(a).evaluate((el) =>
        el.editor.view.dispatch(el.editor.state.tr.insertText('追', 1)),
      )
      await expect(status(a)).toHaveAttribute('data-version', String(Number(old) + 1))
      await synced(a)
    }
  }
  await editable(b, false)
  await body(a).evaluate((el) =>
    el.editor.view.dispatch(el.editor.state.tr.insertText('重连补齐', 1)),
  )
  await expect(body(a)).toContainText('重连补齐')
  await synced(a)
  if (gateway) {
    const blocked = a.waitForResponse(
      (res) => new URL(res.url()).pathname === '/api/collab' + session + '/submit',
    )
    await button(a, '提交审核').click()
    await button(a, '确认送审').click()
    assert.equal((await (await blocked).json()).code, 409)
    await editable(a, true)
    await synced(a)
    console.log('Absent remote editor blocked review, owner resumed')
  }
  await b.context().setOffline(false)
  await expect(body(b)).toContainText('重连补齐', { timeout: 15000 })
  await editable(b, true)
  const latest = await converge()
  if (process.env.TEST_HISTORY) {
    assert.equal(longestPull, 8)
    console.log('Eleven missed commits caught up in bounded groups')
  }
  await Promise.all(pages.map((p) => p.reload()))
  await Promise.all(pages.map(synced))
  assert.deepEqual(await converge(), latest)
  verifyRich(latest)
  console.log('Offline read-only, catch-up and two full reloads passed')

  const submitPath = '/api/collab' + session + '/submit'
  if (gateway) {
    // Drop just the remote ACK, keeping the transport and presence heartbeats alive.
    await b.evaluate(() => {
      const socket = window.draftSocket
      const send = socket.send.bind(socket)
      socket.send = (payload) => {
        if (JSON.parse(payload).type === 'drain_ack') {
          window.droppedAck = true
          socket.send = send
          return
        }
        send(payload)
      }
    })
    const blocked = a.waitForResponse((res) => new URL(res.url()).pathname === submitPath)
    await button(a, '提交审核').click()
    await button(a, '确认送审').click()
    await editable(b, false)
    assert.equal((await (await blocked).json()).code, 409)
    assert.equal(await b.evaluate(() => window.droppedAck), true)
    await Promise.all(pages.map((page) => editable(page, true)))
    assert.deepEqual(await converge(), latest)
    console.log('Missing remote ACK blocked review, both editors resumed unchanged')
  }
  let submissions = 0
  a.on('request', (req) => {
    if (new URL(req.url()).pathname === submitPath && req.method() === 'POST') submissions++
  })
  await button(a, '提交审核').click()
  await expect(button(a, '确认送审')).toBeVisible()
  await body(b).evaluate((el) =>
    el.editor.view.dispatch(el.editor.state.tr.insertText('最后校对', 1)),
  )
  await expect(body(a)).toContainText('最后校对')
  const corrected = await converge()
  await button(a, '确认送审').click()
  await expect(a.getByText('正文已变化，请确认最新内容', { exact: true })).toBeVisible()
  assert.equal(submissions, 0)
  await editable(b, true)
  assert.deepEqual(await converge(), corrected)
  console.log('Stale review confirmation blocked before sending a request')

  await writeFile(join(dist, '..', 'expected.json'), JSON.stringify(corrected))
  await button(a, '提交审核').click()
  const submit = a.waitForResponse((res) => new URL(res.url()).pathname === submitPath)
  await button(a, '确认送审').click()
  const receipt = await (await submit).json()
  assert.equal(receipt.code, 200, receipt.message)
  await expect(a).toHaveURL(origin + '/draft-box')
  assert.equal(submissions, 1)
  await expect(status(b)).toContainText('协作已结束')
  await editable(b, false)
  console.log('Online peer drained and locked, owner returned to draft box')
}

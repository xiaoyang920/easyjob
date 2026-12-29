import { createServer } from 'vite'
import { chromium } from 'playwright'
import { strict as assert } from 'node:assert'
import { liveSuggestion } from './collab-model.mjs'
const tickets = process.env.TEST_TICKETS.split(',')
const server = await createServer({
  define: { 'import.meta.env.VITE_COLLAB_ENABLED': JSON.stringify('true') },
  // stdout is the control channel for the JVM fixture. Never interleave HMR logs.
  server: { host: '127.0.0.1', port: 3196, strictPort: true, open: false, hmr: false, watch: null },
})
await server.listen()
const browser = await chromium.launch()
async function open(index) {
  const c = await browser.newContext()
  const page = await c.newPage()
  page.setDefaultTimeout(6000)
  page.setDefaultNavigationTimeout(30000)
  page.on('pageerror', (err) => console.error(err.message))
  page.on('websocket', (ws) => {
    if (ws.url().endsWith('/ws/draft'))
      ws.on('socketerror', () => console.error('draft socket error'))
  })
  await page.addInitScript((token) => {
    localStorage.setItem('token', token)
    window.WebSocket = class extends WebSocket {
      constructor(...args) {
        super(...args)
        if (!this.url.endsWith('/ws/draft')) return
        window.draftSocket = this
        this.addEventListener('message', (event) => {
          if (window.loseAck && JSON.parse(event.data).type === 'commit') {
            window.loseAck = false
            event.stopImmediatePropagation()
            this.close()
          }
        })
      }
    }
  }, tickets[index])
  await page.goto('http://127.0.0.1:3196/tests/probes/tiptap.html?session=' + process.env.TEST_ROOM)
  return page
}
async function version(p, min = 1) {
  await p.waitForFunction(
    (n) => Number(document.querySelector('output')?.dataset.version) >= n,
    min,
  )
}
async function edit(page, text) {
  await page.locator('.ProseMirror').click()
  await page.keyboard.press('End')
  await page.keyboard.insertText(text)
}
async function holdSubmit(page) {
  await page.evaluate(() => {
    const socket = window.draftSocket
    const send = socket.send.bind(socket)
    socket.send = (raw) => {
      if (JSON.parse(raw).type !== 'submit') return send(raw)
      window.held = JSON.parse(raw)
      window.releaseSubmit = () => send(raw)
    }
  })
}
async function reloadUnsynced(page) {
  await page.reload()
  await page.locator('.ProseMirror').waitFor()
}
async function waitForBackupCleanup(page) {
  await page.waitForFunction(
    () => !Object.keys(sessionStorage).some((k) => k.startsWith('easyjob:collab:')),
  )
}
// Use the actual pilot route, websocket, step validator and database.
// Account APIs and SSE framing stay local even when using a live model.
async function checkAssistant(peer, viewer) {
  const live = process.env.EASYJOB_COLLAB_LIVE === '1'
  const owner = await browser.newPage({ viewport: { width: 1500, height: 920 } })
  owner.setDefaultTimeout(8000)
  owner.setDefaultNavigationTimeout(30000)
  await owner.addInitScript((token) => {
    localStorage.setItem('token', token)
    localStorage.setItem('userId', '1')
  }, tickets[0])
  await owner.routeWebSocket(/\/ws\/(?!draft)/, () => {})
  let release, captured
  const waiting = new Promise((resolve) => {
    release = resolve
  })
  const started = new Promise((resolve) => {
    captured = resolve
  })
  await owner.route('**/api/**', async (route) => {
    const req = route.request(),
      path = new URL(req.url()).pathname
    let data = []
    if (path.endsWith('/auth/refresh')) data = { token: tickets[0], userId: '1' }
    if (path.endsWith('/collab/access')) data = true
    if (path.endsWith('/user/space/1')) data = { status: 1, role: 0 }
    if (path.endsWith('/agent/run-overview')) data = { items: [] }
    if (path.endsWith('/agent/chat/stream')) {
      const input = req.postDataJSON()
      const s = input.editorContext
      captured(input)
      const answer = await waiting
      const proposal = {
        id: 'e'.repeat(64),
        documentId: s.document_id,
        snapshotId: s.snapshot_id,
        target: 'selection',
        before: s.selection,
        after: '作者采纳',
        format: 'text',
        explanation: '试改',
      }
      const events = [
        '__CONV_ID__:123',
        '__RUN_ID__:probe',
        '__REPLY__:' + JSON.stringify({ content: answer?.reply ?? '建议已生成' }),
        '__EDITOR_EDITS__:' + JSON.stringify(answer?.edits ?? [proposal]),
        '[DONE]',
      ]
      return route.fulfill({
        contentType: 'text/event-stream',
        body: events.map((x) => 'data:' + x + '\n\n').join(''),
      })
    }
    return route.fulfill({ json: { code: 200, data } })
  })
  try {
    await owner.goto('http://127.0.0.1:3196/collab/' + process.env.TEST_ROOM)
    await version(owner)
    await owner
      .locator('.ProseMirror strong')
      .filter({ hasText: '协作加粗' })
      .first()
      .evaluate((el) => {
        el.closest('[contenteditable]').focus()
        const range = document.createRange()
        range.selectNodeContents(el)
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        document.dispatchEvent(new Event('selectionchange'))
      })
    await owner.getByRole('button', { name: '引用给 AI' }).click()
    const panel = owner.locator('#writing-ai-panel')
    const question = '请把选中文字改成“作者采纳”，给我一条可应用的修改建议。'
    await panel.getByRole('textbox', { name: '消息内容' }).fill(question)
    await panel.getByRole('button', { name: '发送消息', exact: true }).click()
    const input = await Promise.race([started, owner.waitForTimeout(6000).then(() => null)])
    assert.equal(input?.message, question)
    const snapshot = input.editorContext
    assert.equal(snapshot.document_id, process.env.TEST_ROOM)
    assert.equal(snapshot.selection, '协作加粗')
    assert.equal(snapshot.content, '')
    async function insertPrefix() {
      const first = peer.locator('.ProseMirror > p').first()
      await first.click()
      await peer.keyboard.press('Home')
      await peer.keyboard.insertText('协作者前缀')
      await owner
        .locator('.ProseMirror')
        .getByText(/协作者前缀/)
        .first()
        .waitFor()
      await version(owner, snapshot.collaboration.version + 1)
    }
    const [answer] = await Promise.all([live ? liveSuggestion(input) : undefined, insertPrefix()])
    if (live) {
      assert.equal(answer.edits.length, 1)
      assert.equal(answer.edits[0].after, '作者采纳')
      console.error('Live collaboration probe', answer.model, answer.calls, answer.elapsed_ms)
    }
    release(answer)
    await panel.getByRole('button', { name: '应用修改', exact: true }).click()
    for (const p of [peer, viewer])
      await p.locator('.ProseMirror strong').filter({ hasText: '作者采纳' }).waitFor()
    await version(owner, snapshot.collaboration.version + 2)
    await panel.getByRole('button', { name: '撤销本次修改' }).click()
    for (const p of [peer, viewer]) {
      await p.locator('.ProseMirror strong').filter({ hasText: '协作加粗' }).waitFor()
      assert.match(await p.locator('.ProseMirror').innerText(), /协作者前缀/)
    }
    await version(owner, snapshot.collaboration.version + 3)
  } finally {
    release()
    await owner.close()
  }
}
try {
  const [a, b, c, d] = await Promise.all([0, 1, 2, 3].map(open))
  await Promise.all([version(a), version(b), version(c), d.getByText(/没有访问权限/).waitFor()])
  assert.equal(await c.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  assert.equal(await c.getByRole('toolbar', { name: '协作正文格式' }).count(), 0)
  assert.equal(await d.locator('.ProseMirror').count(), 0)
  await Promise.all([edit(a, '甲端'), edit(b, '乙端')])
  await Promise.all([version(a, 3), version(b, 3), version(c, 3)])
  const body = await a.locator('.ProseMirror').innerText()
  assert.match(body, /甲端/)
  assert.match(body, /乙端/)
  assert.equal(await b.locator('.ProseMirror').innerText(), body)
  assert.equal(await c.locator('.ProseMirror').innerText(), body)
  await b.evaluate(() => window.draftSocket.close())
  await b.getByText(/离线只读/).waitFor()
  assert.equal(await b.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  await edit(a, '恢复')
  await version(a, 4)

  await version(b, 4)
  await b.evaluate(() => (window.loseAck = true))
  await edit(b, '仅一次')
  await b.getByText(/离线只读/).waitFor()
  await version(b, 5)
  await version(a, 5)
  assert.equal((await a.locator('.ProseMirror').innerText()).split('仅一次').length, 2)
  await b.reload()
  await version(b, 5)
  assert.match(await b.locator('.ProseMirror').innerText(), /恢复/)
  b.on('dialog', (dialog) => dialog.accept())
  // Drop the submit itself, add a buffered transaction, then reload.
  await holdSubmit(b)
  await edit(b, '刷新找回')
  await b.waitForFunction(() => !!window.held)
  const held = await b.evaluate(() => window.held)
  await b.keyboard.insertText('后续输入')
  await reloadUnsynced(b)
  const prompt = b.getByRole('region', { name: '恢复本地修改' })
  const restore = b.getByRole('button', { name: '恢复并同步' })
  await restore.waitFor()
  await prompt.getByText('预览本地正文').click()
  assert.match(await prompt.locator('pre').innerText(), /刷新找回后续输入/)
  await b.screenshot({ path: '../temp/collab-recovery.png' })
  assert.equal(await b.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  assert.doesNotMatch(await a.locator('.ProseMirror').innerText(), /刷新找回/)
  await b.evaluate(() => {
    const socket = window.draftSocket
    const send = socket.send.bind(socket)
    socket.send = (raw) => {
      if (JSON.parse(raw).type === 'submit') window.firstRetry ??= JSON.parse(raw)
      send(raw)
    }
  })
  await restore.click()
  await a.getByText(/刷新找回后续输入/).waitFor()
  await waitForBackupCleanup(b)
  assert.deepEqual(await b.evaluate(() => window.firstRetry), held)
  assert.equal((await a.locator('.ProseMirror').innerText()).split('刷新找回').length, 2)

  // The server accepted this edit, but the tab did not receive the ACK.
  await b.evaluate(() => {
    window.draftSocket.addEventListener(
      'message',
      (event) => {
        if (JSON.parse(event.data).type === 'commit') event.stopImmediatePropagation()
      },
      true,
    )
  })
  await edit(b, '已落库')
  await a.getByText(/已落库/).waitFor()
  await reloadUnsynced(b)
  await version(b)
  await waitForBackupCleanup(b)
  assert.equal(await prompt.count(), 0)
  assert.equal((await b.locator('.ProseMirror').innerText()).split('已落库').length, 2)

  // A peer edits while the recovery prompt is open. Only export/discard remain.
  await holdSubmit(b)
  await edit(b, '副本独有')
  await b.waitForFunction(() => !!window.held)
  await reloadUnsynced(b)
  await restore.waitFor()
  await edit(a, '他人新内容')
  await b.getByText(/服务器正文已有更新/).waitFor()
  assert.equal(await restore.count(), 0)
  assert.match(await b.locator('.ProseMirror').innerText(), /他人新内容/)
  assert.doesNotMatch(await a.locator('.ProseMirror').innerText(), /副本独有/)
  const file = b.waitForEvent('download')
  await b.getByRole('button', { name: '导出本地副本' }).click()
  const { readFile } = await import('node:fs/promises')
  const html = await readFile(await (await file).path(), 'utf8')
  assert.match(html, /副本独有/)
  assert.doesNotMatch(html, /他人新内容/)
  await b.getByRole('button', { name: '放弃本地修改' }).click()
  await waitForBackupCleanup(b)
  await version(b)
  assert.equal(await b.locator('.ProseMirror').getAttribute('contenteditable'), 'true')
  // Quota failures must surface locally without interrupting normal synchronization.
  await b.evaluate(() => {
    const put = Storage.prototype.setItem
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith('easyjob:collab:')) throw new DOMException('full', 'QuotaExceededError')
      put.call(this, key, value)
    }
  })
  await edit(b, '正常同步')
  await b.getByText(/本页暂存异常/).waitFor()
  await a.getByText(/正常同步/).waitFor()
  await b.reload()
  await version(b)
  assert.equal(await prompt.count(), 0)
  await a.getByRole('button', { name: '插入表格' }).click()
  await a.getByRole('button', { name: '2 行 2 列' }).click()
  await b.locator('td').first().waitFor()
  await b.locator('td').first().click()
  await b.keyboard.insertText('通过')
  await a.locator('td').getByText('通过').first().waitFor()
  await a.locator('.peer-caret').first().waitFor({ state: 'attached' })
  await a.screenshot({ path: '../temp/collab-network.png' })
  const cells = a.locator('td')
  await cells.first().click()
  await a.keyboard.down('Shift')
  await cells.nth(1).click()
  await a.keyboard.up('Shift')
  await a.getByRole('button', { name: '合并单元格' }).click()
  await b.locator('td[colspan="2"]').waitFor()
  await a.getByRole('button', { name: '拆分单元格' }).click()
  await b.locator('td').nth(1).waitFor()
  await a.locator('.ProseMirror > p').first().click()
  await a.getByRole('button', { name: '代码块', exact: true }).click()
  await a.getByLabel('代码语言').selectOption('java')
  await b.locator('pre code.language-java').waitFor()
  await a.getByRole('button', { name: '转为正文' }).click()
  await b.locator('.ProseMirror > p').first().waitFor()
  const first = a.locator('.ProseMirror > p').first()
  await first.hover()
  await a.getByRole('button', { name: '移动段落' }).click()
  await a.getByRole('menuitemradio', { name: '二级标题' }).click()
  await b.locator('.ProseMirror > h2').first().waitFor()
  await b.locator('.ProseMirror > h2').first().click()
  await b.getByLabel('段落样式').selectOption('0')
  await first.waitFor()
  await first.click()
  await a.keyboard.press('End')
  await a.getByRole('button', { name: '加粗' }).click()
  await a.keyboard.insertText('协作加粗')
  await c.locator('.ProseMirror strong').filter({ hasText: '协作加粗' }).waitFor()
  await b.locator('.ProseMirror > p').first().hover()
  await b.getByRole('button', { name: '移动段落' }).click()
  await b.getByRole('menu', { name: '段落操作' }).waitFor()
  await a.getByRole('button', { name: '撤销' }).click()
  await b.getByRole('menu', { name: '段落操作' }).waitFor({ state: 'detached' })
  await c.getByText('协作加粗').waitFor({ state: 'detached' })
  await a.getByRole('button', { name: '重做' }).click()
  await b.locator('.ProseMirror strong').filter({ hasText: '协作加粗' }).waitFor()
  await checkAssistant(b, c)
  await c.evaluate(
    (session) =>
      window.draftSocket.send(
        JSON.stringify({
          type: 'submit',
          client: crypto.randomUUID(),
          op: crypto.randomUUID(),
          base: 0,
          session,
          schema: 3,
          steps: [
            {
              stepType: 'replace',
              from: 1,
              to: 1,
              slice: { content: [{ type: 'text', text: '禁止写入' }] },
            },
          ],
        }),
      ),
    process.env.TEST_ROOM,
  )
  await c.getByText(/已变更为只读/).waitFor()
  assert.equal(await c.evaluate(() => window.draftSocket.readyState), 1)
  await b.reload()
  await b.locator('td').getByText('通过').first().waitFor()
  await version(b)
  await holdSubmit(b)
  await b.locator('td').first().click()
  await b.keyboard.insertText('同步最后一句')
  await b.waitForFunction(() => !!window.releaseSubmit)
  await b.evaluate(() => {
    window.draftSocket.addEventListener('message', (event) => {
      if (JSON.parse(event.data).type === 'drain') {
        window.paused = document.querySelector('.ProseMirror').contentEditable === 'false'
        window.releaseSubmit()
      }
    })
  })
  console.log('drain-pending')
  await a
    .getByText(/同步最后一句/)
    .first()
    .waitFor()
  await b.locator('.ProseMirror[contenteditable=true]').waitFor()
  assert.equal(await b.evaluate(() => window.paused), true)
  await b.reload()
  await version(b)
  await holdSubmit(b)
  await b.locator('td').first().click()
  await b.keyboard.insertText('仅本地')
  await b.waitForFunction(() => !!window.releaseSubmit)
  console.log('downgrade-editor')
  await new Promise((resolve) => process.stdin.once('data', resolve))
  process.stdin.pause()
  await b.evaluate(() => window.releaseSubmit())
  await b.getByText(/已变更为只读/).waitFor()
  assert.equal(await b.getByRole('toolbar', { name: '协作正文格式' }).count(), 0)
  assert.equal(await b.evaluate(() => window.draftSocket.readyState), 1)
  assert.equal(await b.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  assert.match(await b.locator('.ProseMirror').innerText(), /仅本地/)
  assert.doesNotMatch(await a.locator('.ProseMirror').innerText(), /仅本地/)
  await reloadUnsynced(b)
  await prompt.getByText(/当前只有阅读权限/).waitFor()
  assert.equal(await restore.count(), 0)
  assert.doesNotMatch(await b.locator('.ProseMirror').innerText(), /仅本地/)
  console.log('finish-room')
  await a.getByText(/协作已结束/).waitFor()
  assert.equal(await a.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  console.log(
    'Network probe passed: concurrent writes, version recovery, reload, table, viewer and non-member',
  )
} catch (err) {
  for (const ctx of browser.contexts())
    for (const page of ctx.pages())
      console.error(
        'status:',
        await page
          .locator('output')
          .textContent({ timeout: 1000 })
          .catch(() => '-'),
      )
  throw err
} finally {
  await browser.close()
  await server.close()
}

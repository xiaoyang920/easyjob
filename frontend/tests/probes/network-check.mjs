import { createServer } from 'vite'
import { chromium } from 'playwright'
import { strict as assert } from 'node:assert'
const tickets = process.env.TEST_TICKETS.split(',')
const server = await createServer({
  server: { host: '127.0.0.1', port: 3196, strictPort: true, open: false },
})
await server.listen()
const browser = await chromium.launch()
async function open(index) {
  const c = await browser.newContext()
  const page = await c.newPage()
  page.setDefaultTimeout(6000)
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
    (n) => Number(document.querySelector('output')?.textContent.match(/版本 (\d+)/)?.[1]) >= n,
    min,
  )
}
async function edit(page, text) {
  await page.locator('.ProseMirror').click()
  await page.keyboard.press('End')
  await page.keyboard.insertText(text)
}
try {
  const [a, b, c, d] = await Promise.all([0, 1, 2, 3].map(open))
  await Promise.all([version(a), version(b), version(c), d.getByText(/没有访问权限/).waitFor()])
  assert.equal(await c.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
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
  await b.evaluate(() => {
    const socket = window.draftSocket
    const send = socket.send.bind(socket)
    socket.send = (raw) => {
      if (JSON.parse(raw).type !== 'submit') return send(raw)
      window.releaseSubmit = () => send(raw)
    }
  })
  await b.locator('td').first().click()
  await b.keyboard.insertText('仅本地')
  await b.waitForFunction(() => !!window.releaseSubmit)
  console.log('downgrade-editor')
  await new Promise((resolve) => process.stdin.once('data', resolve))
  process.stdin.pause()
  await b.evaluate(() => window.releaseSubmit())
  await b.getByText(/已变更为只读/).waitFor()
  assert.equal(await b.evaluate(() => window.draftSocket.readyState), 1)
  assert.equal(await b.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  assert.match(await b.locator('.ProseMirror').innerText(), /仅本地/)
  assert.doesNotMatch(await a.locator('.ProseMirror').innerText(), /仅本地/)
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

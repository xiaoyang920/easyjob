// No intercepted routes. The browser and API clients go through Vite and the gateway.
import { strict as assert } from 'node:assert'
import { randomUUID } from 'node:crypto'
import { chromium } from 'playwright'
import { createServer, preview } from 'vite'

const port = Number(process.env.TEST_UI_PORT)
const origin = 'http://127.0.0.1:' + port
const stream = '/api/agent/chat/stream'
assert.match(process.env.VITE_API_PROXY, /^http:\/\/127\.0\.0\.1:\d+$/)
const dist = process.env.COLLAB_WEB_DIST
function serveImage(vite) {
  vite.middlewares.use('/uploads/pilot.png', (_request, response) => {
    response.setHeader('Content-Type', 'image/png')
    response.end(
      Buffer.from(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
        'base64',
      ),
    )
  })
}
const imageFixture = {
  name: 'local-image-fixture',
  configureServer: serveImage,
  configurePreviewServer: serveImage,
}
const server = dist
  ? await preview({
      plugins: [imageFixture],
      build: { outDir: dist },
      preview: { host: '127.0.0.1', port, strictPort: true, open: false },
    })
  : await createServer({
      cacheDir: process.env.TEST_CONTROL ? process.env.TEST_CONTROL + '/vite' : undefined,
      plugins: process.env.COLLAB_STRESS === 'faults' ? [imageFixture] : [],
      define: { 'import.meta.env.VITE_COLLAB_ENABLED': JSON.stringify('true') },
      server: {
        host: '127.0.0.1',
        port,
        strictPort: true,
        open: false,
        ...(process.env.TEST_CONTROL && { watch: null }),
      },
    })
if (!dist) await server.listen()
let browser

async function login(id) {
  const context = await browser.newContext({ viewport: { width: 1500, height: 920 } })
  const page = await context.newPage()
  page.setDefaultTimeout(15000)
  page.on('response', (res) => {
    if (res.status() >= 400) console.warn('HTTP', id, new URL(res.url()).pathname, res.status())
  })
  page.on('websocket', (socket) => {
    if (socket.url().endsWith('/ws/draft'))
      socket.on('socketerror', () => console.warn('Socket failure', id))
  })
  const response = await page.request.post(origin + '/api/auth/login', {
    data: { email: 'pilot-' + id + '@example.invalid', password: process.env.TEST_LOGIN },
  })
  assert.equal(response.status(), 200, 'login')
  const { data } = await response.json()
  assert.equal(String(data.userId), String(id))
  await page.addInitScript(
    ({ token, userId }) => {
      localStorage.setItem('token', token)
      localStorage.setItem('userId', String(userId))
    },
    { token: data.token, userId: id },
  )
  const send = (path, method, body) =>
    page.request.fetch(origin + path, {
      method,
      data: body,
      headers: { Authorization: 'Bearer ' + data.token },
    })
  async function api(path, method = 'GET', body) {
    const res = await send('/api/collab' + path, method, body)
    assert.equal(res.status(), 200, method + ' collaboration API')
    const result = await res.json()
    assert.equal(result.code, 200, result.message)
    return result.data
  }
  return { page, send, api }
}

async function version(page, number) {
  try {
    await page
      .locator('output[data-version="' + number + '"]')
      .first()
      .waitFor()
  } catch (error) {
    console.warn('Document state', await page.locator('output, main.access').allTextContents())
    throw error
  }
}

async function check() {
  const owner = await login(1)
  const editor = await login(2)
  const reader = await login(3)
  const outside = await login(4)
  assert.equal(await outside.api('/access'), false)
  assert.equal(await owner.api('/access'), true)
  const { session } = await owner.api('', 'POST', { articleId: 42, revisionId: 5, lockVersion: 0 })
  const path = '/' + session
  const { token } = await owner.api(path + '/sharing', 'PUT', { enabled: true })
  await reader.api(path + '/join', 'POST', { token })
  await editor.api(path + '/join', 'POST', { token })
  const members = await owner.api(path + '/members/2', 'PUT', { role: 'EDITOR' })
  assert.equal(members.find((m) => m.userId === '3').role, 'VIEWER')
  assert.equal(members.find((m) => m.userId === '2').role, 'EDITOR')
  console.log('Four login sessions, pilot access, link join and individual permissions verified')
  const pages = [owner.page, editor.page, reader.page]
  for (const page of pages) {
    await page.goto(origin + '/collab/' + session)
    await version(page, 0)
    if (page !== owner.page)
      assert.equal(await page.getByRole('button', { name: '问 AI' }).count(), 0)
  }
  assert.equal(await reader.page.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  const page = owner.page
  const { panel, response, message } = await requestSuggestion(page)
  const sse = await response
  assert.equal(sse.status(), 200, 'owner stream')
  assert.match(sse.headers()['content-type'], /text\/event-stream/)
  const input = sse.request().postDataJSON()
  assert.equal(input.editorContext.selection, '协作加粗')
  assert.equal(input.editorContext.content, '')
  assert.ok(!JSON.stringify(input).includes('仅供测试'))
  const body = await sse.text()
  for (const frame of ['__RUN_ID__:', '__EDITOR_EDITS__:', '[DONE]'])
    assert.ok(body.includes(frame), 'missing frame ' + frame)
  const apply = panel.getByRole('button', { name: '应用修改', exact: true })
  await apply.waitFor()
  for (const p of pages) {
    await version(p, 0)
    assert.equal(await p.locator('.ProseMirror strong').first().textContent(), '协作加粗')
  }
  console.log('Owner SSE returned a pending edit, all three documents unchanged')
  // Reproduce the same-session refresh that can otherwise interrupt an active draft.
  const renewed = await page.evaluate(async () => {
    const before = localStorage.getItem('token')
    const { ensureAccessToken } = await import('/src/utils/authSession.ts')
    const after = await ensureAccessToken(true)
    return !!after && after !== before
  })
  assert.ok(renewed, 'the access token must rotate while the proposal is pending')
  const retry = () => ({ message, requestId: randomUUID(), editorContext: input.editorContext })
  assert.equal((await page.request.post(origin + stream, { data: retry() })).status(), 401)
  for (const member of [reader, editor, outside]) {
    const denied = await member.send(stream, 'POST', retry())
    assert.equal(denied.status(), 409, 'non-owner must not start a run')
  }
  const first = editor.page.locator('.ProseMirror > p').first()
  await first.click()
  await editor.page.keyboard.press('Home')
  await editor.page.keyboard.insertText('协作者前缀')
  await Promise.all(pages.map((p) => version(p, 1)))
  assert.equal((await owner.send(stream, 'POST', retry())).status(), 409, 'stale snapshot')
  console.log('Anonymous, non-owner and stale requests rejected')
  await apply.click()
  for (const p of pages) {
    await version(p, 2)
    assert.equal(await p.locator('.ProseMirror strong').first().textContent(), '作者采纳')
  }
  await panel.getByRole('button', { name: '撤销本次修改' }).click()
  for (const p of pages) {
    await version(p, 3)
    assert.equal(await p.locator('.ProseMirror strong').first().textContent(), '协作加粗')
    assert.match(await p.locator('.ProseMirror').innerText(), /协作者前缀/)
  }
  console.log('All three clients converged after apply and undo')
  const sibling = await page.context().newPage()
  await sibling.goto(origin + '/api/auth/jwks')
  const fresh = await sibling.request.post(origin + '/api/auth/login', {
    data: { email: 'pilot-1@example.invalid', password: process.env.TEST_LOGIN },
  })
  assert.equal(fresh.status(), 200)
  const identity = (await fresh.json()).data
  assert.equal(identity.userId, '1')
  await sibling.evaluate((token) => localStorage.setItem('token', token), identity.token)
  // Auth revokes the prior cookie. Its WS close may arrive before the storage event.
  assert.equal((await owner.send('/api/collab/access', 'GET')).status(), 401)
  await page
    .locator('output')
    .filter({ hasText: /登录状态已变化|登录已失效/ })
    .waitFor()
  assert.equal(await page.locator('.ProseMirror').getAttribute('contenteditable'), 'false')
  console.log('New login for the same account stopped the old draft client')
}
try {
  browser = await chromium.launch()
  if (dist && !process.env.COLLAB_STRESS) {
    const { acceptance } = await import('./collab-acceptance.mjs')
    await acceptance({ login, origin, dist, requestSuggestion })
  } else if (process.env.COLLAB_STRESS) {
    const { stress } = await import('./collab-stress.mjs')
    await stress({ login, version, origin })
  } else await check()
} finally {
  await browser?.close()
  await server.close()
}

async function requestSuggestion(page) {
  await page
    .locator('.ProseMirror strong')
    .first()
    .evaluate((el) => {
      el.closest('[contenteditable]').focus()
      const range = document.createRange()
      range.selectNodeContents(el)
      getSelection().removeAllRanges()
      getSelection().addRange(range)
      document.dispatchEvent(new Event('selectionchange'))
    })
  await page.getByRole('button', { name: '引用给 AI' }).click()
  const panel = page.locator('#writing-ai-panel')
  const message = '请把选中文字改成“作者采纳”，给我一条可应用的修改建议。'
  await panel.getByRole('textbox', { name: '消息内容' }).fill(message)
  const response = page.waitForResponse((res) => new URL(res.url()).pathname === stream, {
    timeout: 45000,
  })
  await panel.getByRole('button', { name: '发送消息', exact: true }).click()
  return { panel, response, message }
}

import assert from 'node:assert/strict'
import { before, after, beforeEach, test } from 'node:test'
import { createServer } from 'node:http'
import { createRequire } from 'node:module'
import { spawn } from 'node:child_process'
import { readFile, writeFile, mkdir, mkdtemp, copyFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'

const root = fileURLToPath(new URL('../../', import.meta.url))
const require = createRequire(join(root, 'frontend/package.json'))
const { chromium } = require('playwright')
let server, context, worker, page, origin, artifacts

const html = `<!doctype html><meta charset="utf-8"><title>浏览器适配验收</title>
<style>body{font:20px sans-serif;padding:30px}button,input,textarea,.choice{font:inherit;padding:15px;margin:10px}#menu[hidden]{display:none}.choice{cursor:pointer;background:#ddd;width:200px}canvas{border:1px solid}#shadow{display:block;margin:20px}</style>
<label>姓名<input id="name" aria-label="姓名"></label>
<button id="dropdown">民族</button><div id="menu" hidden><div class="choice" id="han">汉族</div></div>
<p id="chosen">尚未选择</p><p id="input-state">尚未填写</p>
<form action="/chat" target="_blank"><input type="hidden" name="action" value=""><textarea name="question" aria-label="问题"></textarea><button id="send">发送</button></form>
<button id="disabled" disabled>不可点击</button>
<button type="button" id="icon-only"><svg width="10" height="10"><path d="M0 5 L10 5"/></svg></button>
<div id="shadow"></div><canvas width="150" height="60"></canvas>
<script>
document.querySelector('#dropdown').onclick=()=>{document.querySelector('#menu').hidden=!document.querySelector('#menu').hidden};
document.querySelector('#han').onclick=()=>{document.querySelector('#chosen').textContent='已选择汉族';document.querySelector('#menu').hidden=true};
document.querySelector('#name').oninput=e=>document.querySelector('#input-state').textContent='已填写'+e.target.value;
document.querySelector('textarea').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();window.open('/chat','_blank')}};
document.querySelector('canvas').onclick=e=>{const r=e.target.getBoundingClientRect();
if(e.clientX>r.x&&e.clientX<r.right&&e.clientY>r.y&&e.clientY<r.bottom)document.querySelector('#chosen').textContent='画布已点击'};
const shadow=document.querySelector('#shadow').attachShadow({mode:'open'});
shadow.innerHTML='<style>input,button{font:20px sans-serif;padding:12px}</style><input aria-label="影子输入"><span id="shadow-label" hidden>影子按钮</span><button aria-labelledby="shadow-label">✓</button><p>等待操作</p>';
shadow.querySelector('input').oninput=e=>shadow.querySelector('p').textContent=e.target.value;
shadow.querySelector('button').onclick=()=>shadow.querySelector('p').textContent='影子按钮已点击';
</script>`

before(async () => {
  await mkdir(join(root, 'temp'), { recursive: true })
  artifacts = await mkdtemp(join(root, 'temp/browser-acceptance-'))
  const extension = join(artifacts, 'extension')
  await mkdir(extension)
  for (const file of ['worker.js', 'page-actions.js', 'options.js', 'options.html']) {
    await copyFile(join(root, 'browser-extension', file), join(extension, file))
  }
  const manifest = JSON.parse(await readFile(join(root, 'browser-extension/manifest.json'), 'utf8'))
  // Isolated test profile only: pregrant capture permission, without touching
  // the user's extension/profile or the production authorization manifest.
  manifest.host_permissions = ['<all_urls>']
  await writeFile(join(extension, 'manifest.json'), JSON.stringify(manifest))
  server = createServer(async (req, res) => {
    if (req.url === '/other-origin') {
      res.writeHead(302, { Location: `http://localhost:${server.address().port}/chat` })
      res.end()
      return
    }
    if (req.url === '/slow-task') await sleep(850)
    res.setHeader('Content-Type', 'text/html; charset=utf-8')
    res.end(req.url.startsWith('/chat') ? '<title>对话页</title><main>问题已收到</main>' : html)
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  origin = `http://127.0.0.1:${server.address().port}`
  context = await chromium.launchPersistentContext(join(artifacts, 'profile'), {
    channel: 'chromium', headless: true, viewport: { width: 1200, height: 1100 },
    args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`],
  })
  worker = context.serviceWorkers()[0] || await context.waitForEvent('serviceworker')
  await worker.evaluate(() => chrome.storage.local.set({ visionEnabled: true }))
})

beforeEach(async () => {
  for (const old of context.pages()) await old.close()
  page = await context.newPage()
  await page.goto(origin)
  await worker.evaluate(async origin => {
    const tab = (await chrome.tabs.query({})).find(tab => tab.url === origin + '/')
    active = { site: 'https://easyjob.test', tabId: tab.id, origin, documentId: null,
      shot: null, controlId: crypto.randomUUID(), ready: false, expires: Date.now() + 60000,
      tabs: new Map(), navigationOrigins: new Map([[tab.id, origin]]) }
  }, origin)
})

after(async () => {
  await context?.close()
  if (server) await new Promise(resolve => server.close(resolve))
})

async function action(value) {
  return worker.evaluate(action => operate(active, {
    action, runId: active.runId, deadlineMs: Date.now() + Math.max(8000, (action.durationMs || 0) + 4000),
  }), value)
}
async function point(selector) {
  const box = await page.locator(selector).boundingBox()
  assert.ok(box)
  const view = page.viewportSize()
  return { x: (box.x + box.width / 2) / view.width, y: (box.y + box.height / 2) / view.height }
}
async function visual(selector) {
  const shot = await action({ kind: 'capture' })
  assert.equal(shot.status, 'ok')
  assert.match(shot.image, /^data:image\/jpeg;base64,/)
  return action({ kind: 'click_at', shotId: shot.shotId, ...await point(selector) })
}

test('new tab cannot be observed or selected after redirect to another origin', async () => {
  const result = await action({ kind: 'open', url: origin + '/other-origin' })
  assert.equal(result.status, 'denied')
  const observed = await action({ kind: 'observe' })
  assert.equal(observed.status, 'ok')
  const tabs = await action({ kind: 'tabs' })
  assert.equal(tabs.snapshot.tabs.some(tab => tab.origin.startsWith('http://localhost:')), false)
  assert.equal(tabs.snapshot.tabs.find(tab => tab.selected).id, observed.snapshot.tabId)

  await worker.evaluate(() => {
    active.runId = 'navigation-check'
    return receive(active, JSON.stringify({ type: 'run_finished', runId: active.runId }))
  })
  const fresh = await action({ kind: 'tabs' })
  assert.equal(fresh.snapshot.tabs.some(tab => tab.origin.startsWith('http://localhost:')), true)
})

test('background open, switch, screenshot and click preserve the user tab and input focus', async () => {
  const userPage = page
  const userField = userPage.locator('#name')
  await userPage.bringToFront()
  await userField.focus()
  await userField.evaluate(input => {
    window.focusLosses = 0
    window.addEventListener('blur', () => window.focusLosses++)
    input.addEventListener('blur', () => window.focusLosses++)
  })
  await worker.evaluate(() => { active.ready = true })
  const openedPage = context.waitForEvent('page')
  const opened = await action({ kind: 'open', url: origin + '/?task=background' })
  assert.equal(opened.status, 'ok')
  page = await openedPage
  await action({ kind: 'tabs' })
  assert.equal((await action({ kind: 'switch', tabId: opened.snapshot.tabId })).status, 'ok')
  const [clicked] = await Promise.all([visual('canvas'), userPage.keyboard.type('持续输入', { delay: 90 })])
  assert.equal(clicked.status, 'ok')
  assert.match(clicked.snapshot.text, /画布已点击/)
  assert.equal(await userField.inputValue(), '持续输入')
  assert.equal(await userPage.evaluate(() => window.focusLosses), 0)
  assert.equal((await worker.evaluate(() => chrome.tabs.query({ active: true })))[0].url, origin + '/')
  assert.equal(await userPage.locator('[data-easyjob-ai-cursor]').count(), 0)
  assert.equal(await page.locator('[data-easyjob-ai-cursor]').count(), 1)
})

test('scoped tasks reuse their own tab, preserve user focus and require authorization after a redirect', async () => {
  const permission = await page.evaluate(extensionId => new Promise(resolve => {
    chrome.runtime.sendMessage(extensionId, { type: 'easyjob-browser-permission' }, resolve)
  }), new URL(worker.url()).hostname)
  assert.equal(permission.accepted, true)
  const userField = page.locator('#name')
  await page.bringToFront()
  await userField.focus()
  const userTab = await worker.evaluate(() => active.tabId)
  await worker.evaluate(() => {
    active.scoped = true
    active.allowedOrigins = new Set()
    active.targets = new Map()
    active.navigationOrigins.clear()
    active.tabId = null
  })
  assert.equal((await action({ kind: 'open', url: origin })).status, 'denied')
  const opened = context.waitForEvent('page')
  assert.equal((await action({ kind: 'grant_target', origin, url: origin + '/slow-task' })).status, 'ok')
  const firstObservation = action({ kind: 'observe' })
  const task = await opened
  await page.keyboard.type('用户继续输入')
  assert.equal(await userField.inputValue(), '用户继续输入')
  const observed = await firstObservation
  assert.equal(observed.status, 'ok')
  assert.equal(observed.snapshot.path, '/slow-task')
  const tabs = await action({ kind: 'tabs' })
  assert.equal(tabs.snapshot.tabs.some(tab => tab.id === userTab), false)
  assert.equal(tabs.snapshot.tabs.length, 1)
  const taskTabId = tabs.snapshot.tabs[0].id
  assert.equal((await action({ kind: 'switch', tabId: userTab })).status, 'denied')
  assert.equal((await action({ kind: 'grant_target', origin, url: origin })).status, 'ok')
  assert.equal(await worker.evaluate(() => active.tabId), taskTabId)

  await task.goto(origin + '/other-origin')
  const targetOrigin = origin.replace('127.0.0.1', 'localhost')
  assert.deepEqual(await action({ kind: 'observe' }), { status: 'origin_confirmation', targetOrigin })
  assert.equal((await action({ kind: 'tabs' })).snapshot.tabs.length, 0)
  assert.equal((await action({ kind: 'grant_target', origin: targetOrigin, url: targetOrigin })).status, 'ok')
  assert.equal(await worker.evaluate(() => active.tabId), taskTabId)
  assert.match((await action({ kind: 'observe' })).snapshot.text, /问题已收到/)
  assert.equal((await worker.evaluate(() => chrome.tabs.query({ active: true })))[0].id, userTab)
})

test('a scoped grant reuses a task tab only when its current URL matches the requested page', async () => {
  await worker.evaluate(() => {
    active.scoped = true
    active.allowedOrigins = new Set()
    active.targets = new Map()
    active.navigationOrigins.clear()
    active.tabId = null
  })
  const url = origin + '/guide?page=2#details'
  const grant = () => action({ kind: 'grant_target', origin, url })
  assert.equal((await grant()).status, 'ok')
  const original = await action({ kind: 'observe' })
  assert.equal(original.status, 'ok')
  const task = context.pages().find(tab => tab.url() === url)
  assert.ok(task)

  await task.goto(origin + '/guide?page=3#details')
  assert.equal((await grant()).status, 'ok')
  const reopened = await action({ kind: 'observe' })
  assert.equal(reopened.status, 'ok')
  assert.notEqual(reopened.snapshot.tabId, original.snapshot.tabId)
  assert.equal(task.url(), origin + '/guide?page=3#details')
  const urls = await worker.evaluate(async () => ({
    task: (await chrome.tabs.get(active.tabId)).url,
    foreground: (await chrome.tabs.query({ active: true }))[0].url,
  }))
  assert.deepEqual(urls, { task: url, foreground: page.url() })

  assert.equal((await grant()).status, 'ok')
  assert.equal(await worker.evaluate(() => active.tabId), reopened.snapshot.tabId)
})

test('a scoped grant adopts an existing background tab with the approved URL', async () => {
  const url = origin + '/chat?topic=approved'
  const existing = await context.newPage()
  await existing.goto(url)
  const unrelated = await context.newPage()
  await unrelated.goto(origin + '/chat?topic=unrelated')
  await page.bringToFront()
  const existingId = await worker.evaluate(async ({ url, origin }) => {
    const tabs = await chrome.tabs.query({})
    const current = tabs.find(tab => tab.url === origin + '/')
    active.scoped = true
    active.windowId = current.windowId
    active.allowedOrigins = new Set()
    active.targets = new Map()
    active.navigationOrigins.clear()
    active.tabId = null
    return tabs.find(tab => tab.url === url).id
  }, { url, origin })

  const before = context.pages().length
  assert.equal((await action({ kind: 'grant_target', origin, url })).status, 'ok')
  const observed = await action({ kind: 'observe' })
  assert.equal(observed.status, 'ok')
  assert.equal(observed.snapshot.tabId, existingId)
  assert.deepEqual((await action({ kind: 'tabs' })).snapshot.tabs.map(tab => tab.id), [existingId])
  assert.equal(context.pages().length, before)
  const [foreground] = await worker.evaluate(() => chrome.tabs.query({ active: true }))
  assert.equal(foreground.url, page.url())
})

test('trusted interaction on the task page hands control to the user and invalidates the screenshot', async () => {
  const shot = await action({ kind: 'capture' })
  assert.equal(shot.status, 'ok')
  await page.locator('#name').click()
  const result = await action({ kind: 'click_at', shotId: shot.shotId, ...await point('#dropdown') })
  assert.equal(result.status, 'user_takeover')
  assert.equal(await page.locator('#menu').isVisible(), false)
})

test('same run resumes once after takeover during submit and preserves a manually edited field', async () => {
  const runId = '06e36086-3074-4112-b09f-984a434a3b3f'
  await worker.evaluate(runId => {
    active.runId = runId
    active.browserResume = true
    active.pauseEvents = true
    active.receipts = new Map()
    globalThis.testFrames = []
    active.socket = { readyState: WebSocket.OPEN, send: raw => testFrames.push(JSON.parse(raw)), close() {} }
  }, runId)
  await page.locator('form').evaluate(form => {
    window.submissions = 0
    form.addEventListener('submit', event => { event.preventDefault(); window.submissions++ })
  })
  const { snapshot } = await action({ kind: 'observe' })
  const submit = snapshot.buttons.find(button => button.label === '发送')
  const actionId = 'S'.repeat(43)
  const click = worker.evaluate(({ snapshotId, elementId, actionId }) => receive(active, JSON.stringify({
    type: 'action', runId: active.runId, actionId, deadlineMs: Date.now() + 8000,
    action: { kind: 'press', snapshotId, elementId },
  })), { snapshotId: snapshot.id, elementId: submit.id, actionId })
  await page.waitForFunction(() => window.submissions === 1)
  await page.locator('#name').click()
  await page.locator('#name').pressSequentially('Edited')
  await click
  const frames = await worker.evaluate(() => testFrames)
  const takeover = frames.find(frame => frame.type === 'user_takeover')
  const receipt = frames.find(frame => frame.actionId === actionId)
  assert.equal(takeover.runId, runId)
  assert.equal(receipt.status, 'user_takeover')
  assert.equal(receipt.effectUnknown, true)
  assert.equal(receipt.pauseId, takeover.pauseId)
  const previousControl = await worker.evaluate(() => active.controlId)
  // React/Vue may replace the original DOM node during an edit.
  await page.locator('#name').evaluate(node => node.replaceWith(node.cloneNode(true)))
  assert.equal((await action({ kind: 'resume', pauseId: takeover.pauseId })).status, 'ok')
  assert.equal((await action({ kind: 'resume', pauseId: takeover.pauseId })).status, 'denied')
  assert.notEqual(await worker.evaluate(() => active.controlId), previousControl)
  assert.equal(await worker.evaluate(() => active.runId), runId)
  const fresh = (await action({ kind: 'observe' })).snapshot
  const edited = fresh.fields.find(field => field.label === '姓名')
  assert.equal(edited.userEdited, true)
  assert.equal((await action({ kind: 'fill', snapshotId: fresh.id,
    fields: [{ elementId: edited.id, text: 'Overwrite' }] })).status, 'user_edited_field')
  const latest = (await action({ kind: 'observe' })).snapshot
  const sendAgain = latest.buttons.find(button => button.label === '发送')
  const cursor = page.locator('[data-easyjob-ai-cursor]')
  assert.equal((await action({ kind: 'press', snapshotId: latest.id, elementId: sendAgain.id })).status, 'submission_unconfirmed')
  assert.equal(await cursor.count(), 0)
  assert.equal((await visual('#send')).status, 'submission_unconfirmed')
  assert.equal(await cursor.count(), 0)
  assert.equal((await visual('#name')).status, 'user_edited_field')
  assert.equal(await cursor.count(), 0)
  const otherField = latest.fields.find(field => field.label === '问题')
  assert.equal((await action({ kind: 'fill', snapshotId: latest.id,
    fields: [{ elementId: otherField.id, text: 'Keep working' }] })).status, 'ok')
  assert.equal(await page.locator('textarea').inputValue(), 'Keep working')
  assert.equal(await page.evaluate(() => window.submissions), 1)
  assert.equal(await page.locator('#name').inputValue(), 'Edited')
})

test('looking and scrolling do not take over, and the fill cursor stays until this run finishes', async () => {
  const { snapshot } = await action({ kind: 'observe' })
  const field = snapshot.fields.find(item => item.label === '姓名')
  await page.mouse.wheel(0, 40)
  const filled = await action({ kind: 'fill', snapshotId: snapshot.id,
    fields: [{ elementId: field.id, text: '测试名称' }] })
  assert.equal(filled.status, 'ok')
  const cursor = page.locator('[data-easyjob-ai-cursor]')
  assert.equal(await cursor.count(), 1)
  await sleep(1350)
  assert.equal(await cursor.count(), 1)
  const controlId = await worker.evaluate(() => active.controlId)
  await worker.evaluate(() => {
    active.runId = 'run-2'
    return receive(active, JSON.stringify({ type: 'run_finished', runId: 'run-1' }))
  })
  assert.equal(await cursor.count(), 1)
  assert.equal(await worker.evaluate(() => active.controlId), controlId)
  await worker.evaluate(() => receive(active, JSON.stringify({ type: 'run_finished', runId: 'run-2' })))
  await cursor.waitFor({ state: 'detached' })
  assert.notEqual(await worker.evaluate(() => active.controlId), controlId)
})

test('a DOM press reports the cursor tip coordinates even when the page root is transformed', async () => {
  await page.locator('#dropdown').evaluate(button => {
    document.documentElement.style.cssText = 'transform:translate(76px,42px) scale(.8);transform-origin:0 0;zoom:1.25'
    button.addEventListener('click', event => {
      window.easyJobClick = { x: event.clientX, y: event.clientY }
    })
  })
  const { snapshot } = await action({ kind: 'observe' })
  const button = snapshot.buttons.find(item => item.label === '民族')
  const result = await action({ kind: 'press', snapshotId: snapshot.id, elementId: button.id })
  assert.equal(result.status, 'ok')
  assert.equal(await page.locator('#menu').isVisible(), true)
  const { tip, click, target } = await page.locator('#dropdown').evaluate(button => {
    const cursor = document.querySelector('[data-easyjob-ai-cursor]').getBoundingClientRect()
    const rect = button.getBoundingClientRect()
    return { tip: { x: cursor.x, y: cursor.y }, click: window.easyJobClick,
      target: { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 } }
  })
  for (const axis of ['x', 'y']) {
    assert.ok(Math.abs(click[axis] - target[axis]) < 1, 'click should use the verified point on the target')
    assert.ok(Math.abs(tip[axis] - click[axis]) < 1, 'cursor tip should use the same viewport point as the click')
  }
  await page.evaluate(() => { document.body.style.minHeight = '3000px'; window.scrollBy(0, 300) })
  await page.locator('[data-easyjob-ai-cursor]').waitFor({ state: 'detached' })
})

test('visual click and cursor use the visible screenshot bounds under pinch zoom', async () => {
  const cdp = await context.newCDPSession(page)
  try {
    await page.locator('canvas').evaluate(canvas => {
      canvas.style.cssText = 'position:fixed;left:180px;top:120px'
      canvas.addEventListener('click', event => { window.easyJobClick = { x: event.clientX, y: event.clientY } })
    })
    await cdp.send('Emulation.setPageScaleFactor', { pageScaleFactor: 2 })
    const shot = await action({ kind: 'capture' })
    assert.equal(shot.status, 'ok')
    const { point: center, rect } = await page.locator('canvas').evaluate(canvas => {
      const rect = canvas.getBoundingClientRect()
      const view = visualViewport
      return { point: { x: (rect.x + rect.width / 2 - view.offsetLeft) / view.width,
        y: (rect.y + rect.height / 2 - view.offsetTop) / view.height }, rect: rect.toJSON() }
    })
    const result = await action({ kind: 'click_at', shotId: shot.shotId, ...center })
    assert.equal(result.status, 'ok')
    assert.match(result.snapshot.text, /画布已点击/)
    const { click, tip } = await page.evaluate(() => {
      const box = document.querySelector('[data-easyjob-ai-cursor]').getBoundingClientRect()
      return { click: window.easyJobClick, tip: { x: box.x, y: box.y } }
    })
    assert.ok(Math.abs(click.x - (rect.x + rect.width / 2)) < 1)
    assert.ok(Math.abs(click.y - (rect.y + rect.height / 2)) < 1)
    assert.ok(Math.abs(tip.x - click.x) < 1 && Math.abs(tip.y - click.y) < 1)
  } finally {
    await cdp.detach()
  }
})

test('the next observation follows a late site popup after a regular button returns', async () => {
  await page.locator('#dropdown').evaluate(button => {
    button.onclick = () => { setTimeout(() => window.open('/chat', '_blank'), 1200) }
  })
  const { snapshot } = await action({ kind: 'observe' })
  const button = snapshot.buttons.find(button => button.label === '民族')
  const clicked = await action({ kind: 'press', snapshotId: snapshot.id, elementId: button.id })
  assert.equal(clicked.status, 'ok')
  assert.equal(clicked.snapshot.tabId, snapshot.tabId)
  const opened = await action({ kind: 'wait', durationMs: 2000 })
  assert.equal(opened.status, 'opened_tab')
  assert.match(opened.snapshot.text, /问题已收到/)
})

test('a late popup restores the tab it displaced without waiting for another action', async () => {
  const userPage = page
  const created = context.waitForEvent('page')
  const task = await action({ kind: 'open', url: origin + '/?task=delayed-popup' })
  page = await created
  await userPage.bringToFront()
  const other = await context.newPage()
  await other.goto(origin + '/?user=other')
  await userPage.bringToFront()
  await page.locator('#dropdown').evaluate(button => {
    button.onclick = () => { setTimeout(() => window.open('/chat', '_blank'), 1100) }
  })
  const button = task.snapshot.buttons.find(item => item.label === '民族')
  await worker.evaluate(() => {
    globalThis.popupActivations = []
    globalThis.trackPopupActivation = ({ tabId }) => popupActivations.push(tabId)
    chrome.tabs.onActivated.addListener(trackPopupActivation)
  })
  const clicked = await action({ kind: 'press', snapshotId: task.snapshot.id, elementId: button.id })
  assert.equal(clicked.status, 'ok')
  await other.bringToFront()
  const popup = await context.waitForEvent('page')
  await popup.waitForURL(origin + '/chat')
  const { otherId, popupId } = await worker.evaluate(async ({ otherUrl, popupUrl }) => {
    const tabs = await chrome.tabs.query({})
    return { otherId: tabs.find(tab => tab.url === otherUrl)?.id, popupId: tabs.find(tab => tab.url === popupUrl)?.id }
  }, { otherUrl: other.url(), popupUrl: popup.url() })
  let activations
  for (let attempt = 0; attempt < 15; attempt += 1) {
    activations = await worker.evaluate(() => popupActivations.slice())
    if (activations.indexOf(popupId) >= 0 && activations.at(-1) === otherId) break
    await sleep(35)
  }
  await worker.evaluate(() => chrome.tabs.onActivated.removeListener(trackPopupActivation))
  assert.ok(popupId)
  assert.deepEqual(activations.slice(activations.indexOf(popupId)), [popupId, otherId])
  assert.equal((await worker.evaluate(() => chrome.tabs.query({ active: true })))[0].url, other.url())
  assert.equal((await action({ kind: 'observe' })).status, 'opened_tab')
})

test('keyboard Enter sends from an observed input and follows its new tab', async () => {
  const observed = await action({ kind: 'observe' })
  assert.ok(observed.snapshot.buttons.some(button => button.label === '未命名图标按钮'))
  const field = observed.snapshot.fields.find(field => field.label === '问题')
  const filled = await action({ kind: 'fill', snapshotId: observed.snapshot.id,
    fields: [{ elementId: field.id, text: '杭州最近天气' }] })
  const denied = await action({ kind: 'keypress', snapshotId: filled.snapshot.id, elementId: field.id, key: 'F12' })
  assert.equal(denied.status, 'denied')
  const stale = await action({ kind: 'keypress', snapshotId: 'old', elementId: field.id, key: 'Enter' })
  assert.equal(stale.status, 'stale_snapshot')
  await page.locator('form').evaluate(form => { form.setAttribute('action', 'https://outside.example.test/') })
  const crossOrigin = await action({ kind: 'observe' })
  const blocked = await action({ kind: 'keypress', snapshotId: crossOrigin.snapshot.id, elementId: field.id, key: 'Enter' })
  assert.equal(blocked.status, 'denied')
  await page.locator('form').evaluate(form => { form.setAttribute('action', '/chat') })
  const current = await action({ kind: 'observe' })
  const sent = await action({ kind: 'keypress', snapshotId: current.snapshot.id, elementId: field.id, key: 'Enter' })
  assert.equal(sent.status, 'opened_tab')
  assert.match(sent.snapshot.text, /问题已收到/)
})

test('visual fallback selects a custom option absent from DOM button inventory', async () => {
  const observed = await action({ kind: 'observe' })
  const button = observed.snapshot.buttons.find(button => button.label === '民族')
  const opened = await action({ kind: 'press', snapshotId: observed.snapshot.id, elementId: button.id })
  assert.equal(opened.status, 'ok')
  assert.equal(opened.snapshot.buttons.some(button => button.label === '汉族'), false)
  const selected = await visual('#han')
  assert.equal(selected.status, 'ok')
  assert.match(selected.snapshot.text, /已选择汉族/)
  assert.equal(await page.locator('#menu').isVisible(), false)
})

test('visual submit follows target=_blank and reads back the new tab', async () => {
  const observed = await action({ kind: 'observe' })
  const field = observed.snapshot.fields.find(field => field.label === '问题')
  const filled = await action({ kind: 'fill', snapshotId: observed.snapshot.id,
    fields: [{ elementId: field.id, text: '测试问题' }] })
  assert.equal(filled.status, 'ok')
  const sent = await visual('#send')
  assert.equal(sent.status, 'opened_tab')
  assert.match(sent.snapshot.text, /问题已收到/)
  const tab = context.pages().find(tab => tab.url().includes('/chat?'))
  assert.equal(new URL(tab.url()).searchParams.get('question'), '测试问题')
  assert.notEqual(sent.snapshot.tabId, observed.snapshot.tabId)
})

test('open shadow DOM controls can be filled and visually clicked', async () => {
  const observed = await action({ kind: 'observe' })
  const field = observed.snapshot.fields.find(field => field.label === '影子输入')
  assert.ok(field)
  assert.ok(observed.snapshot.buttons.some(button => button.label === '影子按钮'))
  const filled = await action({ kind: 'fill', snapshotId: observed.snapshot.id,
    fields: [{ elementId: field.id, text: '框架状态已更新' }] })
  assert.equal(filled.status, 'ok')
  assert.equal(await page.locator('#shadow p').textContent(), '框架状态已更新')
  const clicked = await visual('#shadow button')
  assert.equal(clicked.status, 'ok')
  assert.equal(await page.locator('#shadow p').textContent(), '影子按钮已点击')
  assert.match(clicked.snapshot.text, /影子按钮已点击/)
})

test('a changed target invalidates the screenshot and never clicks its replacement', async () => {
  const shot = await action({ kind: 'capture' })
  assert.equal(shot.status, 'ok')
  const coordinate = await point('#dropdown')
  await page.locator('#dropdown').evaluate(node => { node.textContent = '替换后的危险操作' })
  const result = await action({ kind: 'click_at', shotId: shot.shotId, ...coordinate })
  assert.equal(result.status, 'stale_snapshot')
  assert.equal(await page.locator('#menu').isVisible(), false)
})

test('hidden frames and an unrelated text update do not invalidate a visual click', async () => {
  await page.evaluate(() => {
    const frame = document.createElement('iframe')
    frame.style.cssText = 'width:0;height:0;border:0;position:absolute'
    document.body.append(frame)
  })
  const shot = await action({ kind: 'capture' })
  assert.equal(shot.status, 'ok')
  await page.locator('#input-state').evaluate(node => { node.textContent = '其他区域已更新' })
  await page.evaluate(() => document.body.classList.add('unrelated-toast-open'))
  assert.equal((await action({ kind: 'click_at', shotId: shot.shotId, ...await point('#dropdown') })).status, 'ok')
  assert.equal(await page.locator('#menu').isVisible(), true)
  await page.locator('iframe').evaluate(node => { node.style.cssText = 'width:100px;height:100px;position:fixed;inset:0' })
  assert.equal((await action({ kind: 'capture' })).status, 'sensitive_viewport')
})

test('observes editor and portal text, scrolls within the main panel and waits for visible feedback', async () => {
  await page.evaluate(() => {
    document.body.innerHTML = `<main style="height:900px;overflow:auto"><div style="height:1500px">
      <div contenteditable aria-label="聊天输入" style="min-height:30px"></div>
      <p id="feedback" style="margin-top:1000px">等待结果</p></div></main>
      <div role="dialog" style="position:fixed;right:0;top:0">正文在外层的弹窗</div>`
  })
  const observed = await action({ kind: 'observe' })
  assert.match(observed.snapshot.text, /正文在外层的弹窗/)
  assert.ok(observed.snapshot.scroll.remaining > 0)
  const editor = observed.snapshot.fields.find(field => field.label === '聊天输入')
  assert.equal(editor.type, 'contenteditable')
  const filled = await action({ kind: 'fill', snapshotId: observed.snapshot.id,
    fields: [{ elementId: editor.id, text: '测试聊天内容' }] })
  assert.equal(filled.status, 'ok')
  assert.equal(await page.locator('[contenteditable]').textContent(), '测试聊天内容')
  assert.doesNotMatch(filled.snapshot.text, /测试聊天内容/)
  const scrolled = await action({ kind: 'scroll', dy: 700 })
  assert.equal(scrolled.status, 'ok')
  assert.match(scrolled.snapshot.text, /等待结果/)
  assert.ok(scrolled.snapshot.scroll.top > 0)
  assert.ok(scrolled.snapshot.scroll.remaining < observed.snapshot.scroll.remaining)
  assert.equal(await page.evaluate(() => window.scrollY), 0)
  assert.equal((await action({ kind: 'wait', durationMs: 100 })).status, 'invalid_wait_duration')
  assert.equal((await action({ kind: 'wait', durationMs: 10001 })).status, 'invalid_wait_duration')
  assert.equal((await action({ kind: 'wait', durationMs: 250 })).status, 'wait_unchanged')
  await page.locator('#feedback').evaluate(node => {
    setTimeout(() => { node.textContent = '已收到回复' }, 450)
  })
  const updated = await action({ kind: 'wait', durationMs: 1600 })
  assert.equal(updated.status, 'wait_settled')
  assert.match(updated.snapshot.text, /已收到回复/)
  await page.locator('#feedback').evaluate(node => {
    const chunks = ['第一段', '第一段，第二段', '第一段，第二段，完整结论']
    chunks.forEach((text, index) => setTimeout(() => { node.textContent = text }, 150 + index * 250))
  })
  const streamed = await action({ kind: 'wait', durationMs: 3000 })
  assert.equal(streamed.status, 'wait_settled')
  assert.match(streamed.snapshot.text, /第一段，第二段，完整结论/)
  await page.locator('#feedback').evaluate(node => {
    for (let i = 1; i <= 8; i++) {
      setTimeout(() => { node.textContent = `持续生成中 ${i}` }, i * 150)
    }
  })
  const stillStreaming = await action({ kind: 'wait', durationMs: 900 })
  assert.equal(stillStreaming.status, 'wait_changed')
  assert.match(stillStreaming.snapshot.text, /持续生成中/)
})

test('follows a same-origin pagination link and excludes links with sensitive query parameters', async () => {
  await page.evaluate(() => {
    document.body.insertAdjacentHTML('afterbegin', '<a href="/chat?page=2">第二页</a> <a href="/chat?token=private">敏感链接</a>')
  })
  const observed = await action({ kind: 'observe' })
  assert.equal(observed.snapshot.links.some(link => link.label === '敏感链接'), false)
  const next = observed.snapshot.links.find(link => link.label === '第二页')
  const opened = await action({ kind: 'click', snapshotId: observed.snapshot.id, elementId: next.id })
  assert.equal(opened.status, 'ok')
  assert.equal(new URL(page.url()).search, '?page=2')
})

test('opens an observed blank-target link in the background and preserves its source', async () => {
  await page.evaluate(() => document.body.insertAdjacentHTML('afterbegin',
    '<a target="_blank" href="/chat?page=3">在新标签页打开</a>'))
  const { snapshot } = await action({ kind: 'observe' })
  const link = snapshot.links.find(item => item.label === '在新标签页打开')
  const opened = await action({ kind: 'click', snapshotId: snapshot.id, elementId: link.id })
  assert.equal(opened.status, 'opened_tab')
  assert.notEqual(opened.snapshot.tabId, snapshot.tabId)
  assert.equal(page.url(), origin + '/')
  assert.equal((await worker.evaluate(() => chrome.tabs.query({ active: true })))[0].url, page.url())
})

test('an oversized screenshot is retried at lower JPEG quality', async () => {
  await worker.evaluate(() => {
    globalThis.originalScreenshot = chrome.debugger.sendCommand
    globalThis.captureQualities = []
    chrome.debugger.sendCommand = (target, method, params) => {
      captureQualities.push(params.quality)
      return captureQualities.length === 1 ? Promise.resolve({ data: 'A'.repeat(790001) }) :
        originalScreenshot(target, method, params)
    }
  })
  try {
    assert.equal((await action({ kind: 'capture' })).status, 'ok')
    assert.deepEqual(await worker.evaluate(() => captureQualities), [60, 35])
  } finally {
    await worker.evaluate(() => { chrome.debugger.sendCommand = originalScreenshot })
    await action({ kind: 'discard_capture' })
  }
})
test('disabled controls are not activated and screenshot handles are single use', async () => {
  const shot = await action({ kind: 'capture' })
  const result = await action({ kind: 'click_at', shotId: shot.shotId, ...await point('#disabled') })
  assert.equal(result.status, 'denied')
  const repeat = await action({ kind: 'click_at', shotId: shot.shotId, ...await point('#dropdown') })
  assert.equal(repeat.status, 'stale_snapshot')
})

test('a stuck screenshot releases the debugger and leaves DOM actions available', async () => {
  await worker.evaluate(() => {
    globalThis.originalScreenshot = chrome.debugger.sendCommand
    chrome.debugger.sendCommand = () => new Promise(() => {})
  })
  try {
    const result = await worker.evaluate(() =>
      operate(active, { action: { kind: 'capture' }, deadlineMs: Date.now() + 1600 }))
    assert.equal(result.status, 'capture_unavailable')
    assert.equal(await worker.evaluate(() => active.captureTarget), null)
  } finally {
    await worker.evaluate(() => { chrome.debugger.sendCommand = originalScreenshot })
  }
  assert.equal((await action({ kind: 'observe' })).status, 'ok')
})

test('sensitive fields block screenshots even inside open shadow DOM', async () => {
  await page.locator('#shadow input').evaluate(node => { node.type = 'password' })
  assert.equal((await action({ kind: 'capture' })).status, 'sensitive_viewport')
})

test('canvas clicks still work and return an updated observation', async () => {
  const clicked = await visual('canvas')
  assert.equal(clicked.status, 'ok')
  assert.match(clicked.snapshot.text, /画布已点击/)
})

test('ordinary page screenshot is available for a real visual-model smoke test', async () => {
  const shot = await action({ kind: 'capture' })
  assert.equal(shot.status, 'ok')
  const target = await point('#dropdown')
  await writeFile(join(root, 'temp/browser-vision-fixture.json'), JSON.stringify({
    image: shot.image, target, width: 1200, height: 1100,
  }))
})

test('clears the EasyJob AI tab group across child tabs and disconnects', async () => {
  await page.evaluate(() => document.body.insertAdjacentHTML('afterbegin',
    '<a target="_blank" href="/chat?page=4">新标签页</a>'))
  await worker.evaluate(async () => {
    active.ready = true
    active.socket = { close() {} }
    refreshControlIndicator()
    await indicatorUpdate
  })
  const beforeGroups = await worker.evaluate(() => chrome.tabGroups.query({ title: CONTROL_GROUP_TITLE, color: 'purple' }))
  assert.equal(beforeGroups.length, 1)

  const { snapshot } = await action({ kind: 'observe' })
  const link = snapshot.links.find(item => item.label === '新标签页')
  const opened = await action({ kind: 'click', snapshotId: snapshot.id, elementId: link.id })
  assert.equal(opened.status, 'opened_tab')
  await worker.evaluate(() => indicatorUpdate)

  const afterSwitch = await worker.evaluate(async () => {
    const groups = await chrome.tabGroups.query({ title: CONTROL_GROUP_TITLE, color: 'purple' })
    const members = groups.length ? await chrome.tabs.query({ groupId: groups[0].id }) : []
    return { groupCount: groups.length, memberIds: members.map(tab => tab.id), activeTabId: active.tabId }
  })
  assert.equal(afterSwitch.groupCount, 1)
  assert.deepEqual(new Set(afterSwitch.memberIds), new Set([snapshot.tabId, afterSwitch.activeTabId]))

  await worker.evaluate(async () => {
    stop(active)
    await indicatorUpdate
  })
  const afterStop = await worker.evaluate(() => chrome.tabGroups.query({ title: CONTROL_GROUP_TITLE, color: 'purple' }))
  assert.equal(afterStop.length, 0)
})

test('detects rich chat editors without aria-label, fills controlled editors, and refreshes stale fill snapshots', async () => {
  await page.evaluate(() => {
    document.body.innerHTML = `<main>
      <div class="chat-box">
        <div id="child-ph" contenteditable="true" style="min-height:40px;width:320px"><p data-placeholder="发消息或创建任务..."></p></div>
      </div>
      <div class="sibling-box">
        <div id="sibling-ph" contenteditable="true" style="min-height:40px;width:320px"></div>
        <div class="editor-placeholder">输入工作指令</div>
      </div>
      <div id="bare-editor" contenteditable="true" style="min-height:40px;width:320px"></div>
      <div id="tiny-trap" contenteditable="true" style="width:1px;height:1px;overflow:hidden"></div>
    </main>`
    const controlled = document.querySelector('#child-ph')
    controlled.addEventListener('beforeinput', event => {
      event.preventDefault()
      controlled.innerHTML = `<p>${event.data || ''}\u200B</p>`
    })
  })
  const observed = await action({ kind: 'observe' })
  assert.equal(observed.status, 'ok')
  const labels = observed.snapshot.fields.map(field => field.label)
  assert.ok(labels.includes('发消息或创建任务...'))
  assert.ok(labels.includes('输入工作指令'))
  assert.ok(labels.includes('文本输入框'))
  assert.equal(observed.snapshot.fields.length, 3)

  const editor = observed.snapshot.fields.find(field => field.label === '发消息或创建任务...')
  await page.evaluate(() => { history.replaceState(null, '', '/chat/session-2') })
  const stale = await action({ kind: 'fill', snapshotId: observed.snapshot.id,
    fields: [{ elementId: editor.id, text: '齐鲁工业和山东科技大学哪个好' }] })
  assert.equal(stale.status, 'stale_snapshot')
  assert.ok(stale.snapshot)
  assert.equal(stale.snapshot.path, '/chat/session-2')

  const refreshedEditor = stale.snapshot.fields.find(field => field.label === '发消息或创建任务...')
  const filled = await action({ kind: 'fill', snapshotId: stale.snapshot.id,
    fields: [{ elementId: refreshedEditor.id, text: '齐鲁工业和山东科技大学哪个好' }] })
  assert.equal(filled.status, 'ok')
  assert.equal((await page.locator('#child-ph').textContent()).replace(/\u200B/g, ''), '齐鲁工业和山东科技大学哪个好')
})

test('live model locates a dropdown, chooses its option, and submits into a new tab', {
  skip: process.env.EASYJOB_BROWSER_LIVE_VISION !== '1', timeout: 90000,
}, async () => {
  async function modelClick(target) {
    const shot = await action({ kind: 'capture' })
    assert.equal(shot.status, 'ok')
    const point = await new Promise((resolve, reject) => {
      const python = spawn(join(root, 'services/python-agent/.venv/Scripts/python.exe'),
        [join(root, 'browser-extension/tests/locate.py')], {
          cwd: join(root, 'services/python-agent'), windowsHide: true,
          env: { ...process.env, EASYJOB_TRACING_ENABLED: 'false', PYTHONPATH: '.' },
        })
      let output = ''
      python.stdout.on('data', data => { output += data })
      python.on('error', reject)
      python.on('close', code => {
        if (code) return reject(new Error(`Visual model probe failed (${code})`))
        try { resolve(JSON.parse(output)) } catch { reject(new Error('Invalid visual-model result')) }
      })
      python.stdin.end(JSON.stringify({ image: shot.image, target }))
    })
    assert.ok(point, 'the live model must return a point')
    return action({ kind: 'click_at', shotId: shot.shotId, ...point })
  }
  assert.equal((await modelClick('点击页面上方写着“民族”的按钮')).status, 'ok')
  assert.equal(await page.locator('#menu').isVisible(), true)
  assert.equal((await modelClick('点击已经展开的民族菜单里的“汉族”选项')).status, 'ok')
  assert.equal(await page.locator('#chosen').textContent(), '已选择汉族')
  const observed = await action({ kind: 'observe' })
  const field = observed.snapshot.fields.find(field => field.label === '问题')
  await action({ kind: 'fill', snapshotId: observed.snapshot.id, fields: [{ elementId: field.id, text: '视觉链路验收' }] })
  const result = await modelClick('点击问题输入框右边的“发送”按钮')
  assert.equal(result.status, 'opened_tab')
  assert.match(result.snapshot.text, /问题已收到/)
  await writeFile(join(root, 'temp/browser-live-vision-result.json'), JSON.stringify({
    dropdownOpened: true, optionSelected: true, followedNewTab: true, resultReadBack: true,
  }, null, 2))
})

test('chat detects the bundled extension over a separate read-free channel', { timeout: 10000 }, async () => {
  const { wsServer } = require('./node_modules/playwright-core/lib/utilsBundle.js')
  const sockets = new wsServer({ server, path: '/api/agent/browser/ws' })
  const id = await worker.evaluate(() => chrome.runtime.id)
  const backend = await readFile(join(root, 'services/python-agent/app/services/browser_control.py'), 'utf8')
  assert.ok(backend.includes("'" + id + "'"))
  const frames = []
  let sender
  sockets.on('connection', (socket, request) => {
    sender = request.headers.origin
    socket.on('message', bytes => {
      const message = JSON.parse(bytes.toString())
      frames.push(message)
      if (message.type === 'presence') socket.send(JSON.stringify({ type: 'heartbeat' }))
      if (message.type === 'ack') socket.send(JSON.stringify({ type: 'presence_ready', presenceId: 'p'.repeat(43) }))
    })
  })
  try {
    const result = await page.evaluate(id => new Promise(resolve => {
      const port = chrome.runtime.connect(id, { name: 'easyjob-browser-presence-v1' })
      port.onMessage.addListener(message => { resolve(message); port.disconnect() })
      port.onDisconnect.addListener(() => resolve(chrome.runtime.lastError?.message || 'disconnected'))
      port.postMessage({ ticket: 't'.repeat(43) })
    }), id)
    assert.deepEqual(result, { presenceId: 'p'.repeat(43) })
    assert.equal(sender, 'chrome-extension://' + id)
    assert.deepEqual(frames, [{ type: 'presence', version: 1, ticket: 't'.repeat(43) }, { type: 'ack' }])
    for (let i = 0; sockets.clients.size && i < 50; i++) await sleep(20)
    assert.equal(sockets.clients.size, 0)
  } finally {
    for (const socket of sockets.clients) socket.terminate()
    sockets.close()
  }
})

test('scoped opens reuse the exact task URL and keep other paths and unrelated tabs separate', async () => {
  await worker.evaluate(origin => {
    active.scoped = true
    active.allowedOrigins = new Set([origin])
    active.targets = new Map()
  }, origin)
  const first = await action({ kind: 'observe' })
  const before = context.pages().length
  const repeated = await action({ kind: 'open', url: origin })
  assert.equal(repeated.snapshot.tabId, first.snapshot.tabId)
  assert.equal(context.pages().length, before)
  const second = await action({ kind: 'open', url: origin + '/chat?page=1' })
  assert.notEqual(second.snapshot.tabId, first.snapshot.tabId)
  assert.equal((await action({ kind: 'open', url: origin })).snapshot.tabId, first.snapshot.tabId)
  assert.equal(context.pages().length, before + 1)
})

test('external HTTPS entries require authorization and login controls request handover', async () => {
  await page.evaluate(() => {
    document.body.innerHTML = '<a href="/degree">学历查询</a> <a href="https://my.example.org/">学籍查询</a>' +
      '<a href="https://my.example.org/login?token=private">敏感入口</a>' +
      '<input type="password" value="do-not-include">'
  })
  await worker.evaluate(origin => {
    active.scoped = true
    active.allowedOrigins = new Set([origin])
    active.targets = new Map()
  }, origin)
  const { snapshot } = await action({ kind: 'observe' })
  assert.deepEqual(snapshot.links.map(item => item.label), ['学历查询'])
  assert.deepEqual(snapshot.externalLinks, [{ label: '学籍查询', url: 'https://my.example.org/' }])
  assert.equal(snapshot.authChallenge, true)
  assert.doesNotMatch(JSON.stringify(snapshot), /do-not-include|token=private/)
  assert.equal((await action({ kind: 'open', url: snapshot.externalLinks[0].url })).status, 'denied')
  assert.equal(page.url(), origin + '/')
})

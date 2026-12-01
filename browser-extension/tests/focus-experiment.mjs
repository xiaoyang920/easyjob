import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdir, mkdtemp, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { createRequire } from 'node:module'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'

assert.equal(process.platform, 'win32', 'This experiment measures Windows foreground keyboard input.')
const root = fileURLToPath(new URL('../../', import.meta.url))
const require = createRequire(join(root, 'frontend/package.json'))
const { chromium } = require('playwright')
const rounds = Number(process.argv[2] || 5)
const nativePopupBlocking = process.argv.includes('--native-popup-blocking')
assert.ok(Number.isInteger(rounds) && rounds >= 1 && rounds <= 30)
const temp = join(root, 'temp')
await mkdir(temp, { recursive: true })
const artifacts = await mkdtemp(join(temp, 'browser-focus-'))
const extension = join(artifacts, 'extension')
await mkdir(extension)
await writeFile(join(extension, 'manifest.json'), JSON.stringify({
  manifest_version: 3, name: 'EasyJob Focus Experiment', version: '1.0.0',
  permissions: ['tabs', 'scripting', 'webNavigation'],
  host_permissions: ['http://127.0.0.1/*'], background: { service_worker: 'worker.js' },
}))
await writeFile(join(extension, 'worker.js'), `
let trial
async function restore(childId) {
  if (!trial || trial.mode !== 'same' || !trial.children.has(childId)) return
  const current = trial
  const [tab] = await chrome.tabs.query({ active: true, windowId: current.a.windowId })
  const win = await chrome.windows.get(current.a.windowId)
  if (trial === current && tab?.id === childId && win.focused && !current.restoreStarted) {
    current.restoreStarted = true
    await chrome.tabs.update(current.a.id, { active: true })
  }
}
function childFound(tabId, via) {
  if (!trial) return
  trial.children.add(tabId)
  trial.events.push({ event: via, tabId, at: Date.now() })
  void restore(tabId).catch(() => {})
}
chrome.tabs.onCreated.addListener(tab => {
  if (trial?.b && tab.openerTabId === trial.b.id) childFound(tab.id, 'onCreated')
})
chrome.webNavigation.onCreatedNavigationTarget.addListener(event => {
  if (trial?.b && event.sourceTabId === trial.b.id) childFound(event.tabId, 'onCreatedNavigationTarget')
})
chrome.tabs.onActivated.addListener(event => {
  if (!trial) return
  trial.events.push({ event: 'onActivated', ...event, at: Date.now() })
  void restore(event.tabId).catch(() => {})
})
chrome.windows.onFocusChanged.addListener(windowId => {
  trial?.events.push({ event: 'onFocusChanged', windowId, at: Date.now() })
})
globalThis.createTask = async (mode, windowId, url) => {
  if (mode === 'separate') return (await chrome.windows.create({ url, focused: false })).tabs[0]
  return chrome.tabs.create({ url, windowId, active: false })
}
globalThis.arm = async (aUrl, bUrl, mode) => {
  const tabs = await chrome.tabs.query({})
  const a = tabs.find(tab => tab.url === aUrl)
  const b = tabs.find(tab => tab.url === bUrl)
  if (!a || (bUrl && !b)) throw new Error('Fixture tab not found')
  trial = { a, b, mode, children: new Set(), events: [] }
}
globalThis.trigger = async ({ kind, childUrl, bUrl }) => {
  trial.events.push({ event: 'trigger', at: Date.now() })
  if (kind === 'baseline') return
  if (kind === 'task') {
    trial.b = await createTask(trial.mode, trial.a.windowId, bUrl)
    childFound(trial.b.id, 'createTask')
    return
  }
  if (kind === 'link') {
    const [{ result: url }] = await chrome.scripting.executeScript({
      target: { tabId: trial.b.id }, func: () => document.querySelector('a').href,
    })
    if (url !== childUrl) throw new Error('Unexpected fixture link')
    const tab = await chrome.tabs.create({
      windowId: trial.b.windowId, openerTabId: trial.b.id, active: false, url,
    })
    childFound(tab.id, 'tabs.create')
    return
  }
  await chrome.scripting.executeScript({
    target: { tabId: trial.b.id }, args: [kind], func: kind => document.getElementById(kind).click(),
  })
}
globalThis.report = async childUrl => {
  const tabs = await chrome.tabs.query({})
  const child = tabs.find(tab => [tab.url, tab.pendingUrl].includes(childUrl))
  return {
    aId: trial.a.id, aWindow: trial.a.windowId, bWindow: trial.b?.windowId,
    childId: child?.id, childWindow: child?.windowId,
    followed: Boolean(child && trial.children.has(child.id)),
    events: trial.events, restored: Boolean(trial.restoreStarted),
  }
}
`)

// Route physical-equivalent Unicode keystrokes through the Windows foreground
// window. Abort the stream if a window from any other process takes focus.
const keyboardCode = String.raw`
import ctypes as c
import ctypes.wintypes as w
import json, sys, time

user32 = c.WinDLL('user32', use_last_error=True)
user32.GetForegroundWindow.restype = w.HWND
user32.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]

class Keyboard(c.Structure):
    _fields_ = [('vk', w.WORD), ('scan', w.WORD), ('flags', w.DWORD),
                ('time', w.DWORD), ('extra', c.c_size_t)]

class Mouse(c.Structure):
    _fields_ = [('x', w.LONG), ('y', w.LONG), ('data', w.DWORD),
                ('flags', w.DWORD), ('time', w.DWORD), ('extra', c.c_size_t)]

class Data(c.Union):
    _fields_ = [('keyboard', Keyboard), ('mouse', Mouse)]

class Input(c.Structure):
    _fields_ = [('type', w.DWORD), ('data', Data)]

user32.SendInput.argtypes = [w.UINT, c.POINTER(Input), c.c_int]
user32.SendInput.restype = w.UINT

def foreground():
    hwnd = user32.GetForegroundWindow()
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, c.byref(pid))
    return hwnd, pid.value

title, stream = sys.argv[1:3]
first, pid = foreground()
text = c.create_unicode_buffer(512)
user32.GetWindowTextW(first, text, len(text))
if not text.value.startswith(title + ' - ') or not pid:
    print(json.dumps({'error': 'The keyboard foreground window is not the test fixture.', 'interrupted': True}), flush=True)
    sys.exit(1)

events, redirects, skipped = [], [], []
index = 0
next_key = time.perf_counter()
last_hwnd = first
while index < len(stream):
    current, current_pid = foreground()
    if current != last_hwnd:
        events.append({'hwnd': current, 'at': time.time_ns() // 1000000})
        last_hwnd = current
    if current_pid and current_pid != pid:
        print(json.dumps({'error': 'Foreground left the isolated browser.', 'interrupted': True}), flush=True)
        sys.exit(1)
    if time.perf_counter() < next_key:
        time.sleep(.001)
        continue
    if not current_pid:
        skipped.append(index)
    else:
        if current != first:
            redirects.append(index)
        scan = ord(stream[index])
        inputs = (Input * 2)(Input(1, Data(keyboard=Keyboard(0, scan, 4, 0, 0))),
                             Input(1, Data(keyboard=Keyboard(0, scan, 6, 0, 0))))
        if user32.SendInput(2, inputs, c.sizeof(Input)) != 2:
            print(json.dumps({'error': 'Windows SendInput failed.'}), flush=True)
            sys.exit(1)
    index += 1
    if index == 16:
        print(json.dumps({'ready': True}), flush=True)
    next_key += .008

print(json.dumps({'attempted': index, 'sent': index - len(skipped), 'events': events,
                  'redirects': redirects, 'skipped': skipped}), flush=True)
`

const server = createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1')
  const trial = url.searchParams.get('trial')
  if (!/^\d+$/.test(trial || '')) { res.writeHead(404).end(); return }
  res.setHeader('Content-Type', 'text/html; charset=utf-8')
  if (url.pathname === '/a') {
    res.end(`<!doctype html><title>EasyJob-Focus-A-${trial}</title>
      <label>Keyboard sink <input autofocus id="sink" autocomplete="off"></label>
      <script>
        window.events = [];
        function log(event) { events.push({event, at: Date.now(), focused: document.hasFocus()}) }
        window.addEventListener('blur', () => log('window-blur'));
        window.addEventListener('focus', () => log('window-focus'));
        document.addEventListener('visibilitychange', () => log(document.visibilityState));
        document.getElementById('sink').addEventListener('blur', () => log('input-blur'));
      </script>`)
  } else if (url.pathname === '/b') {
    res.end(`<!doctype html><title>EasyJob-Focus-B-${trial}</title><main id="source">Task ${trial}</main>
      <a target="_blank" href="/child?trial=${trial}">Link</a>
      <form action="/child" target="_blank">
        <input name="trial" type="hidden" value="${trial}">
        <button id="form">Submit form</button>
      </form>
      <button id="open" type="button" onclick="window.open('/child?trial=${trial}', '_blank')">Open window</button>`)
  } else if (url.pathname === '/child') {
    res.end(`<!doctype html><title>EasyJob-Focus-Child-${trial}</title><main id="confirmation">Followed child ${trial}</main>`)
  } else res.writeHead(404).end()
})
await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
const origin = `http://127.0.0.1:${server.address().port}`
const input = '1840962753'.repeat(18)
const python = process.env.EASYJOB_FOCUS_PYTHON || join(root, 'services/python-agent/.venv/Scripts/python.exe')
const results = []
let context
let browser, chrome
let trial = 0

function runKeyboard(title) {
  const process = spawn(python, ['-u', '-c', keyboardCode, title, input], { windowsHide: true })
  const lines = createInterface({ input: process.stdout })
  let error = ''
  process.stderr.on('data', chunk => { error += chunk })
  let last
  const failure = fallback => Object.assign(new Error(last?.error || error || fallback),
    { interrupted: Boolean(last?.interrupted) })
  const ready = new Promise((resolve, reject) => {
    process.once('error', reject)
    lines.on('line', line => {
      last = JSON.parse(line)
      if (last.ready) resolve()
      if (last.error) reject(failure())
    })
    process.once('close', code => {
      if (code) reject(failure(`Keyboard process exited with ${code}`))
    })
  })
  const done = once(process, 'close').then(([code]) => {
    if (code || last?.attempted !== input.length) throw failure('Keyboard stream incomplete')
    return last
  })
  // Either promise may reject while the other is being awaited.
  void ready.catch(() => {})
  void done.catch(() => {})
  return { ready, done, stop: () => process.kill() }
}

async function measure(worker, mode, kind) {
  trial += 1
  const aUrl = `${origin}/a?trial=${trial}`
  const bUrl = `${origin}/b?trial=${trial}`
  const childUrl = `${origin}/child?trial=${trial}`
  const a = context.pages()[0] || await context.newPage()
  await a.goto(aUrl)
  await a.bringToFront()
  const prepared = !['baseline', 'task'].includes(kind)
  if (prepared) {
    const newPage = context.waitForEvent('page')
    await worker.evaluate(async ({ mode, aUrl, bUrl }) => {
      const a = (await chrome.tabs.query({})).find(tab => tab.url === aUrl)
      await createTask(mode, a.windowId, bUrl)
      await chrome.windows.update(a.windowId, { focused: true })
    }, { mode, aUrl, bUrl })
    await (await newPage).waitForURL(bUrl)
  }
  await worker.evaluate(({ aUrl, bUrl, mode }) => arm(aUrl, bUrl, mode),
    { aUrl, bUrl: prepared ? bUrl : null, mode })
  await a.evaluate(() => {
    document.getElementById('sink').focus()
    window.events.length = 0
  })
  await sleep(100)
  const keyboard = runKeyboard(`EasyJob-Focus-A-${trial}`)
  let keyboardResult
  try {
    await keyboard.ready
    await worker.evaluate(args => trigger(args), { kind, childUrl, bUrl })
    keyboardResult = await keyboard.done
  } finally {
    keyboard.stop()
  }
  const data = await a.evaluate(() => ({
    received: document.getElementById('sink').value, focusEvents: window.events,
    focused: document.hasFocus() && document.activeElement.id === 'sink',
  }))
  const destination = kind === 'task' ? bUrl : childUrl
  const extensionState = await worker.evaluate(url => report(url), destination)
  const child = context.pages().find(page => page.url() === destination)
  const childReadable = Boolean(child && await child.locator(kind === 'task' ? '#source' : '#confirmation').textContent() ===
    (kind === 'task' ? `Task ${trial}` : `Followed child ${trial}`))
  const lostFocus = data.focusEvents.some(item => ['window-blur', 'input-blur', 'hidden'].includes(item.event)) ||
    keyboardResult.events.length > 0 || extensionState.events.some(item =>
      item.event === 'onActivated' && item.windowId === extensionState.aWindow && item.tabId !== extensionState.aId)
  const continuous = data.received === input && !lostFocus && data.focused
  const row = {
    trial, mode, kind, continuous, lostFocus, typed: data.received.length,
    expected: input.length, matched: data.received === input,
    childOpened: Boolean(extensionState.childId), followed: extensionState.followed, childReadable,
    restored: extensionState.restored, ...data, keyboard: keyboardResult, extension: extensionState,
  }
  console.log(JSON.stringify({
    trial, mode, kind, continuous, lostFocus, typed: row.typed, expected: row.expected,
    childOpened: row.childOpened, followed: row.followed, childReadable, restored: row.restored,
  }))
  return row
}

async function measureWithRetries(worker, mode, kind) {
  for (let attempt = 1; ; attempt += 1) {
    try {
      return await measure(worker, mode, kind)
    } catch (error) {
      if (!error.interrupted || attempt === 3) throw error
      console.warn(`Trial ${trial} interrupted by a foreground window outside the test. Retrying.`)
    } finally {
      for (const page of context.pages().slice(1)) await page.close()
    }
  }
}

async function launchBrowser() {
  const profile = join(artifacts, 'profile')
  await mkdir(profile)
  chrome = spawn(chromium.executablePath(), [
    `--user-data-dir=${profile}`, `--disable-extensions-except=${extension}`, `--load-extension=${extension}`,
    '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1',
    '--no-first-run', '--no-default-browser-check', '--disable-component-extensions-with-background-pages',
    ...(nativePopupBlocking ? [] : ['--disable-popup-blocking']),
    'about:blank',
  ], { stdio: 'ignore' })
  let launchError
  chrome.on('error', error => { launchError = error })
  const deadline = Date.now() + 15000
  while (Date.now() < deadline) {
    if (launchError || chrome.exitCode !== null) throw launchError || new Error('Chromium exited while opening')
    const portFile = await readFile(join(profile, 'DevToolsActivePort'), 'utf8').catch(error => {
      if (error.code !== 'ENOENT') throw error
      return ''
    })
    const port = Number(portFile.split('\n')[0])
    if (port) {
      // Skip Playwright's focus emulation and other default context overrides.
      return chromium.connectOverCDP(`http://127.0.0.1:${port}`, { noDefaults: true, timeout: 10000 })
    }
    await sleep(80)
  }
  throw new Error('Chromium did not publish its local testing endpoint')
}

async function fixtureWorker() {
  const deadline = Date.now() + 15000
  while (Date.now() < deadline) {
    for (const worker of context.serviceWorkers()) {
      if (worker.url().startsWith('chrome-extension://') && worker.url().endsWith('/worker.js') &&
          await worker.evaluate(() => typeof globalThis.arm === 'function').catch(() => false)) return worker
    }
    await sleep(100)
  }
  throw new Error('The isolated focus-experiment extension did not start')
}

try {
  browser = await launchBrowser()
  context = browser.contexts()[0]
  const worker = await fixtureWorker()
  results.push(await measureWithRetries(worker, 'same', 'baseline'))
  assert.ok(results[0].continuous, 'Baseline focus/input failed. Test conditions are invalid.')
  for (let i = 0; i < rounds; i += 1) {
    for (const mode of ['same', 'separate']) {
      for (const kind of ['task', 'link', 'form', 'open']) results.push(await measureWithRetries(worker, mode, kind))
    }
  }
  console.log(JSON.stringify({ browser: browser.version(), rounds, nativePopupBlocking, results: join(artifacts, 'results.json') }))
} finally {
  await writeFile(join(artifacts, 'results.json'), JSON.stringify(results, null, 2))
  if (browser) {
    const session = await browser.newBrowserCDPSession().catch(() => null)
    await session?.send('Browser.close').catch(() => {})
    await browser.close().catch(() => {})
  }
  if (chrome && chrome.exitCode === null && chrome.pid) {
    await Promise.race([once(chrome, 'exit'), sleep(1200)])
    if (chrome.exitCode === null) chrome.kill()
  }
  await new Promise(resolve => server.close(resolve))
}

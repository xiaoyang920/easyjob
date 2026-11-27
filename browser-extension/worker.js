const TICKET = /^[A-Za-z0-9_-]{43}$/
const DEPLOYMENT_ORIGIN = null
const WEB_ACCESS = { origins: ['http://*/*', 'https://*/*'] }
const CONTROL_GROUP_TITLE = '✦ EasyJob AI'
let active = null
let authorizing = false
let indicatorUpdate = Promise.resolve()
let lastCaptureAt = 0

function httpUrl(value) {
  try {
    const url = new URL(value)
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url : null
  } catch {
    return null
  }
}

function badge(text, title = '在 EasyJob 聊天页连接浏览器') {
  void chrome.action.setBadgeText({ text })
  void chrome.action.setTitle({ title })
}

function refreshControlIndicator() {
  indicatorUpdate = indicatorUpdate.then(async () => {
    const session = active
    const target = session?.ready && Date.now() < session.expires
      ? usableTab(await getTab(session.tabId), session) : null
    const keepTabId = target && active === session && session.tabId === target.id && !target.pinned ? target.id : null

    const groups = await chrome.tabGroups.query({ title: CONTROL_GROUP_TITLE, color: 'purple' }).catch(() => [])
    let keptGroupId = null
    for (const group of groups) {
      const members = await chrome.tabs.query({ groupId: group.id }).catch(() => [])
      const keepHere = keepTabId !== null && keptGroupId === null && members.some(item => item.id === keepTabId)
      const toUngroup = members.filter(item => !keepHere || item.id !== keepTabId).map(item => item.id)
      if (toUngroup.length) await chrome.tabs.ungroup(toUngroup)
      if (keepHere) keptGroupId = group.id
    }

    if (keptGroupId !== null) {
      await chrome.storage.local.set({ controlGroup: { tabId: keepTabId, groupId: keptGroupId } })
      return
    }
    await chrome.storage.local.remove('controlGroup')

    // Grouping a pinned or already grouped tab would change the user's layout.
    if (keepTabId === null) return
    const fresh = usableTab(await getTab(keepTabId), session)
    if (!fresh || active !== session || session.tabId !== fresh.id || fresh.pinned ||
        fresh.groupId !== chrome.tabGroups.TAB_GROUP_ID_NONE) return
    const groupId = await chrome.tabs.group({ tabIds: fresh.id, createProperties: { windowId: fresh.windowId } })
    try {
      await chrome.tabGroups.update(groupId, { title: CONTROL_GROUP_TITLE, color: 'purple' })
      if (active !== session || session.tabId !== fresh.id) {
        if ((await getTab(fresh.id))?.groupId === groupId) await chrome.tabs.ungroup(fresh.id)
        return
      }
      await chrome.storage.local.set({ controlGroup: { tabId: fresh.id, groupId } })
    } catch (error) {
      if ((await getTab(fresh.id))?.groupId === groupId) await chrome.tabs.ungroup(fresh.id)
      throw error
    }
  }).catch(error => {
    console.warn('Could not update EasyJob control marker:', error.message)
    if (/cannot be edited right now/i.test(error?.message || '')) setTimeout(refreshControlIndicator, 500)
  })
}

chrome.runtime.onInstalled.addListener(() => refreshControlIndicator())
chrome.runtime.onStartup.addListener(() => refreshControlIndicator())
refreshControlIndicator()

function stop(session, reason) {
  if (active !== session) return
  active = null
  clearPageControl(session)
  void releaseCapture(session)
  refreshControlIndicator()
  session.socket.close()
  if (reason) badge('失败', reason)
  else badge('')
}

chrome.runtime.onMessageExternal.addListener((message, sender, reply) => {
  const site = httpUrl(sender.url)
  if ((sender.frameId !== undefined && sender.frameId !== 0) || !site || message?.type !== 'easyjob-browser-authorize' ||
      typeof message.ticket !== 'string' || !TICKET.test(message.ticket)) return
  if (DEPLOYMENT_ORIGIN ? site.origin !== DEPLOYMENT_ORIGIN :
      site.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(site.hostname)) return
  if (authorizing || sender.tab?.incognito) {
    reply({ accepted: false, reason: 'unavailable' })
    return
  }
  authorizing = true
  // Request synchronously within the message handler to preserve the Allow click's gesture.
  chrome.permissions.request(WEB_ACCESS).then(async granted => {
    if (!granted || !await chrome.permissions.contains(WEB_ACCESS)) {
      reply({ accepted: false, reason: 'denied' })
      return
    }
    if (active) stop(active)
    await connectBrowser(sender.tab, site.origin, message.ticket)
    reply({ accepted: true })
  }).catch(() => {
    reply({ accepted: false, reason: 'unavailable' })
  }).finally(() => { authorizing = false })
  return true
})

chrome.action.onClicked.addListener(() => {
  if (active) stop(active)
  else badge('', '请在 EasyJob 聊天页点击「连接浏览器」')
})

async function connectBrowser(tab, origin, ticket) {
  const endpoint = new URL('/api/agent/browser/ws', origin)
  endpoint.protocol = endpoint.protocol === 'https:' ? 'wss:' : 'ws:'
  const session = { socket: null, site: origin, tabId: null, origin: null, expires: Date.now() + 600000,
    documentId: null, shot: null, busy: false, receipts: new Map(), tabs: new Set(), controlId: crypto.randomUUID() }
  const initial = (await chrome.tabs.query(Number.isInteger(tab?.windowId) ?
    { windowId: tab.windowId } : { currentWindow: true })).filter(item => usableTab(item, session))
    .sort((left, right) => (right.lastAccessed || 0) - (left.lastAccessed || 0))[0]
  if (initial) selectTab(session, initial)
  const socket = session.socket = new WebSocket(endpoint)
  active = session
  badge('连接', '正在连接 EasyJob')
  socket.onopen = async () => {
    const { visionEnabled } = await chrome.storage.local.get('visionEnabled')
    if (active === session) socket.send(JSON.stringify({
      type: 'hello', version: 1, ticket, vision: visionEnabled === true, multiTab: true, runFinished: true,
      browserResume: true, browserWait: true,
    }))
  }
  socket.onclose = () => stop(session, session.ready ? undefined : '连接被拒绝或票据过期，请回 EasyJob 聊天页重新连接')
  socket.onerror = () => stop(session, '无法连接 EasyJob，请检查聊天页是否正常，再重新连接')
  socket.onmessage = event => { void receive(session, event.data) }
}

chrome.tabs.onRemoved.addListener(tabId => {
  active?.tabs.delete(tabId)
  if (active?.tabId === tabId) {
    void releaseCapture(active)
    selectTab(active, null)
  }
})
chrome.webNavigation.onCreatedNavigationTarget.addListener(({ sourceTabId, sourceFrameId, tabId }) => {
  if (sourceFrameId === 0) recordPopup(active, sourceTabId, tabId)
})
chrome.tabs.onCreated.addListener(tab => {
  recordPopup(active, tab.openerTabId, tab.id)
})
chrome.tabs.onActivated.addListener(({ tabId, windowId }) => {
  const session = active
  const popup = session?.popup
  if (!popup || popup.windowId !== windowId || Date.now() >= popup.until) return
  popup.activation = { tabId, previous: popup.selected }
  popup.selected = tabId
  void restorePopupFocus(session, popup)
})
chrome.runtime.onMessage.addListener((message, sender) => {
  const session = active
  if (session && !session.paused && message?.type === 'easyjob-manual-input' && sender.frameId === 0 &&
      sender.tab?.id === session.tabId && message.controlId === session.controlId) {
    pauseBrowser(session)
  }
})
function pauseBrowser(session) {
  if (session.paused) return
  session.paused = true
  session.pauseId = crypto.randomUUID()
  session.shot = null
  session.popup = null
  void releaseCapture(session)
  badge('暂停', '你已接手网页，回 EasyJob 交还控制权')
  if (session.pauseEvents && session.runId && session.socket?.readyState === WebSocket.OPEN) {
    session.socket.send(JSON.stringify(session.browserResume
      ? { type: 'user_takeover', runId: session.runId, pauseId: session.pauseId }
      : { type: 'user_takeover' }))
  }
}
chrome.debugger.onDetach.addListener((target, reason) => {
  const session = active
  if (!session?.captureTarget || session.captureTarget.tabId !== target.tabId) return
  clearTimeout(session.captureTimer)
  session.captureTarget = null
  session.shot = null
  if (reason === 'canceled_by_user') stop(session)
})
chrome.tabs.onUpdated.addListener((tabId, info) => {
  if (active?.tabId === tabId && (info.url || info.status === 'loading')) {
    active.documentId = null
    active.shot = null
    void releaseCapture(active)
  }
  if (active?.tabId === tabId && (info.url || info.status === 'complete')) refreshControlIndicator()
})
chrome.permissions.onRemoved.addListener(() => {
  const session = active
  if (session) void chrome.permissions.contains(WEB_ACCESS).then(granted => {
    if (!granted) stop(session, '网页访问权限已撤销')
  })
})

async function receive(session, raw) {
  if (active !== session || Date.now() >= session.expires) { stop(session); return }
  try {
    const command = JSON.parse(raw)
    const send = value => {
      if (active === session && session.socket.readyState === WebSocket.OPEN) session.socket.send(JSON.stringify(value))
    }
    if (command.type === 'ready') {
      session.ready = true
      session.pauseEvents = command.pauseEvents === true
      session.browserResume = command.browserResume === true
      badge('ON', '浏览器会话已授权给 EasyJob，点击停止')
      refreshControlIndicator()
      return
    }
    if (command.type === 'heartbeat') { send({ type: 'heartbeat_ack' }); return }
    if (command.type === 'run_finished') {
      if (session.runId && session.runId === command.runId) {
        clearPageControl(session)
        session.controlId = crypto.randomUUID()
        session.documentId = null
        session.popup = null
        session.shot = null
        void releaseCapture(session)
        session.runId = null
        if (session.browserResume) {
          session.paused = false
          session.pauseId = null
          badge('ON', '浏览器会话已授权给 EasyJob，点击停止')
        }
      }
      return
    }
    if (command.type !== 'action' || !TICKET.test(command.actionId) || session.busy ||
        !Number.isSafeInteger(command.deadlineMs)) { stop(session); return }
    if (session.receipts.has(command.actionId)) {
      send(session.receipts.get(command.actionId))
      return
    }
    if (command.action?.kind !== 'focus_tab' && command.action?.kind !== 'resume') session.runId = command.runId
    session.busy = true
    let outcome
    try {
      outcome = command.deadlineMs > Date.now() ? await operate(session, command) : { status: 'expired' }
    } catch (error) {
      if (command.action?.kind === 'wait') {
        console.warn('EasyJob browser wait failed:', error?.name)
        outcome = { status: 'wait_unavailable' }
      } else {
        outcome = { status: 'denied' }
      }
    } finally {
      session.busy = false
    }
    if (outcome.status === 'user_takeover') pauseBrowser(session)
    const result = { type: 'result', actionId: command.actionId, ...outcome,
      ...(session.browserResume && outcome.status === 'user_takeover' ? { pauseId: session.pauseId } : {}) }
    if (!result.image) {
      if (session.receipts.size >= 16) session.receipts.delete(session.receipts.keys().next().value)
      session.receipts.set(command.actionId, result)
    }
    send(result)
  } catch {
    stop(session)
  }
}

function usableTab(tab, session) {
  const url = httpUrl(tab?.url)
  return tab && Number.isInteger(tab.id) && !tab.incognito && url && url.origin !== session.site ? tab : null
}

function selectTab(session, tab) {
  if (session.tabId !== tab?.id) clearPageControl(session)
  session.tabId = tab?.id ?? null
  session.origin = httpUrl(tab?.url)?.origin ?? null
  session.documentId = null
  session.shot = null
  session.lastObservation = null
  session.popup = null
  if (active === session && session.ready) refreshControlIndicator()
}

function clearPageControl(session) {
  const { tabId, origin, controlId, runId } = session
  if (!Number.isInteger(tabId) || !origin || !controlId) return
  void chrome.scripting.executeScript({
    target: { tabId, frameIds: [0] }, func: pageAction,
    args: [origin, { kind: 'clear_control' }, Date.now() + 1000, controlId, runId ?? null],
  }).catch(() => {})
}

async function getTab(id) {
  return Number.isInteger(id) ? chrome.tabs.get(id).catch(() => null) : null
}

async function observeTab(session, tabId, deadline) {
  while (active === session && Date.now() + 150 < deadline) {
    const tab = await getTab(tabId)
    if (!tab || session.tabId !== tabId) break
    if (tab.status === 'complete' && usableTab(tab, session)) {
      session.origin = httpUrl(tab.url).origin
      const result = await inject(session, { kind: 'observe' }, deadline)
      if (result.status === 'user_takeover') return { status: result.status }
      if (result.snapshot) {
        session.documentId = result.documentId
        return { status: 'ok', snapshot: { ...result.snapshot, tabId, documentId: result.documentId } }
      }
    }
    await new Promise(resolve => setTimeout(resolve, 150))
  }
  return { status: 'tab_unavailable' }
}

async function waitForPage(session, durationMs, deadline) {
  if (!Number.isInteger(durationMs) || durationMs < 200 || durationMs > 10000) return { status: 'invalid_wait_duration' }
  const tabId = session.tabId
  const end = Math.min(Date.now() + durationMs, deadline - 250)
  const before = session.lastObservation
  const settleMs = Math.min(1000, Math.max(300, Math.floor(durationMs / 2)))
  let lastKey = before
  let changedAt = 0
  let settled = false
  let result
  do {
    await new Promise(resolve => setTimeout(resolve, Math.min(200, Math.max(0, end - Date.now()))))
    const opened = await followPopup(session, end)
    if (opened) return opened
    const tab = usableTab(await getTab(tabId), session)
    if (!tab || session.tabId !== tabId) return { status: 'tab_unavailable' }
    if (httpUrl(tab.url).origin !== session.origin) selectTab(session, tab)
    result = await inject(session, { kind: 'observe', sampling: true }, deadline)
    if (result.status === 'user_takeover') return { status: result.status }
    if (result.snapshot) {
      const key = observationKey(result)
      if (key !== lastKey) {
        lastKey = key
        changedAt = key !== before ? Date.now() : 0
      } else if (changedAt && Date.now() - changedAt >= settleMs) {
        settled = true
        break
      }
    }
  } while (Date.now() < end && active === session)
  if (!result?.snapshot) return { status: 'tab_unavailable' }
  const status = observationKey(result) === before ? 'wait_unchanged' : settled ? 'wait_settled' : 'wait_changed'
  session.lastObservation = observationKey(result)
  session.documentId = result.documentId
  return { status, snapshot: { ...result.snapshot, tabId, documentId: result.documentId } }
}

function observationKey({ documentId, snapshot: { id, ...page } }) {
  return JSON.stringify([documentId, page])
}

async function captureTab(session, deadline) {
  if (!await chrome.permissions.contains(WEB_ACCESS)) return { status: 'denied' }
  const target = { tabId: session.tabId }
  const id = crypto.randomUUID()
  const before = await inject(session, { kind: 'capture_check' }, deadline)
  if (before.status !== 'ok') return { status: before.status }
  if (session.paused) return { status: 'user_takeover' }
  if (active !== session || Date.now() >= deadline) return { status: 'denied' }
  try {
    await chrome.debugger.attach(target, '1.3')
    session.captureTarget = target
    // The native debugger banner can resize the Chrome viewport when it appears.
    await new Promise(resolve => setTimeout(resolve, 250))
    const checked = await inject(session, { kind: 'capture_start', id }, deadline, before.documentId)
    if (checked.status !== 'ok') return { status: checked.status }
    lastCaptureAt = Date.now()
    let data = await captureJpeg(target, 60, deadline)
    if (data?.length > 789970) {
      if (session.captureTarget !== target || active !== session || session.paused) {
        return { status: session.paused ? 'user_takeover' : 'stale_snapshot' }
      }
      const retry = await inject(session, { kind: 'capture_start', id }, deadline, before.documentId)
      if (retry.status !== 'ok') return { status: retry.status }
      data = await captureJpeg(target, 35, deadline)
    }
    if (session.captureTarget !== target) return { status: session.paused ? 'user_takeover' : 'stale_snapshot' }
    const after = await inject(session, { kind: 'capture_finish', id }, deadline, before.documentId)
    if (after.status !== 'ok') return { status: after.status }
    if (!data || data.length > 789970) return { status: 'capture_unavailable' }
    session.shot = { id, documentId: before.documentId, tabId: target.tabId, expires: Date.now() + 20000 }
    session.captureTimer = setTimeout(() => {
      session.shot = null
      void releaseCapture(session)
    }, 20000)
    return { status: 'ok', image: `data:image/jpeg;base64,${data}`, shotId: id }
  } catch {
    return { status: session.paused ? 'user_takeover' : 'capture_unavailable' }
  } finally {
    if (!session.shot) {
      await releaseCapture(session)
      await inject(session, { kind: 'capture_cleanup', id }, Date.now() + 650, before.documentId)
    }
  }
}

async function captureJpeg(target, quality, deadline) {
  const budget = Math.min(3500, deadline - Date.now() - 250)
  if (budget <= 0) throw new Error('Screenshot deadline expired')
  let timer
  try {
    const { data } = await Promise.race([
      chrome.debugger.sendCommand(target, 'Page.captureScreenshot', {
        format: 'jpeg', quality, fromSurface: true, captureBeyondViewport: false,
      }),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Screenshot timed out')), budget) }),
    ])
    return data
  } finally {
    clearTimeout(timer)
  }
}

async function releaseCapture(session) {
  clearTimeout(session.captureTimer)
  const target = session.captureTarget
  session.captureTarget = null
  if (target) await chrome.debugger.detach(target).catch(() => {})
}

function recordPopup(session, source, tabId) {
  const popup = session?.popup
  if (!popup || popup.source !== source || Date.now() >= popup.until || popup.known.has(tabId)) return
  popup.children.add(tabId)
  void restorePopupFocus(session, popup)
}

function restorePopupFocus(session, popup) {
  const activation = popup.activation
  if (!activation || !popup.children.has(activation.tabId) || !Number.isInteger(activation.previous) ||
      popup.children.has(activation.previous) ||
      activation.previous === popup.source || session.paused) return
  activation.restoring ??= (async () => {
    const [child, prior, window] = await Promise.all([
      getTab(activation.tabId), getTab(activation.previous), chrome.windows.get(popup.windowId),
    ])
    if (active === session && session.popup === popup && !session.paused && popup.activation === activation &&
        child?.active && !child.incognito && child.windowId === popup.windowId &&
        prior?.windowId === popup.windowId && window.focused) {
      await chrome.tabs.update(prior.id, { active: true })
    }
  })().catch(() => {})
  return activation.restoring
}

async function followPopup(session, deadline) {
  const popup = session.popup
  if (!popup || active !== session || session.paused) return null
  const withinWindow = Date.now() < popup.until
  if (!withinWindow && !popup.children.size) {
    session.popup = null
    return null
  }
  const children = (await chrome.tabs.query({})).filter(tab => !tab.incognito && !popup.known.has(tab.id) &&
    (popup.children.has(tab.id) || (withinWindow && tab.openerTabId === popup.source)))
  if (active !== session || session.paused || session.popup !== popup) return null
  if (!children.length) {
    if (!withinWindow) session.popup = null
    return null
  }
  if (children.length > 1) {
    session.popup = null
    return { status: 'multiple_tabs' }
  }
  const child = children[0]
  popup.children.add(child.id)
  await restorePopupFocus(session, popup)
  if (active !== session || session.paused) return { status: 'user_takeover' }
  selectTab(session, child)
  const observed = await observeTab(session, child.id, deadline)
  if (observed.status === 'ok') return { ...observed, status: 'opened_tab' }
  return { status: observed.status === 'user_takeover' ? observed.status : 'clicked' }
}

async function operate(session, command) {
  const action = command.action
  if (active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
  if (action.kind === 'focus_tab' || action.kind === 'resume') {
    const tab = usableTab(await getTab(session.tabId), session)
    if (!tab || active !== session || Date.now() >= command.deadlineMs) return { status: 'tab_unavailable' }
    if (action.kind === 'focus_tab') {
      await chrome.tabs.update(tab.id, { active: true })
      if (active === session) await chrome.windows.update(tab.windowId, { focused: true })
      return { status: 'ok' }
    }
    if (!session.paused || command.runId !== session.runId || action.pauseId !== session.pauseId) return { status: 'denied' }
    const previousControlId = session.controlId
    session.controlId = crypto.randomUUID()
    selectTab(session, tab)
    session.paused = false
    session.pauseId = null
    const rearmed = await inject(session, { kind: 'rearm' }, command.deadlineMs)
    if (rearmed.status !== 'ok' && rearmed.status !== 'user_takeover') {
      session.controlId = previousControlId
      return { status: rearmed.status }
    }
    if (!session.paused) badge('ON', '浏览器会话已授权给 EasyJob，点击停止')
    return { status: 'ok' }
  }
  if (session.paused) return { status: 'user_takeover' }
  if (action.kind !== 'click_at' && session.captureTarget) {
    session.shot = null
    await releaseCapture(session)
  }
  if (action.kind === 'discard_capture') return { status: 'ok' }
  if (action.kind === 'observe') {
    const opened = await followPopup(session, command.deadlineMs)
    if (opened) return opened
  }
  if (action.kind === 'tabs') {
    const tabs = (await chrome.tabs.query({})).filter(tab => usableTab(tab, session)).slice(0, 24)
    session.tabs = new Set(tabs.map(tab => tab.id))
    return { status: 'ok', snapshot: { tabs: tabs.map(tab => ({
      id: tab.id, title: String(tab.title || '').slice(0, 100), origin: httpUrl(tab.url).origin,
      selected: tab.id === session.tabId,
    })) } }
  }
  if (action.kind === 'open' || action.kind === 'switch') {
    let tab
    if (action.kind === 'open') {
      const url = httpUrl(action.url)
      if (!url || url.origin === session.site) return { status: 'denied' }
      const parent = await getTab(session.tabId)
      if (session.paused) return { status: 'user_takeover' }
      if (active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
      tab = await chrome.tabs.create({ url: url.href, active: false,
        ...(parent ? { windowId: parent.windowId, openerTabId: parent.id } : {}) })
    } else {
      tab = session.tabs.has(action.tabId) && usableTab(await getTab(action.tabId), session)
      if (!tab || active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
    }
    selectTab(session, tab)
    return observeTab(session, tab.id, command.deadlineMs)
  }
  const current = usableTab(await getTab(session.tabId), session)
  if (!current) return { status: 'tab_unavailable' }
  const currentOrigin = httpUrl(current.url).origin
  if (currentOrigin !== session.origin) selectTab(session, current)
  if (action.kind === 'capture') {
    session.shot = null
    const { visionEnabled } = await chrome.storage.local.get('visionEnabled')
    if (!visionEnabled) return { status: 'denied' }
    if (active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
    const delay = Math.max(0, 550 - (Date.now() - lastCaptureAt))
    if (Date.now() + delay >= command.deadlineMs) return { status: 'expired' }
    if (delay) await new Promise(resolve => setTimeout(resolve, delay))
    if (active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
    return captureTab(session, command.deadlineMs)
  }
  let visualAction = null
  if (action.kind === 'click_at') {
    const shot = session.shot
    session.shot = null
    const { visionEnabled } = await chrome.storage.local.get('visionEnabled')
    if (!visionEnabled || !shot || shot.id !== action.shotId || shot.tabId !== session.tabId ||
        Date.now() >= shot.expires) {
      await releaseCapture(session)
      return { status: 'stale_snapshot' }
    }
    visualAction = action
    session.documentId = shot.documentId
  }
  session.shot = null
  if (action.kind === 'wait') return waitForPage(session, action.durationMs, command.deadlineMs)
  if (!['observe', 'scroll', 'click', 'press', 'keypress', 'fill', 'click_at'].includes(action.kind)) return { status: 'denied' }
  const scoped = ['click', 'press', 'keypress', 'fill', 'click_at'].includes(action.kind)
  if (scoped && !session.documentId) return { status: 'stale_snapshot' }
  const sourceTab = session.tabId
  const canOpenTab = ['press', 'keypress', 'click_at'].includes(action.kind)
  if (canOpenTab) {
    const tabs = await chrome.tabs.query({})
    session.popup = { source: sourceTab, children: new Set(), known: new Set(tabs.map(tab => tab.id)),
      windowId: current.windowId, selected: tabs.find(tab => tab.active && tab.windowId === current.windowId)?.id,
      until: Date.now() + 2200 }
  }
  let result
  try {
    result = await inject(session, visualAction || action, command.deadlineMs, scoped ? session.documentId : null)
  } finally {
    if (visualAction) await releaseCapture(session)
  }
  if (result.status === 'open_link') {
    const url = httpUrl(result.url)
    if (session.paused) return { status: 'user_takeover' }
    if (active !== session || Date.now() >= command.deadlineMs || !url || url.origin !== session.origin ||
        session.documentId !== result.documentId) return { status: 'stale_snapshot' }
    const tab = await chrome.tabs.create({ url: url.href, active: false, windowId: current.windowId, openerTabId: sourceTab })
    selectTab(session, tab)
    const observed = await observeTab(session, tab.id, command.deadlineMs)
    return observed.status === 'ok' ? { ...observed, status: 'opened_tab' } : observed
  }
  if (result.status === 'verify_fill' || result.status === 'observe_control') {
    const waitForOptions = result.controlType === 'combobox'
    const end = Math.min(command.deadlineMs - 50, Date.now() + (waitForOptions ? 550 : 140))
    const documentId = result.documentId
    const kind = result.status === 'verify_fill' ? 'verify_fill' : 'observe_control'
    do {
      await new Promise(resolve => setTimeout(resolve, Math.min(waitForOptions ? 90 : 120, Math.max(0, end - Date.now()))))
      result = await inject(session, { kind, waitForOptions, final: Date.now() >= end }, command.deadlineMs, documentId)
    } while (result.status === 'options_pending' && Date.now() < command.deadlineMs)
  }
  if (result.status === 'stale_snapshot' && canOpenTab && session.documentId) {
    const refreshed = await inject(session, { kind: 'observe' }, command.deadlineMs, session.documentId)
    if (refreshed.snapshot) result = { ...refreshed, status: 'stale_snapshot' }
  }
  if (result.status === 'clicked' && canOpenTab) {
    const takeover = () => ({ status: 'user_takeover', ...(result.effectDispatched && session.browserResume ? { effectUnknown: true } : {}) })
    const popupDeadline = Math.min(command.deadlineMs - 200, session.popup?.until ?? 0,
      Date.now() + (result.expectsPopup ? 2200 : 450))
    while (active === session && !session.paused && Date.now() < popupDeadline) {
      const opened = await followPopup(session, command.deadlineMs)
      if (opened) return opened.status === 'user_takeover' ? takeover() : opened
      await new Promise(resolve => setTimeout(resolve, 90))
    }
    if (session.paused) return takeover()
    const observed = await observeTab(session, sourceTab, command.deadlineMs)
    if (observed.status === 'user_takeover') return takeover()
    if (observed.status === 'ok' && result.effectDispatched && observed.snapshot.documentId === result.documentId) {
      const settled = await inject(session, { kind: 'clear_dispatch' }, command.deadlineMs, result.documentId)
      if (settled.status === 'user_takeover') return takeover()
    }
    return observed.status === 'ok' ? observed : { status: 'clicked' }
  }
  if (canOpenTab && result.status !== 'ok') session.popup = null
  if (result.status === 'navigating') {
    const before = result.documentId
    let nextDocument = false
    while (active === session && Date.now() + 350 < command.deadlineMs) {
      await new Promise(resolve => setTimeout(resolve, 200))
      const tab = await chrome.tabs.get(session.tabId)
      if (tab.status === 'complete') {
        if (!usableTab(tab, session)) return { status: 'denied' }
        session.origin = httpUrl(tab.url).origin
        result = await inject(session, { kind: 'observe' }, command.deadlineMs)
        if (result.status === 'ok' && result.documentId !== before) { nextDocument = true; break }
      }
    }
    if (!nextDocument) return { status: 'stale_snapshot' }
  }
  if (result.snapshot) session.documentId = result.documentId
  const { documentId, ...outcome } = result
  return outcome.snapshot ? { ...outcome, snapshot: { ...outcome.snapshot, tabId: sourceTab, documentId } } : outcome
}

async function inject(session, action, deadline, documentId = null) {
  if (active !== session || Date.now() >= deadline) return { status: 'denied' }
  if (session.paused) return { status: 'user_takeover' }
  try {
    const [entry] = await chrome.scripting.executeScript({
      target: { tabId: session.tabId, ...(documentId ? { documentIds: [documentId] } : { frameIds: [0] }) },
      func: pageAction, args: [session.origin, action, deadline, session.controlId, session.runId ?? null],
    })
    const result = { ...entry.result, documentId: entry.documentId }
    if (result.snapshot && !action.sampling) session.lastObservation = observationKey(result)
    return result
  } catch {
    return { status: documentId ? 'stale_snapshot' : 'denied' }
  }
}

async function pageAction(origin, action, deadline, controlId, runId) {
  if (location.origin !== origin || Date.now() >= deadline || document.prerendering) return { status: 'denied' }
  let control = globalThis.easyJobPageControl
  if (action.kind === 'clear_control') {
    if (control?.id === controlId) {
      control.events.abort()
      control.cursor?.remove()
      globalThis.easyJobPageControl = null
      globalThis.easyJobBrowserSnapshot = null
    }
    if (globalThis.easyJobPageRecord?.runId === runId && (!control || control.id === controlId)) {
      globalThis.easyJobPageRecord = null
    }
    return { status: 'ok' }
  }
  let record = globalThis.easyJobPageRecord
  if (!record || record.runId !== runId) {
    record = globalThis.easyJobPageRecord = { runId, edits: new Set(), fields: new WeakSet() }
  }
  if (!control || control.id !== controlId || control.runId !== runId) {
    control?.events.abort()
    control?.cursor?.remove()
    const events = new AbortController()
    control = globalThis.easyJobPageControl = { id: controlId, runId, events, paused: false }
    const takeOver = event => {
      if (!event.isTrusted || control.paused) return
      control.paused = true
      control.cursor?.remove()
      control.capture = null
      control.pendingFill = null
      record.uncertain ||= record.lastDispatch
      globalThis.easyJobBrowserSnapshot = null
      void chrome.runtime.sendMessage({ type: 'easyjob-manual-input', controlId }).catch(() => {})
    }
    for (const type of ['pointerdown', 'keydown']) {
      window.addEventListener(type, takeOver, { capture: true, passive: true, signal: events.signal })
    }
    for (const type of ['input', 'change']) {
      window.addEventListener(type, rememberManualEdit, { capture: true, passive: true, signal: events.signal })
    }
    const clearCursor = () => control.cursor?.remove()
    const viewportEvents = { passive: true, signal: events.signal }
    window.addEventListener('scroll', clearCursor, { ...viewportEvents, capture: true })
    window.addEventListener('resize', clearCursor, viewportEvents)
    visualViewport?.addEventListener('scroll', clearCursor, viewportEvents)
    visualViewport?.addEventListener('resize', clearCursor, viewportEvents)
  }
  if (control.paused) return { status: 'user_takeover' }
  const excluded = 'script,style,noscript,template,input,textarea,select,option,[contenteditable],[role="textbox"],[aria-hidden="true"],[hidden]'
  const sensitive = /password|passcode|passwd|otp|token|secret|pin\b|card.?number|cvv|cvc|验证码|密码|密钥|卡号/i
  const compact = (value, length) => String(value || '').replace(/\s+/g, ' ').trim().slice(0, length)
  const protectedFields = 'input[type="password"],input[autocomplete^="cc-"],input[autocomplete="one-time-code"]'
  const sensitiveQueryPath = /(?:^|\/)(?:login|sign-?in|auth|oauth2?|sso|reset(?:-password)?|verify|activate)(?:\/|$)/i
  const destructivePath = /(?:^|\/)(?:logout|signout|delete|remove|unsubscribe|purchase|checkout)(?:\/|$)/i
  const onScreen = rect => rect.width > 0 && rect.height > 0 && rect.bottom > 0 &&
    rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth
  const roots = [document]
  for (let i = 0; i < roots.length && roots.length < 128; i++) {
    for (const node of roots[i].querySelectorAll('*')) {
      if (node.shadowRoot && roots.length < 128) roots.push(node.shadowRoot)
    }
  }
  const queryAll = selector => roots.flatMap(root => Array.from(root.querySelectorAll(selector)))
  function deepHit(x, y) {
    let node = document.elementFromPoint(x, y)
    while (node?.shadowRoot) {
      const inner = node.shadowRoot.elementFromPoint(x, y)
      if (!inner || inner === node) break
      node = inner
    }
    return node
  }
  function blockedAncestor(node) {
    while (node) {
      if (node.closest('[inert],[hidden],[aria-hidden="true"],[aria-disabled="true"],:disabled')) return true
      node = node.getRootNode().host
    }
    return false
  }
  function visible(node) {
    const rect = node.getBoundingClientRect()
    const css = getComputedStyle(node)
    return node !== control.cursor && onScreen(rect) && css.visibility === 'visible' && css.opacity !== '0' &&
      !blockedAncestor(node)
  }
  function showCursor(x, y, pressed = true) {
    const view = viewportBounds()
    if (x < view.left || y < view.top || x >= view.left + view.width || y >= view.top + view.height) {
      control.cursor?.remove()
      return
    }
    if (!control.cursor?.isConnected) {
      const cursor = document.createElement('div')
      cursor.popover = 'manual'
      cursor.style.cssText = 'all:initial;position:fixed;inset:0 auto auto 0;pointer-events:none!important;contain:layout style;width:16px;height:16px;overflow:visible;'
      const root = cursor.attachShadow({ mode: 'closed' })
      const style = document.createElement('style')
      style.textContent = `
        .pointer { position:absolute;left:0;top:0;width:17px;height:22px;background:#bdf63b;
          clip-path:polygon(0 0,100% 66%,58% 70%,75% 94%,54% 100%,37% 74%,0 100%); }
        .tag { position:absolute;left:16px;top:18px;border:1px solid #bdf63b;border-radius:5px;
          padding:1px 4px;background:#202818;color:#e8ffbd;font:bold 10px/1.3 system-ui; }
        .ring { position:absolute;left:-8px;top:-8px;width:14px;height:14px;border:1px solid #7fad20;
          border-radius:50%;animation:ripple .44s ease-out both; }
        @keyframes ripple { from {transform:scale(.7);opacity:1} to {transform:scale(2.8);opacity:0} }
        @media (prefers-reduced-motion:reduce) { .ring {animation:none;opacity:0} }
      `
      const arrow = document.createElement('i')
      arrow.className = 'pointer'
      const label = document.createElement('span')
      label.className = 'tag'
      label.textContent = 'AI'
      root.append(style, arrow, label)
      control.ring = document.createElement('i')
      control.ring.className = 'ring'
      control.cursorRoot = root
      cursor.setAttribute('aria-hidden', 'true')
      cursor.setAttribute('data-easyjob-ai-cursor', '')
      control.cursor = cursor
      document.documentElement.append(cursor)
      // The top layer keeps the fixed origin in the viewport when the page
      // transforms the root element. A manual popover leaves page focus alone.
      cursor.showPopover()
    }
    control.ring.remove()
    if (pressed) control.cursorRoot.append(control.ring)
    const zoom = control.cursor.getBoundingClientRect().width / 16 || 1
    control.cursor.style.transform = `translate(${x / zoom}px,${y / zoom}px)`
  }
  function showCursorAt(node, pressed = true) {
    const rect = node.getBoundingClientRect()
    showCursor(rect.x + rect.width / 2, rect.y + rect.height / 2, pressed)
  }
  function dispatchClick(node, x, y) {
    node.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, composed: true,
      clientX: x, clientY: y, button: 0 }))
  }
  function linkUrl(node) {
    try {
      if (!visible(node) || node.hasAttribute('download')) return null
      const url = new URL(node.href)
      const path = decodeURIComponent(url.pathname)
      if (url.origin !== origin || url.username || url.password || destructivePath.test(path)) return null
      if (url.search) {
        const params = [...url.searchParams]
        if (sensitiveQueryPath.test(path) || params.length > 4 || new Set(url.searchParams.keys()).size !== params.length ||
            !params.every(([key, value]) => /^(?:page|offset|limit|size|id|tab|sort|order)$/i.test(key) &&
              /^[\w-]{1,48}$/.test(value) && !sensitive.test(value) && !destructivePath.test(value))) return null
      }
      return url
    } catch { return null }
  }
  function labelledBy(node) {
    const root = node.getRootNode()
    return (node.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id => root.getElementById(id)?.textContent).filter(Boolean).join(' ').trim()
  }
  function editable(node) {
    return node instanceof HTMLElement && node.isContentEditable && !node.parentElement?.isContentEditable &&
      ['true', 'plaintext-only'].includes(node.contentEditable)
  }
  function linkTarget(node) {
    return (node.getAttribute('target') || document.querySelector('base[target]')?.target || '').toLowerCase()
  }
  function fieldDetails(node) {
    if (!visible(node) || node.matches(':disabled,[readonly],[aria-readonly="true"]') || node.closest(dropdownSelector)) return null
    if ((node.form || node.closest('form'))?.querySelector(protectedFields)) return null
    const type = editable(node) ? 'contenteditable' : node.type
    if (!['text', 'search', 'email', 'tel', 'url', 'number', 'textarea', 'select-one', 'contenteditable',
      'checkbox', 'radio', 'date', 'month', 'week', 'time', 'datetime-local'].includes(type)) return null
    const labels = Array.from(node.labels || [], label => {
      const walker = document.createTreeWalker(label, NodeFilter.SHOW_TEXT)
      const text = []
      while (walker.nextNode()) {
        const item = walker.currentNode
        if (!item.parentElement?.closest(excluded)) text.push(item.data)
      }
      return text.join(' ')
    })
    const placeholder = node.getAttribute('aria-placeholder') || node.getAttribute('data-placeholder') || node.placeholder
    const label = compact(node.getAttribute('aria-label') || labelledBy(node) || labels.join(' ').trim() ||
      placeholder || node.name, 100)
    if (!label || sensitive.test([label, node.name, node.id, node.autocomplete, placeholder].join(' ')) ||
        /cc-|one-time-code|current-password|new-password/i.test(node.autocomplete || '')) return null
    const options = node instanceof HTMLSelectElement ? Array.from(node.options).slice(0, 20)
      .filter(option => !option.disabled && !option.parentElement?.matches('optgroup[disabled]'))
      .map(option => compact(option.label, 60)) : undefined
    const choice = node.type === 'radio' || node.type === 'checkbox'
    const group = choice && node.closest('fieldset')?.querySelector('legend')
    return { label, type, required: node.required, options,
      checked: choice ? node.checked : undefined,
      group: group ? compact(group.innerText, 100) : undefined }
  }
  function fieldFingerprint(node) {
    const details = fieldDetails(node)
    if (details?.type === 'radio' && node.name) {
      return JSON.stringify(['radioGroup', node.name, node.form?.id, node.form?.getAttribute('action')])
    }
    return details && JSON.stringify([details.label, node.getAttribute('name'), details.type])
  }
  function rememberManualEdit(event) {
    if (!event.isTrusted || !control.paused) return
    const target = event.composedPath()[0]
    if (!(target instanceof HTMLElement)) return
    const node = target.closest('input,textarea,select,[contenteditable]') || target
    const key = fieldFingerprint(node)
    if (!key) return
    record.fields.add(node)
    record.edits.add(key)
  }
  function editedByUser(node) {
    return record.fields.has(node) || record.edits.has(fieldFingerprint(node))
  }
  const dropdownSelector = '[role="combobox"],[aria-haspopup="listbox"],.el-select,.ant-select,.arco-select,.n-base-selection'
  const optionSelector = '[role="option"],.el-select-dropdown__item,.ant-select-item-option,.arco-select-option,.n-base-select-option'
  const choiceSelector = '[role="radio"],[role="checkbox"],[role="switch"]'
  const localControlTypes = ['combobox', 'option', 'radio', 'checkbox', 'switch']
  const buttonSelector = `button,input[type="submit"],input[type="button"],[role="button"]:not(a),${dropdownSelector},${choiceSelector}`
  function submissionTarget(node, byKeyboard = false) {
    const form = node.form || node.closest('form')
    const label = compact(node.getAttribute('aria-label') || labelledBy(node) || node.innerText || node.title, 100)
    return { node, label, form, destination: form?.getAttribute('action') ?? '',
      method: form?.getAttribute('method') ?? '', maySubmit: byKeyboard || Boolean(form && node.type === 'submit') ||
        /发送|提交|保存|确认|支付|购买|send|submit|save|confirm|purchase|checkout/i.test(label) }
  }
  function protectSubmission(node, byKeyboard = false) {
    const previous = record.uncertain
    if (!previous) return false
    const current = submissionTarget(node, byKeyboard)
    if (previous.form && current.form) {
      return previous.form === current.form ||
        previous.destination === current.destination && previous.method === current.method
    }
    return previous.node === current.node || Boolean(previous.label && previous.label === current.label) ||
      (previous.maySubmit && (current.maySubmit || !current.label))
  }
  function hitTarget(node) {
    const rect = node.getBoundingClientRect()
    const x = rect.x + rect.width / 2, y = rect.y + rect.height / 2
    const hit = deepHit(x, y)
    return node.contains(hit) ? { hit, x, y } : null
  }
  function formTarget(node, form) {
    return (node.getAttribute('formtarget') || form?.getAttribute('target') || '').toLowerCase()
  }
  function sameOriginAction(destination) {
    if (!destination) return true
    try {
      const url = new URL(destination, document.baseURI)
      return url.origin === origin && !url.username && !url.password
    } catch { return false }
  }
  function buttonDetails(node) {
    if (!visible(node) || node.matches(':disabled') || node.type === 'reset' ||
        node.closest('a,[aria-disabled="true"],.is-disabled,.ant-select-item-option-disabled,.ant-select-disabled,.arco-select-option-disabled,.n-base-select-option--disabled')) return null
    const option = node.matches(optionSelector)
    const dropdown = node.matches(dropdownSelector)
    const choice = node.matches(choiceSelector)
    if (choice && (node.matches('input') || node.querySelector('input[type="checkbox"],input[type="radio"]'))) return null
    if (dropdown && node.querySelector('[role="combobox"]')) return null
    // Some icon-only controls expose their purpose only in a CSS class.
    const sendIcon = node instanceof HTMLButtonElement && node.querySelector('svg') &&
      Array.from(node.classList).some(name => /(?:^|[-_])(?:send|submit)(?:[-_](?:btn|button|icon))?$/i.test(name))
    const placeholder = dropdown && (node.getAttribute('placeholder') ||
      node.querySelector('input[placeholder]')?.getAttribute('placeholder') ||
      node.querySelector('.el-select__placeholder,.ant-select-selection-placeholder,.arco-select-view-input,.n-base-selection-placeholder')?.innerText)
    const fieldLabel = dropdown && node.closest('.el-form-item')?.querySelector('.el-form-item__label')?.innerText
    const label = compact(node.getAttribute('aria-label') || labelledBy(node) || fieldLabel || placeholder || node.title ||
      node.innerText || node.value || node.querySelector('svg title')?.textContent ||
      node.querySelector('img[alt]')?.alt || node.getAttribute('data-testid') || (sendIcon ? '发送' : ''), 100)
    if (!label && node.type !== 'submit' && !node.matches('button,[role="button"]')) return null
    const form = node.form || node.closest('form')
    if (form?.querySelector(protectedFields)) return null
    const localChoice = option || dropdown || choice
    // A file picker elsewhere in a form does not make selecting a field an upload.
    if (form?.querySelector('input[type="file"]') &&
        (!localChoice || (node.form === form && node.type === 'submit'))) return null
    const destination = node.getAttribute('formaction') || form?.getAttribute('action')
    if (!sameOriginAction(destination)) return null
    const target = formTarget(node, form)
    if (target && !['_self', '_blank'].includes(target)) return null
    const menu = option ? node.closest('[role="listbox"]') : null
    if ((option || dropdown || choice) && sensitive.test([label, node.id, node.getAttribute('name'),
      menu?.getAttribute('aria-label')].join(' '))) return null
    const caret = dropdown && node.closest('.el-select')?.querySelector('.el-select__caret')
    const elementMenu = option && node.closest('.el-select-dropdown')
    const expanded = dropdown ? node.getAttribute('aria-expanded') ??
      (caret ? String(caret.classList.contains('is-reverse')) : undefined) : undefined
    return { label: label || (node.type === 'submit' ? '提交表单' : '未命名图标按钮'), type: option ? 'option' : dropdown ? 'combobox' :
      choice ? node.getAttribute('role') : node.type || 'button',
      expanded,
      selected: option ? node.getAttribute('aria-selected') ??
        (node.matches('.el-select-dropdown__item') ? String(node.classList.contains('selected')) : undefined) : undefined,
      singleSelect: option && (elementMenu ? !elementMenu.classList.contains('is-multiple') :
        Boolean(menu && menu.getAttribute('aria-multiselectable') !== 'true')),
      checked: choice ? node.getAttribute('aria-checked') : undefined,
      destination: destination || '', target, method: node.getAttribute('formmethod') || form?.getAttribute('method') || '' }
  }
  function formState(node) {
    const form = node.form || node.closest('form')
    const inputs = form ? Array.from(form.elements) :
      queryAll('input,textarea,select,[contenteditable]').filter(node =>
        visible(node) && (!node.hasAttribute('contenteditable') || editable(node)))
    return inputs.map(field => [field, field.value ?? field.textContent, field.checked])
  }
  function snapshot() {
    const nodes = new Map(), links = [], fields = [], buttons = []
    for (const node of queryAll('a[href]')) {
      if (links.length >= 18) break
      const url = linkUrl(node)
      const label = compact(node.innerText || node.getAttribute('aria-label'), 90)
      if (!url || !label) continue
      const id = 'l' + links.length
      nodes.set(id, { node, href: url.href, label, target: linkTarget(node) })
      links.push({ id, label, path: url.pathname + url.hash })
    }
    for (const node of queryAll('input,textarea,select,[contenteditable]')) {
      if (fields.length >= 12) break
      const field = fieldDetails(node)
      if (!field) continue
      const id = 'f' + fields.length
      nodes.set(id, { node, field: JSON.stringify(field) })
      fields.push({ id, ...field, ...(editedByUser(node) ? { userEdited: true } : {}) })
    }
    // Open menu options can appear after the rest of the form in a portal.
    const candidates = new Set([...queryAll(optionSelector), ...queryAll(buttonSelector)])
    for (const node of candidates) {
      if (buttons.length >= 18) break
      const details = buttonDetails(node)
      if (!details || (details.type === 'option' && !hitTarget(node))) continue
      const id = 'b' + buttons.length
      const localControl = localControlTypes.includes(details.type) && !(node.form && node.type === 'submit')
      nodes.set(id, { node, button: JSON.stringify(details), form: localControl ? null : formState(node) })
      const { label, type, expanded, selected, checked } = details
      buttons.push({ id, label, type, expanded, selected, checked })
    }
    const text = []
    const root = document.querySelector('main,[role="main"]') || document.body
    if (!root) return { status: 'denied' }
    const range = document.createRange()
    let length = 0, visited = 0
    const dialogs = queryAll('dialog[open],[role="dialog"],[role="alertdialog"],[aria-modal="true"],[role="alert"],[role="status"]')
      .filter(node => visible(node) && !root.contains(node))
    const seen = new Set()
    for (const textRoot of [...dialogs, root, ...roots.slice(1)]) {
      const walker = document.createTreeWalker(textRoot, NodeFilter.SHOW_TEXT)
      for (let item; visited < 800 && length < 4200 && (item = walker.nextNode()); visited++) {
        if (seen.has(item)) continue
        seen.add(item)
        const parent = item.parentElement
        if (!parent || parent.closest(excluded) || !visible(parent)) continue
        range.selectNodeContents(item)
        if (!onScreen(range.getBoundingClientRect())) continue
        const value = compact(item.data, 4200 - length)
        if (value) { text.push(value); length += value.length + 1 }
      }
    }
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
    globalThis.easyJobBrowserSnapshot = { id, href: location.href, nodes }
    const scroll = scrollInfo()
    return { status: 'ok', snapshot: { id, origin, path: location.pathname + location.hash,
      title: compact(document.title, 120), links, fields, buttons, ...(scroll ? { scroll } : {}), text: text.join('\n') } }
  }
  function scrollInfo() {
    const isScrollable = node => node instanceof HTMLElement && node.clientHeight >= 48 &&
      node.scrollHeight > node.clientHeight + 1 &&
      /^(auto|scroll|overlay)$/.test(getComputedStyle(node).overflowY) && !node.matches('textarea,select,[contenteditable]')
    let node = deepHit(innerWidth / 2, innerHeight / 2)
    while (node && !isScrollable(node)) node = node.parentElement || node.getRootNode().host
    const doc = document.scrollingElement
    if (!node) {
      node = doc && doc.scrollHeight > doc.clientHeight + 1 ? doc : queryAll('*')
        .filter(item => visible(item) && isScrollable(item))
        .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0]
    }
    if (!node) return undefined
    const max = Math.max(0, Math.round(node.scrollHeight - node.clientHeight))
    const top = Math.min(max, Math.max(0, Math.round(node.scrollTop)))
    return max > 0 ? { top, max, remaining: Math.max(0, max - top) } : undefined
  }
  function captureAllowed() {
    if (queryAll(protectedFields).length) return false
    return !queryAll('iframe,frame').some(node => onScreen(node.getBoundingClientRect()) &&
      (!node.checkVisibility || node.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })))
  }
  function viewportKey() {
    const view = visualViewport
    return JSON.stringify([location.href, innerWidth, innerHeight, scrollX, scrollY, devicePixelRatio,
      view?.width, view?.height, view?.offsetLeft, view?.offsetTop, view?.scale])
  }
  function viewportBounds() {
    const view = visualViewport
    return view ? { left: view.offsetLeft, top: view.offsetTop, width: view.width, height: view.height } :
      { left: 0, top: 0, width: innerWidth, height: innerHeight }
  }
  function nearPoint(rect, x, y) {
    return x >= rect.left - 4 && x <= rect.right + 4 && y >= rect.top - 4 && y <= rect.bottom + 4
  }
  function hitTestSample(x, y) {
    return queryAll('*').flatMap(node => {
      const rect = node.getBoundingClientRect()
      if ((x !== undefined && !nearPoint(rect, x, y)) || !visible(node)) return []
      const style = getComputedStyle(node)
      const key = JSON.stringify([rect.x, rect.y, rect.width, rect.height,
        style.pointerEvents, style.zIndex, style.position, style.clipPath, style.opacity,
        node.matches('html,body,main,[role="main"]') ? null : node.getAttribute('class'),
        node.getAttribute('role'), node.getAttribute('aria-expanded'), node.getAttribute('aria-selected'),
        node.getAttribute('aria-label'), node.getAttribute('href'), node.getAttribute('action'),
        node.getAttribute('formaction'), node.getAttribute('target'), node.getAttribute('formtarget'), node.value, node.checked,
        Array.from(node.childNodes).filter(child => child.nodeType === Node.TEXT_NODE).map(child => child.textContent).join('')])
      return [{ node, rect, key }]
    })
  }
  function samePoint(before, current, x, y) {
    const nearby = before.filter(({ rect }) => nearPoint(rect, x, y))
    return nearby.length === current.length && nearby.every(({ node, key }, i) =>
      node === current[i].node && key === current[i].key)
  }
  if (action.kind === 'clear_dispatch') {
    record.lastDispatch = null
    return { status: 'ok' }
  }
  if (action.kind === 'rearm') return { status: 'ok' }
  if (action.kind === 'observe') return snapshot()
  if (action.kind === 'capture_cleanup') {
    if (control.capture?.id === action.id) {
      control.capture = null
      control.cursor?.style.removeProperty('visibility')
    }
    return { status: 'ok' }
  }
  if (action.kind === 'observe_control') {
    if (action.waitForOptions && !action.final && !queryAll(optionSelector).some(node => visible(node) && hitTarget(node))) {
      return { status: 'options_pending' }
    }
    return snapshot()
  }
  if (action.kind === 'verify_fill') {
    const writes = control.pendingFill
    control.pendingFill = null
    if (!writes || writes.some(({ node, value, choice, rich }) => !node.isConnected ||
        (choice ? node.checked : rich ? node.textContent : node.value) !== value)) return { status: 'partial' }
    return snapshot()
  }
  if (action.kind === 'scroll') {
    if (!Number.isInteger(action.dy) || Math.abs(action.dy) > 1600) return { status: 'denied' }
    const canScroll = node => node && (action.dy < 0 ? node.scrollTop > 0 :
      node.scrollTop < node.scrollHeight - node.clientHeight - 1)
    const scrollable = node => node instanceof HTMLElement && canScroll(node) && node.clientHeight >= 48 &&
      /^(auto|scroll|overlay)$/.test(getComputedStyle(node).overflowY) && !node.matches('textarea,select,[contenteditable]')
    let node = deepHit(innerWidth / 2, innerHeight / 2)
    while (node && !scrollable(node)) node = node.parentElement || node.getRootNode().host
    node ||= canScroll(document.scrollingElement) ? document.scrollingElement : queryAll('*')
      .filter(item => visible(item) && scrollable(item))
      .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0]
    if (!node) return { status: 'no_change' }
    const before = node.scrollTop
    node.scrollBy({ top: action.dy, behavior: 'instant' })
    if (before === node.scrollTop) return { status: 'no_change' }
    control.cursor?.remove()
    return snapshot()
  }
  if (['capture_start', 'capture_check', 'capture_finish'].includes(action.kind)) {
    if (!captureAllowed()) return { status: 'sensitive_viewport' }
    if (action.kind === 'capture_check') return { status: 'ok' }
    if (action.kind === 'capture_start') {
      if (control.cursor) control.cursor.style.visibility = 'hidden'
      control.capture = { id: action.id, viewport: viewportKey(), start: hitTestSample() }
      const shot = control.capture
      setTimeout(() => { if (control.capture === shot) control.capture = null }, 20000)
    } else {
      const shot = control.capture
      if (shot?.id === action.id) control.cursor?.style.removeProperty('visibility')
      if (shot?.id !== action.id || shot.viewport !== viewportKey()) return { status: 'stale_snapshot' }
      shot.end = hitTestSample()
    }
    return { status: 'ok' }
  }
  if (action.kind === 'click_at') {
    const shot = control.capture
    control.capture = null
    if (!captureAllowed()) return { status: 'sensitive_viewport' }
    if (shot?.id !== action.shotId || !shot.end || shot.viewport !== viewportKey() ||
        ![action.x, action.y].every(n => Number.isFinite(n) && n >= 0 && n < 1)) {
      return { status: 'stale_snapshot' }
    }
    const view = viewportBounds()
    const x = view.left + action.x * view.width, y = view.top + action.y * view.height
    const nearby = hitTestSample(x, y)
    if (!samePoint(shot.start, nearby, x, y) || !samePoint(shot.end, nearby, x, y)) return { status: 'stale_snapshot' }
    const hit = deepHit(x, y)
    if (!hit || !visible(hit) || blockedAncestor(hit) || hit.closest('input[type="file"],a[download]')) return { status: 'denied' }
    const link = hit.closest('a[href]')
    if (link) {
      try {
        const url = new URL(link.href, location.href)
        if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return { status: 'denied' }
      } catch { return { status: 'denied' } }
    }
    const submitter = hit.closest('button,input,[role="button"]') || hit
    const form = submitter.form || submitter.closest('form')
    const expectsPopup = link?.target === '_blank' || formTarget(submitter, form) === '_blank'
    const field = hit.closest('input,textarea,select,[contenteditable],label')
    if (field && editedByUser(field.control || field)) return { status: 'user_edited_field' }
    const local = hit.closest(`${optionSelector},${dropdownSelector},${choiceSelector}`)
    const effectDispatched = !link && !local
    if (effectDispatched && protectSubmission(submitter)) return { status: 'submission_unconfirmed' }
    if (effectDispatched) record.lastDispatch = submissionTarget(submitter)
    globalThis.easyJobBrowserSnapshot = null
    showCursor(x, y)
    for (const type of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) {
      const EventType = type.startsWith('pointer') ? PointerEvent : MouseEvent
      hit.dispatchEvent(new EventType(type, { bubbles: true, composed: true, clientX: x, clientY: y, button: 0, pointerType: 'mouse' }))
    }
    // Preserve coordinates for canvas/custom widgets. Dispatching click also
    // invokes native button/link activation (including submit and target=_blank).
    dispatchClick(hit, x, y)
    return { status: 'clicked', expectsPopup, effectDispatched }
  }
  const saved = globalThis.easyJobBrowserSnapshot
  if (!saved || saved.id !== action.snapshotId || saved.href !== location.href) return { status: 'stale_snapshot' }
  if (action.kind === 'keypress') {
    const entry = saved.nodes.get(action.elementId)
    const node = entry?.node
    const codes = { Enter: 13, Escape: 27, ArrowUp: 38, ArrowDown: 40 }
    if (!Object.hasOwn(codes, action.key)) return { status: 'denied' }
    if (!node?.isConnected || !visible(node) || !hitTarget(node)) return { status: 'stale_snapshot' }
    const details = entry.field ? fieldDetails(node) : entry.button ? buttonDetails(node) : null
    if (!details || JSON.stringify(details) !== (entry.field || entry.button)) return { status: 'stale_snapshot' }
    // Restrict keyboard interaction to observed controls. Synthetic keys reach
    // framework listeners but are not trusted OS input; always observe the result.
    const form = node.form || node.closest('form')
    if (form?.querySelector(`input[type="file"],${protectedFields}`) ||
        !sameOriginAction(node.getAttribute('formaction') || form?.getAttribute('action'))) return { status: 'denied' }
    const target = formTarget(node, form)
    if (target && !['_self', '_blank'].includes(target)) return { status: 'denied' }
    if (entry.form) {
      const current = formState(node)
      if (current.length !== entry.form.length || current.some((row, i) => row.some((value, j) => value !== entry.form[i][j]))) return { status: 'stale_snapshot' }
    }
    const effectDispatched = action.key === 'Enter'
    if (effectDispatched && protectSubmission(node, true)) return { status: 'submission_unconfirmed' }
    if (!effectDispatched && editedByUser(node)) return { status: 'user_edited_field' }
    if (effectDispatched) record.lastDispatch = submissionTarget(node, true)
    node.focus()
    showCursorAt(node, false)
    globalThis.easyJobBrowserSnapshot = null
    const init = { key: action.key, code: action.key, keyCode: codes[action.key], which: codes[action.key],
      bubbles: true, cancelable: true, composed: true }
    node.dispatchEvent(new KeyboardEvent('keydown', init))
    node.dispatchEvent(new KeyboardEvent('keyup', init))
    return { status: 'clicked', expectsPopup: target === '_blank', effectDispatched }
  }
  if (action.kind === 'click') {
    const entry = saved.nodes.get(action.elementId)
    const url = entry?.node instanceof HTMLAnchorElement && linkUrl(entry.node)
    if (!url || url.href !== entry.href || linkTarget(entry.node) !== entry.target ||
        compact(entry.node.innerText || entry.node.getAttribute('aria-label'), 90) !== entry.label) {
      return { status: 'stale_snapshot' }
    }
    const point = hitTarget(entry.node)
    if (!point) return { status: 'stale_snapshot' }
    showCursor(point.x, point.y)
    if (entry.target === '_blank') return { status: 'open_link', url: url.href }
    if (url.pathname === location.pathname && url.search === location.search) {
      location.hash = url.hash
      return snapshot()
    }
    setTimeout(() => { if (!control.paused && Date.now() < deadline && location.href === saved.href) location.assign(url.href) }, 0)
    return { status: 'navigating' }
  }
  if (action.kind === 'press') {
    const entry = saved.nodes.get(action.elementId)
    const node = entry?.node
    const details = node?.isConnected && buttonDetails(node)
    if (!details || !entry.button) return { status: 'stale_snapshot' }
    const prior = JSON.parse(entry.button)
    if (!entry.form && details.type === 'combobox' && details.expanded === 'true' &&
        prior.type === details.type && prior.label === details.label) {
      return { ...snapshot(), status: 'dropdown_already_open' }
    }
    if (JSON.stringify(details) !== entry.button) {
      return { status: 'stale_snapshot' }
    }
    if (!entry.form && details.singleSelect && details.selected === 'true') {
      return { ...snapshot(), status: 'option_already_selected' }
    }
    if (entry.form) {
      const current = formState(node)
      if (current.length !== entry.form.length ||
          current.some((row, index) => row.some((value, i) => value !== entry.form[index][i]))) {
        return { status: 'stale_snapshot' }
      }
    }
    const point = hitTarget(node)
    if (!point) return { status: 'stale_snapshot' }
    const localControl = !entry.form && localControlTypes.includes(details.type)
    if (!localControl && protectSubmission(node)) return { status: 'submission_unconfirmed' }
    globalThis.easyJobBrowserSnapshot = null
    showCursor(point.x, point.y)
    if (localControl) {
      dispatchClick(point.hit, point.x, point.y)
      return { status: 'observe_control', controlType: details.type }
    }
    record.lastDispatch = submissionTarget(node)
    dispatchClick(node, point.x, point.y)
    return { status: 'clicked', expectsPopup: details.target === '_blank', effectDispatched: true }
  }
  if (action.kind !== 'fill' || !Array.isArray(action.fields) || action.fields.length < 1 || action.fields.length > 6 ||
      new Set(action.fields.map(item => item.elementId)).size !== action.fields.length) return { status: 'denied' }
  const writes = []
  for (const item of action.fields) {
    const entry = saved.nodes.get(item.elementId)
    const node = entry?.node
    if (!node?.isConnected || !entry.field || JSON.stringify(fieldDetails(node)) !== entry.field ||
        typeof item.text !== 'string' || item.text.length > 500) return { status: 'stale_snapshot' }
    if (editedByUser(node)) return { status: 'user_edited_field' }
    let value = item.text
    const choice = node.type === 'radio' || node.type === 'checkbox'
    if (choice) {
      if (!['true', 'false'].includes(value) || (node.type === 'radio' && value !== 'true')) return { status: 'denied' }
      value = value === 'true'
      if (node.type === 'radio' && node.name && writes.some(write =>
        write.node.type === 'radio' && write.node.name === node.name && write.node.form === node.form)) {
        return { status: 'denied' }
      }
    } else if (node instanceof HTMLSelectElement) {
      const options = Array.from(node.options).slice(0, 20).filter(option => !option.disabled &&
        !option.parentElement?.matches('optgroup[disabled]') && compact(option.label, 60) === value)
      if (options.length !== 1) return { status: 'stale_snapshot' }
      value = options[0].value
    } else if (['date', 'month', 'week', 'time', 'datetime-local'].includes(node.type)) {
      const test = node.cloneNode(false)
      test.value = value
      if (test.value !== value || test.validity.rangeUnderflow || test.validity.rangeOverflow ||
          test.validity.stepMismatch || test.validity.valueMissing) return { status: 'denied' }
    } else if ((node.maxLength >= 0 && value.length > node.maxLength) ||
        (node.type === 'number' && value && !Number.isFinite(Number(value)))) return { status: 'denied' }
    writes.push({ node, value, choice, rich: editable(node), field: entry.field })
  }
  for (const { node, value, choice, rich, field } of writes) {
    if (control.paused || !node.isConnected || JSON.stringify(fieldDetails(node)) !== field) return { status: 'partial' }
    if (choice) {
      if (node.checked !== value) {
        const point = hitTarget(node)
        if (point?.hit !== node) return { status: 'partial' }
        showCursor(point.x, point.y)
        dispatchClick(node, point.x, point.y)
      }
      if (node.checked !== value) return { status: 'partial' }
      continue
    }
    if (rich) {
      if (node.textContent === value) continue
      showCursorAt(node, false)
      const event = { bubbles: true, composed: true, data: value, inputType: 'insertReplacementText' }
      if (!node.dispatchEvent(new InputEvent('beforeinput', { ...event, cancelable: true }))) return { status: 'partial' }
      node.textContent = value
      node.dispatchEvent(new InputEvent('input', event))
      continue
    }
    if (node.value === value) continue
    showCursorAt(node, false)
    const prototype = node instanceof HTMLSelectElement ? HTMLSelectElement.prototype :
      node instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
    Object.getOwnPropertyDescriptor(prototype, 'value').set.call(node, value)
    node.dispatchEvent(new Event('input', { bubbles: true, composed: true }))
    node.dispatchEvent(new Event('change', { bubbles: true, composed: true }))
    if (node.value !== value) return { status: 'partial' }
  }
  globalThis.easyJobBrowserSnapshot = null
  control.pendingFill = writes
  return { status: 'verify_fill' }
}

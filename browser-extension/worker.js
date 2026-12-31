importScripts('page-actions.js')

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

function refreshControlIndicator(retriesRemaining = 3) {
  indicatorUpdate = indicatorUpdate.then(async () => {
    const session = active
    // Only manage tabs we grouped ourselves. A user may have named another group identically.
    const { controlGroup } = await chrome.storage.local.get('controlGroup')
    const previous = new Set(controlGroup?.tabIds ?? [controlGroup?.tabId])
    const group = controlGroup && await chrome.tabGroups.get(controlGroup.groupId).catch(() => null)
    const owned = group?.title === CONTROL_GROUP_TITLE && group.color === 'purple'
    const tabs = await chrome.tabs.query({})
    const windowId = session?.windowId ?? tabs.find(t => t.id === session?.tabId)?.windowId
    const targets = session?.ready && active === session && Date.now() < session.expires
      ? tabs.filter(t => t.windowId === windowId && !t.pinned && session.navigationOrigins.has(t.id) &&
          usableTab(t, session) && (t.groupId === chrome.tabGroups.TAB_GROUP_ID_NONE ||
            (owned && t.groupId === group.id && previous.has(t.id))))
      : []
    const ids = targets.map(t => t.id)
    const remove = owned ? tabs.filter(t => t.groupId === group.id && previous.has(t.id) && !ids.includes(t.id)) : []
    if (remove.length) await chrome.tabs.ungroup(remove.map(t => t.id))
    if (!ids.length) {
      await chrome.storage.local.remove('controlGroup')
      return
    }
    const additions = targets.filter(t => t.groupId === chrome.tabGroups.TAB_GROUP_ID_NONE).map(t => t.id)
    if (additions.length === ids.length) {
      const groupId = await chrome.tabs.group({ tabIds: ids, createProperties: { windowId } })
      try {
        await chrome.tabGroups.update(groupId, { title: CONTROL_GROUP_TITLE, color: 'purple' })
        await chrome.storage.local.set({ controlGroup: { tabIds: ids, groupId } })
      } catch (error) {
        await chrome.tabs.ungroup(ids).catch(() => {})
        throw error
      }
    } else {
      if (additions.length) await chrome.tabs.group({ tabIds: additions, groupId: group.id })
      await chrome.storage.local.set({ controlGroup: { tabIds: ids, groupId: group.id } })
    }
  }).catch(error => {
    const message = error?.message || String(error)
    console.warn('Could not update EasyJob control marker:', message)
    if (retriesRemaining > 0 && /cannot be edited right now/i.test(message)) {
      setTimeout(() => refreshControlIndicator(retriesRemaining - 1), 500)
    }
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

function trustedSite(sender) {
  if (!sender) return
  const site = httpUrl(sender.url)
  if ((sender.frameId !== undefined && sender.frameId !== 0) || !site) return
  if (DEPLOYMENT_ORIGIN ? site.origin !== DEPLOYMENT_ORIGIN :
      site.protocol !== 'http:' || !['localhost', '127.0.0.1'].includes(site.hostname)) return
  return site
}

// A tab-scoped liveness channel. Never request permissions or attach an action session here.
chrome.runtime.onConnectExternal.addListener(port => {
  const site = trustedSite(port.sender)
  if (!site || port.name !== 'easyjob-browser-presence-v1' || port.sender.tab?.incognito ||
      !Number.isInteger(port.sender.tab?.id)) return port.disconnect()
  let socket
  const stop = () => {
    clearTimeout(timeout)
    socket?.close()
    port.disconnect()
  }
  const timeout = setTimeout(stop, 10000)
  port.onDisconnect.addListener(() => {
    clearTimeout(timeout)
    socket?.close()
  })
  port.onMessage.addListener(message => {
    if (socket || typeof message?.ticket !== 'string' || !TICKET.test(message.ticket)) return stop()
    const endpoint = new URL('/api/agent/browser/ws', site.origin)
    endpoint.protocol = endpoint.protocol === 'https:' ? 'wss:' : 'ws:'
    socket = new WebSocket(endpoint)
    socket.onopen = () => socket.send(JSON.stringify({ type: 'presence', version: 1, ticket: message.ticket }))
    socket.onclose = stop
    socket.onmessage = event => {
      try {
        const frame = JSON.parse(event.data)
        if (frame.type === 'heartbeat') return socket.send(JSON.stringify({ type: 'ack' }))
        if (frame.type !== 'presence_ready' || !TICKET.test(frame.presenceId)) return stop()
        clearTimeout(timeout)
        port.postMessage({ presenceId: frame.presenceId })
      } catch { stop() }
    }
  })
})

chrome.runtime.onMessageExternal.addListener((message, sender, reply) => {
  const site = trustedSite(sender)
  if (!site) return
  if (message?.type === 'easyjob-browser-permission') {
    if (sender.tab?.incognito) { reply({ accepted: false, reason: 'unavailable' }); return }
    // The request branch is called directly from the authorization card's click.
    const permission = message.interactive === true ? chrome.permissions.request(WEB_ACCESS) : chrome.permissions.contains(WEB_ACCESS)
    permission.then(granted => reply({ accepted: granted, reason: granted ? undefined : 'permission_required' }))
      .catch(() => reply({ accepted: false, reason: 'unavailable' }))
    return true
  }
  if (message?.type === 'easyjob-browser-takeover') {
    const session = active
    const accepted = Boolean(session?.scoped && session.ready && session.site === site.origin && session.runId &&
      session.id === message.sessionId && !sender.tab?.incognito)
    if (accepted) pauseBrowser(session)
    reply({ accepted })
    return
  }
  if (!['easyjob-browser-authorize', 'easyjob-browser-connect'].includes(message?.type) ||
      typeof message.ticket !== 'string' || !TICKET.test(message.ticket)) return
  if (authorizing || sender.tab?.incognito) {
    reply({ accepted: false, reason: 'unavailable' })
    return
  }
  authorizing = true
  const silent = message.type === 'easyjob-browser-connect'
  // Only the interactive path calls request, before any async work.
  const permission = silent ? chrome.permissions.contains(WEB_ACCESS) : chrome.permissions.request(WEB_ACCESS)
  permission.then(async granted => {
    if (!granted || !await chrome.permissions.contains(WEB_ACCESS)) {
      reply({ accepted: false, reason: silent ? 'permission_required' : 'denied' })
      return
    }
    if (active) stop(active)
    await connectBrowser(sender.tab, site.origin, message.ticket, silent || message.scoped === true)
    reply({ accepted: true })
  }).catch(() => {
    reply({ accepted: false, reason: 'unavailable' })
  }).finally(() => { authorizing = false })
  return true
})

chrome.action.onClicked.addListener(() => {
  if (active) stop(active)
  else badge('', '在 EasyJob 聊天中允许浏览器任务后连接')
})

async function connectBrowser(tab, origin, ticket, scoped) {
  const endpoint = new URL('/api/agent/browser/ws', origin)
  endpoint.protocol = endpoint.protocol === 'https:' ? 'wss:' : 'ws:'
  const session = { socket: null, site: origin, tabId: null, origin: null, expires: Date.now() + 600000,
    documentId: null, shot: null, busy: false, receipts: new Map(), tabs: new Map(), navigationOrigins: new Map(),
    controlId: crypto.randomUUID(), scoped, windowId: tab?.windowId, allowedOrigins: new Set(), targets: new Map() }
  const initial = scoped ? null : (await chrome.tabs.query(Number.isInteger(tab?.windowId) ?
    { windowId: tab.windowId } : { currentWindow: true })).filter(item => usableTab(item, session))
    .sort((left, right) => (right.lastAccessed || 0) - (left.lastAccessed || 0))[0]
  if (initial) {
    session.navigationOrigins.set(initial.id, httpUrl(initial.url).origin)
    selectTab(session, initial)
  }
  const socket = session.socket = new WebSocket(endpoint)
  active = session
  badge('连接', '正在连接 EasyJob')
  socket.onopen = async () => {
    const { visionEnabled } = await chrome.storage.local.get('visionEnabled')
    if (active === session) socket.send(JSON.stringify({
      type: 'hello', version: 1, ticket, vision: visionEnabled === true, multiTab: true, runFinished: true,
      browserResume: true, browserWait: true, browserScoped: scoped,
    }))
  }
  socket.onclose = () => stop(session, session.ready ? undefined : '连接被拒绝或票据过期，请回 EasyJob 聊天页重新连接')
  socket.onerror = () => stop(session, '无法连接 EasyJob，请检查聊天页是否正常，再重新连接')
  socket.onmessage = event => { void receive(session, event.data) }
}

chrome.tabs.onRemoved.addListener(tabId => {
  active?.tabs.delete(tabId)
  active?.navigationOrigins.delete(tabId)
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
  if (active?.navigationOrigins.has(tabId) && (info.url || info.status === 'complete')) refreshControlIndicator()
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
      if (session.scoped !== (command.scoped === true)) { stop(session); return }
      session.id = command.sessionId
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
        session.lastObservation = null
        session.tabs.clear()
        if (!session.scoped) session.navigationOrigins.clear()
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

function usableTab(tab, session, { allowNewOrigin = false } = {}) {
  const url = httpUrl(tab?.url)
  const pinned = session.navigationOrigins.get(tab?.id)
  return tab && Number.isInteger(tab.id) && !tab.incognito && url && url.origin !== session.site &&
    (!session.scoped || pinned === url.origin && session.allowedOrigins.has(url.origin)) &&
    (allowNewOrigin || !pinned || pinned === url.origin) ? tab : null
}

function originChange(session, tab) {
  const origin = httpUrl(tab?.url)?.origin
  if (session.scoped && origin && origin !== session.site && session.navigationOrigins.has(tab.id) &&
      session.navigationOrigins.get(tab.id) !== origin) {
    session.redirect = { tabId: tab.id, origin }
    return { status: 'origin_confirmation', targetOrigin: origin }
  }
  return null
}

function selectTab(session, tab, expectedOrigin = httpUrl(tab?.url)?.origin) {
  if (session.tabId !== tab?.id) clearPageControl(session)
  session.tabId = tab?.id ?? null
  session.origin = expectedOrigin ?? null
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

async function observeTab(session, tabId, deadline, selectOnSuccess = false) {
  const source = session.tabId
  const controlId = session.controlId
  const currentRun = () => active === session && session.tabId === source && session.controlId === controlId
  if (!selectOnSuccess && source !== tabId) return { status: 'tab_unavailable' }
  while (currentRun() && Date.now() + 150 < deadline) {
    const tab = await getTab(tabId)
    if (!tab || !currentRun()) break
    if (tab.status === 'complete' && !tab.pendingUrl) {
      if (!usableTab(tab, session)) return originChange(session, tab) || { status: 'denied' }
      const origin = httpUrl(tab.url).origin
      const result = await inject(session, { kind: 'observe' }, deadline, null, { tabId, origin })
      if (!currentRun()) break
      if (session.paused || result.status === 'user_takeover') return { status: 'user_takeover' }
      if (result.snapshot) {
        if (selectOnSuccess) selectTab(session, tab, origin)
        session.origin = origin
        session.documentId = result.documentId
        session.lastObservation = observationKey(result)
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
    const current = await getTab(tabId)
    const tab = usableTab(current, session)
    if (!tab || session.tabId !== tabId) return originChange(session, current) || { status: 'tab_unavailable' }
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
  if (session.popup !== popup) return null
  session.popup = null
  session.navigationOrigins.set(child.id, popup.origin)
  const observed = await observeTab(session, child.id, deadline, true)
  if (observed.status === 'ok') return { ...observed, status: 'opened_tab' }
  return ['user_takeover', 'origin_confirmation'].includes(observed.status) ? observed : { status: 'clicked' }
}

// Reuse only tabs already held by this session. Never adopt an unrelated user tab on open.
async function taskTab(session, url, parent, deadline) {
  const windowId = parent?.windowId ?? session.windowId
  const tabs = await chrome.tabs.query(Number.isInteger(windowId) ? { windowId } : {})
  const matches = tabs.filter(tab => session.navigationOrigins.get(tab.id) === url.origin &&
    !tab.incognito && !tab.pinned && httpUrl(tab.pendingUrl || tab.url)?.href === url.href)
  if (active !== session || session.paused || Date.now() >= deadline) return null
  const existing = matches.find(tab => tab.id === session.tabId) ?? matches[0]
  if (existing) return existing
  const tab = await chrome.tabs.create({ url: url.href, active: false,
    ...(Number.isInteger(windowId) ? { windowId } : {}), ...(parent ? { openerTabId: parent.id } : {}) })
  session.navigationOrigins.set(tab.id, url.origin)
  return tab
}

async function grantTarget(session, action, deadline) {
  const url = httpUrl(action.url)
  if (!session.scoped || !url || url.origin !== action.origin || url.origin === session.site) return { status: 'denied' }
  const useCurrent = url.href === url.origin + '/'
  const candidate = useCurrent && session.redirect?.origin === url.origin
    ? session.redirect.tabId : session.targets.get(url.origin)
  let tab = await getTab(candidate)
  if (active !== session || session.paused || Date.now() >= deadline) return { status: 'denied' }
  const tabUrl = httpUrl(tab?.pendingUrl || tab?.url)
  if (tabUrl?.origin !== url.origin || (!useCurrent && tabUrl.href !== url.href)) {
    const inTaskWindow = Number.isInteger(session.windowId)
    const backgroundTabs = inTaskWindow
      ? await chrome.tabs.query({ windowId: session.windowId, active: false })
      : []
    // Only consider the approved URL. Other tabs on the same site can be unrelated conversations.
    const existing = backgroundTabs.find(candidate => !candidate.incognito && !candidate.pinned &&
      httpUrl(candidate.url)?.href === url.href &&
      (!candidate.pendingUrl || httpUrl(candidate.pendingUrl)?.href === url.href))
    if (active !== session || session.paused || Date.now() >= deadline) return { status: 'denied' }
    tab = existing ?? await chrome.tabs.create({ url: url.href, active: false,
      ...(inTaskWindow ? { windowId: session.windowId } : {}) })
  }
  if (active !== session || session.paused || Date.now() >= deadline) return { status: 'denied' }
  session.redirect = null
  session.allowedOrigins.add(url.origin)
  session.targets.set(url.origin, tab.id)
  session.navigationOrigins.set(tab.id, url.origin)
  selectTab(session, tab, url.origin)
  return { status: 'ok' }
}

async function operate(session, command) {
  const action = command.action
  if (active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
  if (action.kind === 'focus_tab' || action.kind === 'resume') {
    const current = await getTab(session.tabId)
    if (active !== session || Date.now() >= command.deadlineMs) return { status: 'tab_unavailable' }
    const tab = usableTab(current, session, { allowNewOrigin: true })
    if (action.kind === 'focus_tab') {
      // Bringing a task tab to the foreground is a user action and does not read its origin.
      if (!tab && !(session.scoped && current && session.navigationOrigins.has(current.id))) return { status: 'tab_unavailable' }
      await chrome.tabs.update(current.id, { active: true })
      if (active === session) await chrome.windows.update(current.windowId, { focused: true })
      return { status: 'ok' }
    }
    if (!session.paused || command.runId !== session.runId || action.pauseId !== session.pauseId) return { status: 'denied' }
    if (!tab) {
      const changed = originChange(session, current)
      if (!changed) return { status: 'tab_unavailable' }
      session.paused = false
      session.pauseId = null
      return changed
    }
    const previousControlId = session.controlId
    session.controlId = crypto.randomUUID()
    session.navigationOrigins.set(tab.id, httpUrl(tab.url).origin)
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
  if (action.kind === 'grant_target') return grantTarget(session, action, command.deadlineMs)
  if (action.kind === 'handover') {
    if (!session.browserResume || !Number.isInteger(session.tabId)) return { status: 'denied' }
    clearPageControl(session)
    return { status: 'user_takeover' }
  }
  if (action.kind !== 'click_at' && session.captureTarget) {
    session.shot = null
    await releaseCapture(session)
  }
  if (action.kind === 'discard_capture') return { status: 'ok' }
  if (action.kind === 'observe') {
    const opened = await followPopup(session, command.deadlineMs)
    if (opened) return opened
    if (session.scoped && session.navigationOrigins.has(session.tabId)) {
      return observeTab(session, session.tabId, command.deadlineMs)
    }
  }
  if (action.kind === 'tabs') {
    const tabs = (await chrome.tabs.query({})).filter(tab => usableTab(tab, session)).slice(0, 24)
    session.tabs = new Map(tabs.map(tab => [tab.id, httpUrl(tab.url).origin]))
    return { status: 'ok', snapshot: { tabs: tabs.map(tab => ({
      id: tab.id, title: String(tab.title || '').slice(0, 100), origin: httpUrl(tab.url).origin,
      selected: tab.id === session.tabId,
    })) } }
  }
  if (action.kind === 'open' || action.kind === 'switch') {
    let tab
    if (action.kind === 'open') {
      const url = httpUrl(action.url)
      if (!url || url.origin === session.site || session.scoped && !session.allowedOrigins.has(url.origin)) return { status: 'denied' }
      const parent = await getTab(session.tabId)
      if (session.paused) return { status: 'user_takeover' }
      if (active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
      tab = await taskTab(session, url, parent, command.deadlineMs)
      if (!tab) return { status: session.paused ? 'user_takeover' : 'denied' }
    } else {
      tab = session.tabs.has(action.tabId) && usableTab(await getTab(action.tabId), session)
      if (!tab || session.tabs.get(action.tabId) !== httpUrl(tab.url).origin ||
          active !== session || Date.now() >= command.deadlineMs) return { status: 'denied' }
      session.navigationOrigins.set(tab.id, httpUrl(tab.url).origin)
    }
    return observeTab(session, tab.id, command.deadlineMs, true)
  }
  const tab = await getTab(session.tabId)
  const current = usableTab(tab, session)
  if (!current) return originChange(session, tab) || { status: 'tab_unavailable' }
  const currentOrigin = httpUrl(current.url).origin
  if (!session.navigationOrigins.has(current.id)) session.navigationOrigins.set(current.id, currentOrigin)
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
  const sourceTab = session.tabId
  if (scoped && !session.documentId) {
    const observed = await observeTab(session, sourceTab, command.deadlineMs)
    if (['user_takeover', 'origin_confirmation'].includes(observed.status)) return observed
    return observed.snapshot ? { ...observed, status: 'stale_snapshot' } : { status: 'stale_snapshot' }
  }
  const canOpenTab = ['press', 'keypress', 'click_at'].includes(action.kind)
  if (canOpenTab) {
    const tabs = await chrome.tabs.query({})
    session.popup = { source: sourceTab, origin: session.origin, children: new Set(), known: new Set(tabs.map(tab => tab.id)),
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
    const tab = await taskTab(session, url, current, command.deadlineMs)
    if (!tab) return { status: session.paused ? 'user_takeover' : 'denied' }
    const observed = await observeTab(session, tab.id, command.deadlineMs, true)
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
  if (result.status === 'stale_snapshot' && scoped) {
    const refreshed = session.documentId
      ? await inject(session, { kind: 'observe' }, command.deadlineMs, session.documentId)
      : null
    if (refreshed?.snapshot) {
      result = { ...refreshed, status: 'stale_snapshot' }
    } else {
      const observed = await observeTab(session, sourceTab, command.deadlineMs)
      if (['user_takeover', 'origin_confirmation'].includes(observed.status)) return observed
      if (observed.snapshot) return { ...observed, status: 'stale_snapshot' }
    }
  }
  if (result.status === 'clicked' && canOpenTab) {
    const takeover = () => ({ status: 'user_takeover', ...(result.effectDispatched && session.browserResume ? { effectUnknown: true } : {}) })
    const popupDeadline = Math.min(command.deadlineMs - 200, session.popup?.until ?? 0,
      Date.now() + (result.expectsPopup ? 2200 : 450))
    while (active === session && !session.paused && Date.now() < popupDeadline) {
      const opened = await followPopup(session, command.deadlineMs)
      if (opened?.status === 'user_takeover') return takeover()
      if (opened) return opened.status === 'origin_confirmation' && result.effectDispatched
        ? { ...opened, effectUnknown: true } : opened
      await new Promise(resolve => setTimeout(resolve, 90))
    }
    if (session.paused) return takeover()
    const observed = await observeTab(session, sourceTab, command.deadlineMs)
    if (observed.status === 'user_takeover') return takeover()
    if (observed.status === 'origin_confirmation' && result.effectDispatched) return { ...observed, effectUnknown: true }
    if (observed.status === 'ok' && result.effectDispatched && observed.snapshot.documentId === result.documentId) {
      const settled = await inject(session, { kind: 'clear_dispatch' }, command.deadlineMs, result.documentId)
      if (settled.status === 'user_takeover') return takeover()
    }
    return ['ok', 'origin_confirmation'].includes(observed.status) ? observed : { status: 'clicked' }
  }
  if (canOpenTab && result.status !== 'ok') session.popup = null
  if (result.status === 'navigating') {
    const before = result.documentId
    let nextDocument = false
    while (active === session && Date.now() + 350 < command.deadlineMs) {
      await new Promise(resolve => setTimeout(resolve, 200))
      const tab = await getTab(session.tabId)
      if (!tab) return { status: 'denied' }
      if (tab.status === 'complete') {
        if (!usableTab(tab, session)) return originChange(session, tab) || { status: 'denied' }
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

async function inject(session, action, deadline, documentId = null, target = session) {
  if (active !== session || Date.now() >= deadline) return { status: 'denied' }
  if (session.paused) return { status: 'user_takeover' }
  const controlId = session.controlId
  try {
    const [entry] = await chrome.scripting.executeScript({
      target: { tabId: target.tabId, ...(documentId ? { documentIds: [documentId] } : { frameIds: [0] }) },
      func: pageAction, args: [target.origin, action, deadline, controlId, session.runId ?? null],
    })
    if (active !== session || session.controlId !== controlId) return { status: 'denied' }
    const result = { ...entry.result, documentId: entry.documentId }
    if (result.snapshot && target === session && !action.sampling) session.lastObservation = observationKey(result)
    return result
  } catch {
    return { status: documentId ? 'stale_snapshot' : 'denied' }
  }
}

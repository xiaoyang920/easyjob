import { ensureAccessToken, openAuthenticatedSocket, recoverAccessToken } from './authSession'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from './eventBus'

type Listener = (event: any) => void
const listeners = new Set<Listener>()
let socket: WebSocket | null = null
let generation = 0
let connecting = false
let failures = 0
let rejectedToken: string | null = null
let attemptedPolicyRecovery = false
let handshakeFailures = 0
let retry: ReturnType<typeof setTimeout> | undefined
let heartbeat: ReturnType<typeof setInterval> | undefined
let onlineUsers: Set<string> | null = null

function emit(event: any) {
  for (const listener of listeners) {
    try { listener(event) } catch { /* One page must not stop the shared transport. */ }
  }
}

function close() {
  generation++
  connecting = false
  failures = 0
  rejectedToken = null
  attemptedPolicyRecovery = false
  handshakeFailures = 0
  clearTimeout(retry)
  retry = undefined
  clearInterval(heartbeat)
  const prior = socket
  socket = null
  onlineUsers = null
  if (prior) {
    prior.onclose = null
    prior.close()
    emit({ type: 'disconnected' })
  }
}

function canConnect() {
  return listeners.size > 0 && navigator.onLine !== false && !!localStorage.getItem('token')
}

function scheduleRetry() {
  if (!canConnect() || retry !== undefined) return
  const ceiling = Math.min(30_000, 1_000 * 2 ** Math.min(failures++, 5))
  retry = setTimeout(() => { retry = undefined; void connect() }, ceiling * (0.8 + Math.random() * 0.2))
}

async function connect() {
  if (!canConnect() || connecting || socket || retry !== undefined) return
  const run = generation
  const user = localStorage.getItem('userId')
  connecting = true
  try {
    const token = rejectedToken ? await recoverAccessToken(rejectedToken, user) : await ensureAccessToken()
    if (run !== generation || !canConnect()) return
    if (!token) {
      scheduleRetry()
      return
    }
    rejectedToken = null
    const transport = openAuthenticatedSocket('/ws/chat', token)
    socket = transport
    let openedAt = 0
    transport.onopen = () => {
      if (socket !== transport) return
      openedAt = Date.now()
      handshakeFailures = 0
      heartbeat = setInterval(() => {
        if (transport.readyState === WebSocket.OPEN) transport.send(JSON.stringify({ type: 'ping' }))
      }, 30_000)
      emit({ type: 'connected' })
    }
    transport.onmessage = event => {
      if (socket !== transport) return
      try {
        const data = JSON.parse(event.data)
        if (data.type === 'online_users' && Array.isArray(data.userIds)) {
          onlineUsers = new Set(data.userIds)
        } else if (data.type === 'online') onlineUsers?.add(data.userId)
        else if (data.type === 'offline') onlineUsers?.delete(data.userId)
        emit(data)
      } catch { /* Persisted API is authoritative. */ }
    }
    transport.onclose = event => {
      if (socket !== transport) return
      socket = null
      onlineUsers = null
      clearInterval(heartbeat)
      if (openedAt && Date.now() - openedAt >= 30_000) {
        failures = 0
        attemptedPolicyRecovery = false
      }
      if (event.code === 1008) {
        rejectedToken = token
        if (attemptedPolicyRecovery) scheduleRetry()
        else {
          attemptedPolicyRecovery = true
          void connect()
        }
      } else if (!openedAt && ++handshakeFailures === 3) {
        // Browsers hide rejected upgrade status codes. Recheck once after
        // repeated handshake failures so revoked credentials can expire.
        rejectedToken = token
        void connect()
      } else scheduleRetry()
      emit({ type: 'disconnected' })
    }
  } catch {
    // Confirmed expiry clears credentials and resets the generation via EVENT_AUTH_EXPIRED.
    if (run === generation) scheduleRetry()
  } finally {
    if (run === generation) connecting = false
  }
}

const onOnline = () => void connect()
function onOffline() {
  clearTimeout(retry)
  retry = undefined
  socket?.close()
}
export function subscribeChatEvents(listener: Listener) {
  if (!listeners.size) {
    window.addEventListener('online', onOnline)
    window.addEventListener('offline', onOffline)
  }
  listeners.add(listener)
  void connect()
  const current = socket
  if (current?.readyState === WebSocket.OPEN) queueMicrotask(() => {
    if (!listeners.has(listener) || socket !== current || current.readyState !== WebSocket.OPEN) return
    listener({ type: 'connected' })
    if (onlineUsers && listeners.has(listener) && socket === current) {
      listener({ type: 'online_users', userIds: [...onlineUsers] })
    }
  })
  return () => {
    listeners.delete(listener)
    if (listeners.size) return
    window.removeEventListener('online', onOnline)
    window.removeEventListener('offline', onOffline)
    close()
  }
}
eventBus.on(EVENT_AUTH_EXPIRED, close)
eventBus.on(EVENT_AUTH_CHANGED, () => { close(); void connect() })

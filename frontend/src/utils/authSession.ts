import { createAuthRenewal, needsStartupRenewal } from './authRenewal'
import { clearAccountStorage } from './accountStorage'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from './eventBus'

class SessionExpired extends Error {}
let logoutPending: Promise<void> | null = null

type AuthIdentity = { token: string; userId: string; email?: string; nickName?: string; avatar?: string | null }

/** Install the complete identity before notifying pages, for both login and registration. */
export function acceptAuthSession(data: AuthIdentity) {
  if (!data || typeof data.token !== 'string' || !data.token || typeof data.userId !== 'string' || !data.userId)
    throw new Error('登录信息不完整，请重新登录')
  clearAccountStorage()
  localStorage.setItem('token', data.token)
  localStorage.setItem('userId', data.userId)
  localStorage.setItem('email', data.email || '')
  localStorage.setItem('nickName', data.nickName || '')
  localStorage.setItem('avatar', data.avatar || '')
  eventBus.emit(EVENT_AUTH_CHANGED)
}

export function expireSession(token: string | null) {
  if (!token || localStorage.getItem('token') !== token) return
  clearAccountStorage()
  eventBus.emit(EVENT_AUTH_EXPIRED)
}

const renewal = createAuthRenewal({
  token: () => localStorage.getItem('token'),
  user: () => localStorage.getItem('userId'),
  save: token => localStorage.setItem('token', token),
  renew: async token => {
    const response = await fetch('/api/auth/refresh', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Authorization': `Bearer ${token}`, 'X-Auth-Refresh': '1' },
      signal: AbortSignal.timeout(10_000)
    })
    if (response.status === 401) throw new SessionExpired('登录已过期，请重新登录')
    const body = await response.json().catch(() => null)
    if (body?.code === 401) throw new SessionExpired('登录已过期，请重新登录')
    if (!response.ok || body?.code !== 200) throw new Error(body?.message || '续签暂不可用，请稍后重试')
    return body.data
  }
})

export async function ensureAccessToken(force = false) {
  const token = localStorage.getItem('token')
  try { return await renewal.ensure(force) }
  catch (error) {
    // Network/service errors retain credentials; only an explicit auth rejection signs out.
    if (error instanceof SessionExpired) expireSession(token)
    throw error
  }
}

export async function recoverAccessToken(rejected: string | null, user: string | null) {
  if (!rejected || !localStorage.getItem('token') || localStorage.getItem('userId') !== user) return null
  if (localStorage.getItem('token') !== rejected) return localStorage.getItem('token')
  return ensureAccessToken(true)
}

export function openAuthenticatedSocket(path: '/ws/article' | '/ws/chat' | '/ws/draft', token: string) {
  const url = new URL(path, window.location.href)
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
  const credential = btoa(token).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  return new WebSocket(url, ['easyjob-v1', `easyjob-bearer.${credential}`])
}

/** Replay only a rejected handshake, never restart an already-open SSE stream. */
export async function authenticatedFetch(url: string, init: RequestInit) {
  const user = localStorage.getItem('userId')
  let token = await ensureAccessToken()
  const send = () => {
    if (localStorage.getItem('userId') !== user) throw new Error('登录账号已改变，请重新操作')
    const headers = new Headers(init.headers)
    if (token) headers.set('Authorization', `Bearer ${token}`)
    else headers.delete('Authorization')
    return fetch(url, { ...init, headers })
  }
  let response = await send()
  if (response.status === 401) {
    token = await recoverAccessToken(token, user)
    if (token) response = await send()
    if (response.status === 401) expireSession(token)
  }
  return response
}

export async function waitForLogout() {
  await logoutPending
  await renewal.settled()
}

export function signOutSession(): Promise<void> {
  if (logoutPending) return logoutPending
  clearAccountStorage()
  logoutPending = renewal.settled().then(() => fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin',
    headers: { 'X-Auth-Refresh': '1' }, signal: AbortSignal.timeout(10_000) })
  )
    .then(async response => {
      const body = await response.json().catch(() => null)
      if (!response.ok || body?.code !== 200) throw new Error('退出登录未完成，请重试')
    }).finally(() => { logoutPending = null })
  eventBus.emit(EVENT_AUTH_CHANGED)
  return logoutPending
}

export function startAuthRenewal() {
  // Also migrates valid old seven-day JWTs into revocable browser sessions.
  if (needsStartupRenewal(localStorage.getItem('token'), localStorage.getItem('userId')))
    void ensureAccessToken(true).catch(() => {})
  let lastActivity = Date.now()
  const check = () => {
    if (document.visibilityState === 'visible' && Date.now() - lastActivity < 300_000)
      void ensureAccessToken().catch(() => {})
  }
  const active = () => { lastActivity = Date.now(); check() }
  const touch = () => { lastActivity = Date.now() }
  window.addEventListener('focus', active)
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') active() })
  document.addEventListener('pointerdown', touch, { passive: true })
  document.addEventListener('keydown', touch)
  document.addEventListener('scroll', touch, { passive: true, capture: true })
  window.setInterval(check, 60_000)
}

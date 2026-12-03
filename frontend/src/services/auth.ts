import request from '@/utils/request'

export function loginWithPassword(credentials: { email: string; password: string }) {
  return request.post('/auth/login', credentials)
}

export function loginWithEmailCode(credentials: { email: string; code: string }) {
  return request.post('/auth/login-by-email', credentials)
}

export function sendAuthCode(email: string) {
  return request.post('/auth/send-code', { email }, { timeout: 30_000 })
}

export function registerAccount(account: { email: string; password: string; nickName: string; code: string }) {
  return request.post('/auth/register', account)
}

export function sendPasswordResetCode(email: string) {
  return request.post('/auth/password/code', { email })
}

export function resetPassword(credentials: { email: string; code: string; password: string }) {
  return request.post('/auth/password/reset', credentials)
}

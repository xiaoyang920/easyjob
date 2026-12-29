// A local continuity check only. The gateway still authenticates every handshake and request.
function sessionKey(token: string, user: string | null) {
  try {
    const payload = token.split('.')[1]!
    const claims = JSON.parse(atob(payload.replace(/-/g, '+').replace(/_/g, '/')))
    if (
      !user ||
      claims.sub !== user ||
      claims.token_use !== 'access' ||
      typeof claims.sid !== 'string' ||
      !/^[0-9a-f]{64}$/.test(claims.sid) ||
      !Number.isSafeInteger(claims.ver) ||
      claims.ver < 0
    )
      return null
    return claims.sid + ':' + claims.ver
  } catch {
    return null
  }
}

// Refresh replaces the JWT, while a new login (even by the same user) replaces the session.
export function bindDraftSession(storage: Pick<Storage, 'getItem'> = localStorage) {
  const user = storage.getItem('userId')
  const initial = storage.getItem('token')
  const key = initial && sessionKey(initial, user)
  let last = initial
  return () => {
    const token = storage.getItem('token')
    if (!token || !last || user !== storage.getItem('userId')) return (last = null)
    if (token !== last && (!key || sessionKey(token, user) !== key)) return (last = null)
    return (last = token)
  }
}

import request from '@/utils/request'

// Never cache eligibility across sign-ins. Room roles are checked separately by the server.
export type PilotAccess = 'allowed' | 'denied' | 'unavailable'
export async function checkPilotAccess(session?: string): Promise<PilotAccess> {
  if (import.meta.env.VITE_COLLAB_ENABLED !== 'true') return 'denied'
  const user = localStorage.getItem('userId')
  if (!user || !localStorage.getItem('token')) return 'denied'
  try {
    const result = await request.get<boolean>(
      '/collab/access',
      session ? { params: { session } } : undefined,
    )
    if (user !== localStorage.getItem('userId')) return 'denied'
    if (result.code !== 200 || typeof result.data !== 'boolean') return 'unavailable'
    return result.data ? 'allowed' : 'denied'
  } catch (error) {
    const status = Number((error as { code?: number })?.code)
    return !status || status === 429 || status >= 500 ? 'unavailable' : 'denied'
  }
}

export async function canCollaborate(): Promise<boolean> {
  return (await checkPilotAccess()) === 'allowed'
}

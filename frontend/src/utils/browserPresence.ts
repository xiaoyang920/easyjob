type Port = {
  disconnect(): void
  postMessage(message: object): void
  onMessage: { addListener(callback: (message: { presenceId?: string }) => void): void }
  onDisconnect: { addListener(callback: () => void): void }
}
type Runtime = { connect(id: string, options: { name: string }): Port; lastError?: unknown }
type Challenge = { extensionId?: string; presenceTicket?: string }

export function createBrowserPresence(probe: () => Promise<Challenge>, changed: (ready: boolean) => void) {
  let owner: string | null = null
  let proof: string | undefined
  let port: Port | undefined
  let generation = 0
  let retry: ReturnType<typeof setTimeout> | undefined
  let deadline: ReturnType<typeof setTimeout> | undefined
  let pending: Promise<void> | undefined
  let finish: (() => void) | undefined
  let delay = 3000

  function settle() {
    clearTimeout(deadline)
    finish?.()
    pending = finish = undefined
  }

  function stop() {
    generation++
    clearTimeout(retry)
    settle()
    owner = null
    proof = undefined
    changed(false)
    port?.disconnect()
    port = undefined
  }

  function start() {
    const user = localStorage.getItem('userId')
    if (owner === user && (pending || proof)) return
    stop()
    const runtime = (window as Window & { chrome?: { runtime?: Runtime } }).chrome?.runtime
    if (!user || !runtime?.connect) return
    owner = user
    const attempt = generation
    const lost = () => {
      if (generation !== attempt) return
      stop()
      retry = setTimeout(start, delay)
      delay = Math.min(delay * 2, 120000)
    }
    pending = new Promise<void>(resolve => { finish = resolve })
    deadline = setTimeout(lost, 10000)
    void probe().then(({ extensionId, presenceTicket }) => {
      if (attempt !== generation) return
      if (user !== localStorage.getItem('userId') || !extensionId || !presenceTicket) return stop()
      port = runtime.connect(extensionId, { name: 'easyjob-browser-presence-v1' })
      port.onDisconnect.addListener(() => { void runtime.lastError; lost() })
      port.onMessage.addListener(({ presenceId }) => {
        if (generation !== attempt) return
        if (!presenceId || !/^[A-Za-z0-9_-]{43}$/.test(presenceId)) return lost()
        proof = presenceId
        delay = 3000
        settle()
        changed(true)
      })
      port.postMessage({ ticket: presenceTicket })
    }).catch(lost)
  }

  async function current() {
    const attempt = generation
    if (pending) {
      let timer: ReturnType<typeof setTimeout> | undefined
      await Promise.race([pending, new Promise(resolve => { timer = setTimeout(resolve, 1500) })])
      clearTimeout(timer)
    }
    return attempt === generation && owner === localStorage.getItem('userId') ? proof : undefined
  }

  return { start, stop, current }
}

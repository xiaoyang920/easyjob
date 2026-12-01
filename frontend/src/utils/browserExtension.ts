type ExtensionReply = { accepted?: boolean; reason?: string }
type ExtensionRuntime = {
  sendMessage: (id: string, message: object, callback: (reply?: ExtensionReply) => void) => void
  lastError?: unknown
}

export function sendBrowserExtension(extensionId: string, message: object, timeoutMs = 90_000) {
  const runtime = (window as Window & { chrome?: { runtime?: ExtensionRuntime } }).chrome?.runtime
  if (!runtime?.sendMessage) return Promise.resolve(undefined)
  return new Promise<ExtensionReply | undefined>((resolve) => {
    const timeout = setTimeout(() => resolve(undefined), timeoutMs)
    try {
      // The interactive caller reaches sendMessage in the Chrome permission button's click handler.
      runtime.sendMessage(extensionId, message, (reply) => {
        clearTimeout(timeout)
        resolve(runtime.lastError ? undefined : reply)
      })
    } catch {
      clearTimeout(timeout)
      resolve(undefined)
    }
  })
}

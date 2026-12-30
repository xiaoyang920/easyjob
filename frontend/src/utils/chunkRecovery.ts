import { ref } from 'vue'

const RELOAD_KEY = 'easyjob:chunk-reload'
const RELOAD_COOLDOWN_MS = 15_000

const pendingRoutePath = ref<string | null>(null)

export function setPendingRoutePath(path: string | null) {
  pendingRoutePath.value = path
}

export function getPendingRoutePath(): string | null {
  return pendingRoutePath.value
}

export function isChunkLoadError(error: unknown): boolean {
  const message =
    error instanceof Error
      ? error.message
      : typeof error === 'string'
        ? error
        : typeof error === 'object' && error !== null && 'message' in error
          ? String((error as { message?: unknown }).message ?? '')
          : ''
  return /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS|ChunkLoadError|Loading chunk [\w-]+ failed/i.test(
    message,
  )
}

export function recoverFromChunkError(
  targetUrl?: string,
  navigate: (url: string) => void = (url) => window.location.assign(url),
  now: number = Date.now(),
): boolean {
  const url = targetUrl || getPendingRoutePath() || window.location.href
  try {
    const raw = sessionStorage.getItem(RELOAD_KEY)
    if (raw) {
      const prev = JSON.parse(raw) as { url?: string; at?: number }
      if (prev.url === url && typeof prev.at === 'number' && now - prev.at < RELOAD_COOLDOWN_MS) {
        return false
      }
    }
    sessionStorage.setItem(RELOAD_KEY, JSON.stringify({ url, at: now }))
  } catch {
    // Ignore storage failures in restricted browsing modes.
  }
  navigate(url)
  return true
}

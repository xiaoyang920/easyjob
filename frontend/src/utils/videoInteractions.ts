export type DanmakuItem = {
  id: string
  userId: string
  text: string
  atMs: number
  color: string
  mine?: boolean
}

export type DanmakuPage = {
  items: DanmakuItem[]
  hasMore: boolean
}

export type VideoComment = {
  id: string
  userId: string
  nickname: string | null
  avatar: string | null
  text: string
  rootId: string | null
  replyTo: string | null
  replyNickname: string | null
  likes: number
  liked: boolean
  replies: number
  pinned: boolean
  createdAt: number
}

export type VideoCommentPage = {
  items: VideoComment[]
  total: number
  page: number
  size: number
}

export type VideoReportItem = {
  id: string
  postId: string
  videoId: string
  kind: 'comments' | 'danmaku'
  reporterId: string
  reason: string
  userId: string
  text: string
  atMs: number | null
  createdAt: number
}

export type VideoReportPage = {
  items: VideoReportItem[]
  total: number
  page: number
  size: number
}

export type VideoSocketEvent =
  | { type: 'ready'; videoId: string }
  | {
      type: 'danmaku.add'
      videoId: string
      id: string
      userId: string
      text: string
      atMs: number
      color: string
    }
  | { type: 'danmaku.remove'; videoId: string; id: string }
  | { type: 'comments.changed'; videoId: string; id: string }

export const DANMAKU_WINDOW_MS = 60_000
export const MAX_DANMAKU_WINDOW_MS = 120_000
export const MAX_DANMAKU_TEXT_LEN = 80
export const MAX_COMMENT_TEXT_LEN = 1000
export const MAX_REPORT_REASON_LEN = 300

export const DANMAKU_COLORS = [
  { label: '经典白', value: '#FFFFFF' },
  { label: '天际蓝', value: '#00AEEC' },
  { label: '樱花粉', value: '#FB7299' },
  { label: '热力红', value: '#FE0302' },
  { label: '活力橙', value: '#FF7204' },
  { label: '明黄', value: '#FFFF00' },
  { label: '翠绿', value: '#00CD00' },
  { label: '浅紫', value: '#A076F9' },
] as const

const HEX_COLOR_RE = /^#[0-9A-Fa-f]{6}$/

export function normalizeDanmakuColor(color?: string | null): string {
  const trimmed = (color || '').trim()
  return HEX_COLOR_RE.test(trimmed) ? trimmed.toUpperCase() : '#FFFFFF'
}

export function sanitizeDanmakuText(raw: string): string {
  return raw.replace(/[\r\n]+/g, ' ').trim()
}

/**
 * Clamp playback time in seconds to a valid integer millisecond < duration * 1000.
 * Returns null if duration is unavailable or non-positive.
 */
export function clampDanmakuAtMs(currentTimeSec: number, durationSec: number): number | null {
  if (!Number.isFinite(durationSec) || durationSec <= 0) return null
  const maxMs = Math.max(0, Math.floor(durationSec * 1000) - 1)
  const rawMs = Number.isFinite(currentTimeSec) && currentTimeSec > 0 ? Math.floor(currentTimeSec * 1000) : 0
  return Math.max(0, Math.min(rawMs, maxMs))
}

export function danmakuWindowStart(timeMs: number): number {
  const safe = Number.isFinite(timeMs) && timeMs > 0 ? Math.floor(timeMs) : 0
  return Math.floor(safe / DANMAKU_WINDOW_MS) * DANMAKU_WINDOW_MS
}

export function videoWsUrl(videoId: string, loc: Pick<Location, 'protocol' | 'host'> = window.location): string {
  const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${loc.host}/ws/video/${videoId}`
}

/**
 * Merge incoming danmaku into an existing sorted list, deduplicating by string ID,
 * skipping any sticky-removed IDs, and keeping ascending atMs (then ID) order.
 */
export function mergeDanmakuList(
  existing: DanmakuItem[],
  incoming: DanmakuItem[],
  removedIds: ReadonlySet<string>,
): DanmakuItem[] {
  const map = new Map<string, DanmakuItem>()
  for (const item of existing) {
    const id = String(item.id)
    if (removedIds.has(id)) continue
    map.set(id, { ...item, id, userId: String(item.userId), color: normalizeDanmakuColor(item.color) })
  }
  for (const item of incoming) {
    const id = String(item.id)
    if (removedIds.has(id)) continue
    const prev = map.get(id)
    map.set(id, {
      id,
      userId: String(item.userId),
      text: item.text,
      atMs: Number(item.atMs) || 0,
      color: normalizeDanmakuColor(item.color),
      mine: Boolean(item.mine || prev?.mine),
    })
  }
  return Array.from(map.values()).sort((a, b) => {
    if (a.atMs !== b.atMs) return a.atMs - b.atMs
    if (a.id.length !== b.id.length) return a.id.length - b.id.length
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
  })
}

export function formatRelativeMs(ts?: number | null): string {
  if (!ts || !Number.isFinite(ts)) return ''
  const diff = Date.now() - ts
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`
  if (diff < 7 * 86_400_000) return `${Math.floor(diff / 86_400_000)} 天前`
  const d = new Date(ts)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

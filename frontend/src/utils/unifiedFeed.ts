import type { ChannelVideo } from './videoChannel'

export const UNIFIED_FEED_PAGE_SIZE = 12

export type UnifiedFeedType = 'all' | 'article' | 'video'
export type UnifiedFeedSource = 'elasticsearch' | 'mysql'
export type RecommendationFeedbackKind = 'not_interested' | 'hide_author'

export type UnifiedArticleTag = {
  tagId: string
  tagName: string
}

export type UnifiedArticleItem = {
  articleId: string
  id?: string
  userId?: string | null
  authorId?: string | null
  categoryId?: number | string | null
  title: string
  summary?: string | null
  coverImage?: string | null
  cover?: string | null
  authorName?: string | null
  nickName?: string | null
  authorAvatar?: string | null
  publishedAt?: number | null
  viewCount?: number
  likeCount?: number
  collectCount?: number
  coinCount?: number
  commentCount?: number
  requiredLevel?: number
  readableNow?: boolean
  tags?: UnifiedArticleTag[]
  recommendationReason?: string
}

export type UnifiedVideoItem = ChannelVideo & {
  authorName?: string | null
  authorAvatar?: string | null
  commentCount?: number
}

export type UnifiedFeedRawItem =
  | {
      kind: 'article'
      id: string
      reason?: string | null
      item: UnifiedArticleItem
    }
  | {
      kind: 'video'
      id: string
      reason?: string | null
      item: UnifiedVideoItem
    }

export type UnifiedFeedPage = {
  page: number
  size: number
  more: boolean
  sources?: Partial<Record<'article' | 'video', UnifiedFeedSource>>
  items: UnifiedFeedRawItem[]
}

export type UnifiedFeedEntry =
  | {
      kind: 'article'
      key: string
      article: UnifiedArticleItem
      tone: number
      recommendationReason?: string
    }
  | {
      kind: 'video'
      key: string
      video: UnifiedVideoItem
      recommendationReason?: string
    }

export type ArticleFeedbackRecord = {
  articleId: string
  kind: string
  title?: string | null
  authorName?: string | null
  createdAt?: number | null
}

export type VideoFeedbackRecord = {
  id: string
  kind: string
  title?: string | null
  authorId?: string | null
  createdAt?: number | null
}

export type UnifiedFeedbackPreference = {
  type: 'article' | 'video'
  key: string
  id: string
  kind: string
  title: string
  authorName?: string
  authorId?: string
  createdAt: number
}

export function mapUnifiedFeedItems(items: UnifiedFeedRawItem[] | null | undefined): UnifiedFeedEntry[] {
  if (!Array.isArray(items) || items.length === 0) return []
  const seen = new Set<string>()
  const entries: UnifiedFeedEntry[] = []
  let articleTone = 0

  for (const raw of items) {
    if (!raw || (raw.kind !== 'article' && raw.kind !== 'video') || !raw.item) continue
    const id = String(raw.id ?? (raw.kind === 'article' ? raw.item.articleId : raw.item.id) ?? '')
    if (!id) continue
    const key = (raw.kind === 'article' ? 'a:' : 'v:') + id
    if (seen.has(key)) continue
    seen.add(key)

    const reason = typeof raw.reason === 'string' ? raw.reason.trim() : ''
    if (raw.kind === 'article') {
      const article: UnifiedArticleItem = {
        ...raw.item,
        articleId: String(raw.item.articleId ?? id),
        userId: raw.item.userId != null ? String(raw.item.userId) : undefined,
        publishedAt: typeof raw.item.publishedAt === 'number' ? raw.item.publishedAt : null,
        recommendationReason: reason || undefined,
      }
      entries.push({
        kind: 'article',
        key,
        article,
        tone: articleTone++ % 3,
        recommendationReason: reason || undefined,
      })
    } else {
      const video: UnifiedVideoItem = {
        ...raw.item,
        id: String(raw.item.id ?? id),
        authorId: String(raw.item.authorId ?? ''),
        title: raw.item.title || '',
        summary: raw.item.summary || '',
        topic: raw.item.topic || '',
        publishedAt: typeof raw.item.publishedAt === 'number' ? raw.item.publishedAt : 0,
        duration: Number(raw.item.duration || 0),
        views: Number(raw.item.views || 0),
        hls: Boolean(raw.item.hls),
        coverUrl: raw.item.coverUrl || `/api/media/${id}/content/cover`,
        playbackUrl: raw.item.playbackUrl || `/api/media/${id}/content/stream`,
        streamUrl: raw.item.streamUrl || `/api/media/${id}/content/stream`,
        tags: Array.isArray(raw.item.tags) ? raw.item.tags : [],
      }
      entries.push({
        kind: 'video',
        key,
        video,
        recommendationReason: reason || undefined,
      })
    }
  }
  return entries
}

export function mergeUnifiedFeedEntries(
  existing: UnifiedFeedEntry[],
  incoming: UnifiedFeedEntry[],
): UnifiedFeedEntry[] {
  if (!existing.length) return [...incoming]
  const seen = new Set(existing.map((entry) => entry.key))
  const merged = [...existing]
  for (const entry of incoming) {
    if (seen.has(entry.key)) continue
    seen.add(entry.key)
    merged.push(entry)
  }
  return merged
}

export function formatFeedDate(publishedAt?: number | null): string {
  if (publishedAt === null || publishedAt === undefined || publishedAt <= 0) return ''
  const d = new Date(publishedAt)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('zh-CN')
}

export function mergeFeedbackPreferences(
  articles: ArticleFeedbackRecord[] | null | undefined,
  videos: VideoFeedbackRecord[] | null | undefined,
): UnifiedFeedbackPreference[] {
  const result: UnifiedFeedbackPreference[] = []
  const seen = new Set<string>()

  const parseTime = (value?: number | string | null): number => {
    if (typeof value === 'number' && Number.isFinite(value)) return value
    if (typeof value === 'string' && value.trim()) {
      const num = Number(value)
      if (Number.isFinite(num)) return num
      const parsed = Date.parse(value)
      if (Number.isFinite(parsed)) return parsed
    }
    return 0
  }

  for (const row of Array.isArray(articles) ? articles : []) {
    const id = String(row.articleId ?? '')
    if (!id) continue
    const key = 'article:' + id
    if (seen.has(key)) continue
    seen.add(key)
    result.push({
      type: 'article',
      key,
      id,
      kind: row.kind,
      title: row.title || '',
      authorName: row.authorName || undefined,
      createdAt: parseTime(row.createdAt),
    })
  }

  for (const row of Array.isArray(videos) ? videos : []) {
    const id = String(row.id ?? '')
    if (!id) continue
    const key = 'video:' + id
    if (seen.has(key)) continue
    seen.add(key)
    result.push({
      type: 'video',
      key,
      id,
      kind: row.kind,
      title: row.title || '',
      authorId: row.authorId != null ? String(row.authorId) : undefined,
      createdAt: parseTime(row.createdAt),
    })
  }

  return result.sort((a, b) => b.createdAt - a.createdAt)
}

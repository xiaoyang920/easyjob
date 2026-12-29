export const topics = ['后端', 'AI', '前端', '运维', '开发', '设计', '教程', '生活', '其他'] as const
export type VideoTopic = (typeof topics)[number]

export const VIDEO_CHUNK_BYTES = 4 * 1024 * 1024
export const MAX_VIDEO_BYTES = 512 * 1024 * 1024
export const MAX_COVER_BYTES = 5 * 1024 * 1024
export const MAX_FILENAME_LENGTH = 180

export const BANDWIDTH_STORAGE_KEY = 'ej-video-bw-bps'
export const DEFAULT_INITIAL_BANDWIDTH_BPS = 3_000_000
const MIN_BANDWIDTH_BPS = 250_000
const MAX_BANDWIDTH_BPS = 50_000_000

function clampBandwidth(bps: number): number {
  return Math.round(Math.min(MAX_BANDWIDTH_BPS, Math.max(MIN_BANDWIDTH_BPS, bps)))
}

export function readInitialBandwidthEstimate(
  storage: Pick<Storage, 'getItem'> | null | undefined = globalThis.localStorage,
  connection?: { downlink?: number } | null,
): number {
  try {
    const raw = storage?.getItem(BANDWIDTH_STORAGE_KEY)
    const parsed = raw ? Number(raw) : NaN
    if (Number.isFinite(parsed) && parsed > 0) {
      return clampBandwidth(parsed)
    }
  } catch {
    /* Storage unavailable */
  }
  const navConn =
    connection !== undefined
      ? connection
      : (globalThis.navigator as Navigator & { connection?: { downlink?: number } } | undefined)
          ?.connection
  if (navConn && typeof navConn.downlink === 'number' && Number.isFinite(navConn.downlink) && navConn.downlink > 0) {
    return clampBandwidth(navConn.downlink * 1_000_000 * 0.75)
  }
  return DEFAULT_INITIAL_BANDWIDTH_BPS
}

export function saveBandwidthEstimate(
  bps?: number | null,
  storage: Pick<Storage, 'setItem'> | null | undefined = globalThis.localStorage,
): void {
  if (typeof bps !== 'number' || !Number.isFinite(bps) || bps <= 0) return
  try {
    storage?.setItem(BANDWIDTH_STORAGE_KEY, String(clampBandwidth(bps)))
  } catch {
    /* Storage unavailable */
  }
}

export type MediaStatus = 'uploading' | 'queued' | 'processing' | 'ready' | 'failed'
export type SubmissionState = 'new' | 'draft' | 'pending' | 'approved' | 'rejected' | 'withdrawn'
export type PublicationStatus = 'private' | 'pending' | 'published' | 'rejected' | 'removed'

export type ChannelVideo = {
  id: string
  authorId: string
  coverUrl: string
  playbackUrl: string
  streamUrl: string
  title: string
  summary: string
  topic: string
  tags?: string[]
  publishedAt: number
  duration: number
  hls: boolean
  views: number
  matchStartSec?: number | null
}

export type VideoAnalysisStatus = 'queued' | 'running' | 'ready' | 'failed' | 'disabled'
export type VideoAnalysisMode = 'asr' | 'ocr' | 'vision'
export type VideoAnalysisSummaryMode = 'extract' | 'model' | 'empty'
export type VideoAnalysisSegmentKind = 'speech' | 'frame' | 'mixed'

export type VideoAnalysisChapter = {
  startSec: number
  title: string
}

export type VideoAnalysisSegment = {
  startSec: number
  endSec: number
  kind: VideoAnalysisSegmentKind
  text: string
}

export type VideoAnalysis = {
  status: VideoAnalysisStatus
  duration?: number
  modes?: VideoAnalysisMode[]
  summaryMode?: VideoAnalysisSummaryMode
  summary?: string | null
  tags?: string[]
  chapters?: VideoAnalysisChapter[]
  segments?: VideoAnalysisSegment[]
}

export type VideoAskMode = 'model' | 'extract' | 'empty'

export type VideoAskResponse = {
  answer: string
  mode: VideoAskMode
  frameUsed?: boolean
  citations?: VideoAnalysisSegment[]
}

export type VideoArticleDraft = {
  title: string
  content: string
  contentType: number
  status: number
  clientRequestId: string
}

export type VideoArticlePreview = VideoAskResponse & {
  draft: VideoArticleDraft
}

export type VideoPage = {
  items: ChannelVideo[]
  more: boolean
  total?: number | null
  source?: 'elasticsearch' | 'mysql'
}

export type VideoSubmissionFields = {
  title: string
  topic: string
  summary: string
  tags: string[]
}

export type VideoSubmission = {
  id: string
  editVersion: number
  state: SubmissionState
  publicationStatus: PublicationStatus
  mediaStatus: MediaStatus
  kind: 'video' | 'audio' | null
  progress: number
  publishedAt: number | null
  reviewReason: string | null
  updatedAt: number | null
  fields: VideoSubmissionFields
}

export type CreationType = 'article' | 'video'

export type CreationRecord = {
  type: CreationType
  id: string
  revisionId?: string | null
  authorId: string
  authorName?: string | null
  title?: string | null
  summary?: string | null
  coverImage?: string | null
  state: number
  editVersion: number
  reviewVersion?: number | null
  mediaStatus?: MediaStatus | null
  publicationStatus?: PublicationStatus | null
  hasPublishedVersion: number
  reviewReason?: string | null
  submittedAt?: number | null
  updatedAt?: number | null
  version?: number | null
}

export type CreationPage = {
  records: CreationRecord[]
  total: number
  current: number
  size: number
  pages: number
  hasNext: boolean
  hasPrevious: boolean
}

export type VideoReviewDetail = {
  id: string
  authorId: string
  title: string
  topic: string
  summary: string
  tags?: string[]
  duration: number
  hls: boolean
  reviewStatus: 'pending' | 'approved' | 'rejected' | 'private'
  publicationStatus: PublicationStatus
  reviewVersion: number
  submittedAt?: number | null
  reviewedAt?: number | null
  reviewerId?: string | null
  reviewReason?: string | null
}

export const contentUrl = (id: string) => '/api/media/' + id + '/content/'

export const coverContentUrl = (id: string, version?: number | string | null) =>
  `${contentUrl(id)}cover${version !== undefined && version !== null ? `?v=${encodeURIComponent(String(version))}` : ''}`

// 迁移 088：所有时间戳均统一为 Unix 毫秒，空值不展示
export function dateLabel(ts?: number | null): string {
  if (ts === null || ts === undefined || ts <= 0) return ''
  const d = new Date(ts)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString('zh-CN')
}

export function dateTimeLabel(ts?: number | null): string {
  if (ts === null || ts === undefined || ts <= 0) return ''
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return ''
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function runtime(seconds: number) {
  const n = Math.max(0, Math.round(seconds || 0))
  return [...(n >= 3600 ? [Math.floor(n / 3600)] : []), Math.floor(n / 60) % 60, n % 60]
    .map((x) => String(x).padStart(2, '0'))
    .join(':')
}

export function parseSeekSec(raw: unknown): number | null {
  if (raw === null || raw === undefined || raw === '') return null
  const value = Array.isArray(raw) ? raw[0] : raw
  if (value === null || value === undefined || value === '') return null
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 0) return null
  return parsed
}

export function analysisModeLabel(mode: VideoAnalysisMode): string {
  const map: Record<VideoAnalysisMode, string> = {
    asr: '语音转写',
    ocr: '画面文字',
    vision: '视觉描述',
  }
  return map[mode] || mode
}

export function analysisSummaryTitle(mode?: VideoAnalysisSummaryMode): string {
  if (mode === 'model') return 'AI 摘要'
  if (mode === 'extract') return '内容摘录'
  return '内容概览'
}

export function askModeLabel(mode?: VideoAskMode): string {
  if (mode === 'model') return '生成回答'
  if (mode === 'extract') return '片段摘录'
  return '证据不足'
}

export function segmentKindLabel(kind?: VideoAnalysisSegmentKind): string {
  if (kind === 'frame') return '画面'
  if (kind === 'mixed') return '语音+画面'
  return '语音'
}

export function creationStateLabel(state: number): string {
  return ({ 0: '草稿', 1: '待审核', 2: '已发布', 3: '已驳回', 4: '已撤回' } as Record<number, string>)[state] || '草稿'
}

export function submissionStateLabel(state?: SubmissionState | null): string {
  const map: Record<SubmissionState, string> = {
    new: '未保存',
    draft: '编辑草稿',
    pending: '待审核',
    approved: '已发布',
    rejected: '未通过',
    withdrawn: '已撤回',
  }
  return state ? map[state] || state : '未保存'
}

export function publicationStatusLabel(status?: PublicationStatus | null): string {
  const map: Record<PublicationStatus, string> = {
    private: '未公开',
    pending: '审核中',
    published: '公开中',
    rejected: '审核未通过或已下架',
    removed: '已下架',
  }
  return status ? map[status] || status : '未公开'
}

export function reviewReasonLabel(status?: PublicationStatus | null): string {
  if (status === 'removed') return '下架原因'
  if (status === 'rejected') return '驳回 / 下架原因'
  return '审核意见'
}

export function creationRecordKey(item: { type: CreationType; id: string; revisionId?: string | null }): string {
  return `${item.type}:${item.id}:${item.revisionId ?? ''}`
}

export function isVideoFilename(name?: string | null): boolean {
  return Boolean(name && /\.(mp4|mov|webm|mkv|m4v|avi|flv|wmv|ts|mpeg|mpg)$/i.test(name))
}

export async function sha256Hex(buffer: ArrayBuffer): Promise<string> {
  if (!globalThis.crypto?.subtle) {
    throw new Error('请使用 HTTPS 或本机地址上传，以便校验文件')
  }
  const digest = await globalThis.crypto.subtle.digest('SHA-256', buffer)
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('')
}

export function mediaStatusLabel(status?: MediaStatus | null): string {
  const map: Record<MediaStatus, string> = {
    uploading: '上传中',
    queued: '排队转码',
    processing: '转码中',
    ready: '转码完成',
    failed: '转码失败',
  }
  return status ? map[status] || status : '处理中'
}

export function normalizeVideoTags(raw: string[]): string[] {
  const seen = new Set<string>()
  const result: string[] = []
  for (const item of raw) {
    const trimmed = item.trim().slice(0, 20)
    if (!trimmed) continue
    const key = trimmed.toLowerCase()
    if (seen.has(key)) continue
    seen.add(key)
    result.push(trimmed)
    if (result.length >= 5) break
  }
  return result
}

export function createSerialQueue() {
  let chain: Promise<unknown> = Promise.resolve()
  return function enqueue<T>(task: () => Promise<T>): Promise<T> {
    const next = chain.then(task, task)
    chain = next.then(
      () => undefined,
      () => undefined,
    )
    return next
  }
}

export function extractApiError(error: unknown, fallback = '操作失败，请稍后重试') {
  const err = error as {
    status?: number
    code?: number
    businessCode?: number
    message?: string
    response?: { status?: number; data?: { code?: number; message?: string; info?: string } }
  }
  const status = err?.response?.status ?? err?.status ?? (typeof err?.code === 'number' ? err.code : undefined)
  const code = err?.response?.data?.code ?? err?.businessCode ?? err?.code
  const message =
    err?.response?.data?.message ||
    err?.response?.data?.info ||
    (error instanceof Error ? error.message : '') ||
    fallback
  return { status, code, message }
}

export function drawCropped16x9(source: CanvasImageSource, sw: number, sh: number): Promise<Blob> {
  return new Promise((resolve, reject) => {
    const targetW = 1280
    const targetH = 720
    const targetRatio = targetW / targetH
    const srcRatio = sw / sh
    let sx = 0
    let sy = 0
    let cropW = sw
    let cropH = sh
    if (srcRatio > targetRatio) {
      cropW = sh * targetRatio
      sx = (sw - cropW) / 2
    } else if (srcRatio < targetRatio) {
      cropH = sw / targetRatio
      sy = (sh - cropH) / 2
    }
    const canvas = document.createElement('canvas')
    canvas.width = targetW
    canvas.height = targetH
    const ctx = canvas.getContext('2d')
    if (!ctx) {
      reject(new Error('无法创建画布'))
      return
    }
    ctx.fillStyle = '#000000'
    ctx.fillRect(0, 0, targetW, targetH)
    ctx.drawImage(source, sx, sy, cropW, cropH, 0, 0, targetW, targetH)
    canvas.toBlob(
      (blob) => {
        if (blob) resolve(blob)
        else reject(new Error('生成封面图片失败'))
      },
      'image/jpeg',
      0.88,
    )
  })
}

export async function copyVideoLink(id: string) {
  const { ElMessage } = await import('element-plus')
  try {
    await navigator.clipboard.writeText(location.origin + '/video/' + id)
    ElMessage.success('视频链接已复制')
  } catch {
    ElMessage.error('无法复制，请打开详情页复制地址')
  }
}

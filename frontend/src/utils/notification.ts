import { ref } from 'vue'
import request from './request'
import { authenticatedFetch } from './authSession'
import { readSse } from './agentStream'

/**
 * 通知消息体（对应后端 NotificationMessage DTO）
 */
export interface NotifyMessage {
  notificationId: number | string
  userId: number | string
  senderId: number | string
  senderNickname?: string
  senderAvatar?: string
  type: number // 1评论/回复 2点赞 3收藏 4关注 5系统 6审核通过 7审核驳回
  articleId?: number | string | null
  articleTitle?: string | null
  targetId?: number | string | null
  targetPreview?: string | null
  content: string
  isRead?: number
  createTime?: string
}

/** 全局未读数，响应式，导航栏 / 通知页共用 */
export const notifyUnreadCount = ref(0)

/** 最新一条通知（用于 toast / 首页消息刷新） */
export const latestNotify = ref<NotifyMessage | null>(null)

let stream: AbortController | null = null
let reconnectTimer: number | null = null
let failures = 0
let unreadPending: Promise<void> | null = null, unreadOwner = ''

/** 建立通知流。凭证通过 Authorization 传输。 */
export async function connectNotifyStream() {
  if (stream || reconnectTimer !== null) return
  const owner = localStorage.getItem('userId')
  if (!owner || !localStorage.getItem('token')) return
  const controller = new AbortController()
  stream = controller
  let openedAt: number | undefined
  try {
    const response = await authenticatedFetch('/api/notification/stream', {
      headers: { Accept: 'text/event-stream' }, signal: controller.signal
    })
    for await (const data of readSse(response)) {
      if (stream !== controller || localStorage.getItem('userId') !== owner) {
        controller.abort()
        break
      }
      if (data === 'ok') {
        openedAt = Date.now()
        void fetchNotifyUnreadCount()
        continue
      }
      try {
        const msg: NotifyMessage = JSON.parse(data)
        if (!msg || typeof msg.content !== 'string') continue
        latestNotify.value = msg
        notifyUnreadCount.value += 1
      } catch {
        console.warn('[notify] 收到无效通知')
      }
    }
  } catch {
    // Reopen the stream with backoff when the account is still active.
  } finally {
    if (stream === controller) {
      stream = null
      if (localStorage.getItem('userId') === owner && localStorage.getItem('token')) {
        if (openedAt !== undefined && Date.now() - openedAt > 30000) failures = 0
        const delay = Math.min(60000, 5000 * 2 ** Math.min(failures++, 4))
        reconnectTimer = window.setTimeout(() => {
          reconnectTimer = null
          void connectNotifyStream()
        }, delay)
      }
    }
  }
}

/** 主动断开（登出时调用） */
export function closeNotifyStream() {
  failures = 0
  const prior = stream
  stream = null
  prior?.abort()
  if (reconnectTimer !== null) {
    window.clearTimeout(reconnectTimer)
    reconnectTimer = null
  }
}

/** 拉取未读数（登录后初始化 + 断线重连后对齐） */
export async function fetchNotifyUnreadCount() {
  const owner = localStorage.getItem('userId')
  if (!owner || !localStorage.getItem('token')) return
  if (unreadPending && unreadOwner === owner) return unreadPending
  unreadOwner = owner
  const job = (async () => {
    try {
      const res: any = await request.get('/notification/unread-count')
      if (localStorage.getItem('userId') === owner && localStorage.getItem('token')) notifyUnreadCount.value = Number(res.data) || 0
    } catch (e) { console.error('[notify] 拉取未读数失败', e) }
  })()
  unreadPending = job
  try { await job } finally { if (unreadPending === job) unreadPending = null }
}

/** 重置本地状态（登出时用） */
export function resetNotifyState() {
  notifyUnreadCount.value = 0
  latestNotify.value = null
}

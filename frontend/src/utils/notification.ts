import { ref, shallowRef } from 'vue'
import { eventBus } from './eventBus'
import request from './request'

/**
 * 通知列表中的一条记录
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
  videoId?: string | null
  targetId?: number | string | null
  targetPreview?: string | null
  content: string
  isRead?: number
  createTime?: string
}

export const notifyUnreadCount = ref(0)
export const notificationRefresh = shallowRef({ received: false })

export interface CommentNotification {
  notificationId: string
  articleId?: string
  videoId?: string
  targetId: string
  senderNickname: string
  articleTitle: string
  targetPreview: string
  content: string
}

export const COMMENT_NOTIFICATION_EVENT = 'notification:comment'
const notificationIdPattern = /^[1-9][0-9]{0,18}$/
const videoIdPattern = /^[a-f0-9]{32}$/

export function receiveNotification(comment: unknown, video?: unknown) {
  if (!signedInOwner()) return
  const preview = comment as Partial<CommentNotification> | undefined
  const isComment = preview && [preview.notificationId, preview.articleId, preview.targetId]
    .every(id => typeof id === 'string' && notificationIdPattern.test(id)) &&
    [preview.senderNickname, preview.articleTitle, preview.targetPreview, preview.content]
      .every(value => typeof value === 'string')

  const v = video as Partial<{ notificationId: string; videoId: string; targetId: string; content: string; senderNickname?: string }> | undefined
  const isVideo = Boolean(
    v &&
      typeof v.notificationId === 'string' && notificationIdPattern.test(v.notificationId) &&
      typeof v.videoId === 'string' && videoIdPattern.test(v.videoId) &&
      typeof v.targetId === 'string' && notificationIdPattern.test(v.targetId) &&
      typeof v.content === 'string',
  )

  scheduleNotificationRefresh(!isComment && !isVideo)
  if (document.visibilityState === 'hidden') return
  if (isComment) {
    eventBus.emit(COMMENT_NOTIFICATION_EVENT, preview)
  } else if (isVideo && v) {
    eventBus.emit(COMMENT_NOTIFICATION_EVENT, {
      notificationId: v.notificationId!,
      videoId: v.videoId!,
      targetId: v.targetId!,
      senderNickname: typeof v.senderNickname === 'string' ? v.senderNickname : '有观众',
      articleTitle: '',
      targetPreview: '',
      content: v.content!,
    } satisfies CommentNotification)
  }
}

const REFRESH_WINDOW_MS = 200
let refreshTimer: ReturnType<typeof setTimeout> | undefined
let receivedNotification = false
let accountGeneration = 0
let unreadRequest: {
  owner: string
  refreshAgain: boolean
  promise: Promise<void>
} | undefined

function signedInOwner() {
  return localStorage.getItem('token') ? localStorage.getItem('userId') : null
}

export async function fetchNotifyUnreadCount() {
  const owner = signedInOwner()
  if (!owner) return
  if (unreadRequest?.owner === owner) return unreadRequest.promise

  const generation = accountGeneration
  const isCurrent = () => generation === accountGeneration && owner === signedInOwner()
  const job = {
    owner,
    refreshAgain: false,
    promise: Promise.resolve().then(async () => {
      while (isCurrent()) {
        job.refreshAgain = false
        try {
          const res = await request.get('/notification/unread-count')
          if (isCurrent()) notifyUnreadCount.value = Number(res.data) || 0
        } catch (error) {
          if (isCurrent()) console.error('[notify] 拉取未读数失败', error)
        }
        if (!job.refreshAgain) break
      }
    }).finally(() => {
      if (unreadRequest === job) unreadRequest = undefined
    })
  }
  unreadRequest = job
  return job.promise
}

export function scheduleNotificationRefresh(received = false) {
  const owner = signedInOwner()
  if (!owner) return
  receivedNotification ||= received
  if (refreshTimer !== undefined) return
  refreshTimer = setTimeout(() => {
    const hasNewNotification = receivedNotification
    refreshTimer = undefined
    receivedNotification = false
    if (owner !== signedInOwner()) return
    notificationRefresh.value = { received: hasNewNotification }
    // An HTTP request already in flight may have read before this change committed.
    if (unreadRequest?.owner === owner) unreadRequest.refreshAgain = true
    else void fetchNotifyUnreadCount()
  }, REFRESH_WINDOW_MS)
}

export function resetNotifyState() {
  accountGeneration++
  clearTimeout(refreshTimer)
  refreshTimer = undefined
  unreadRequest = undefined
  receivedNotification = false
  notifyUnreadCount.value = 0
}

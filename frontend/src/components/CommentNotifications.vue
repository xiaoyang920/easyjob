<template>
  <div class="comment-notifications" aria-live="polite" aria-label="评论提醒">
    <section v-for="notice in notices" :key="notice.notificationId" class="comment-notification"
      @pointerenter="pause(notice.notificationId)" @pointerleave="resume(notice.notificationId, $event.currentTarget)"
      @focusin="pause(notice.notificationId)" @focusout="resume(notice.notificationId, $event.currentTarget, $event.relatedTarget)">
      <span class="comment-notification-icon" aria-hidden="true"><ChatDotRound /></span>
      <RouterLink class="comment-notification-link" :to="notice.path" @click="dismiss(notice.notificationId)">
        <span class="comment-notification-heading"><strong>{{ notice.senderNickname || '有读者' }}</strong> {{ notice.content || '评论了你的文章' }}</span>
        <span v-if="notice.articleTitle" class="comment-notification-article">{{ notice.articleTitle }}</span>
        <span v-if="notice.targetPreview" class="comment-notification-preview">{{ notice.targetPreview }}</span>
        <span class="comment-notification-action">查看评论 <span aria-hidden="true">↗</span></span>
      </RouterLink>
      <button type="button" class="comment-notification-close" aria-label="关闭评论提醒" @click="dismiss(notice.notificationId)">
        <Close aria-hidden="true" />
      </button>
    </section>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, shallowRef, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ChatDotRound, Close } from '@element-plus/icons-vue'
import { useSessionStore } from '@/stores/session'
import { eventBus } from '@/utils/eventBus'
import { COMMENT_NOTIFICATION_EVENT, type CommentNotification } from '@/utils/notification'
import { notificationPath } from '@/utils/notificationTarget'

const VISIBLE_LIMIT = 3
const RECENT_LIMIT = 100
const DISPLAY_TIME_MS = 8000
const session = useSessionStore()
const notices = shallowRef<(CommentNotification & { path: string })[]>([])
const recent = new Set<string>()
const timers = new Map<string, ReturnType<typeof setTimeout>>()

function pause(id: string) {
  clearTimeout(timers.get(id))
  timers.delete(id)
}

function dismiss(id: string) {
  pause(id)
  notices.value = notices.value.filter(notice => notice.notificationId !== id)
}

function startTimer(id: string) {
  pause(id)
  timers.set(id, setTimeout(() => dismiss(id), DISPLAY_TIME_MS))
}

function resume(id: string, card: EventTarget | null, nextFocus: EventTarget | null = document.activeElement) {
  if (!(card instanceof Element) || card.matches(':hover') || (nextFocus instanceof Node && card.contains(nextFocus))) return
  startTimer(id)
}

function show(comment: CommentNotification) {
  const id = comment.notificationId
  if (recent.has(id)) return
  const path = notificationPath({ ...comment, type: 1 })
  if (!path) return
  recent.add(id)
  if (recent.size > RECENT_LIMIT) {
    const oldest = recent.values().next().value
    if (oldest !== undefined) recent.delete(oldest)
  }
  const oldest = notices.value[VISIBLE_LIMIT - 1]
  if (oldest) dismiss(oldest.notificationId)
  notices.value = [{ ...comment, path }, ...notices.value]
  startTimer(id)
}

function clear() {
  timers.forEach(timer => clearTimeout(timer))
  timers.clear()
  recent.clear()
  notices.value = []
}

watch(() => session.userId, clear)
onMounted(() => eventBus.on(COMMENT_NOTIFICATION_EVENT, show))
onUnmounted(() => {
  eventBus.off(COMMENT_NOTIFICATION_EVENT, show)
  clear()
})
</script>

<style scoped>
.comment-notifications {
  position: fixed;
  inset: calc(var(--ej-header-height) + 14px) 18px auto auto;
  display: grid;
  gap: 10px;
  width: min(360px, calc(100vw - 36px));
  z-index: calc(var(--ej-layer-header) + 1);
  pointer-events: none;
}
.comment-notification {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: start;
  gap: 10px;
  padding: 14px 12px 14px 14px;
  color: var(--ej-ink);
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: 16px;
  box-shadow: var(--ej-shadow-lift);
  pointer-events: auto;
}
.comment-notification-icon, .comment-notification-close {
  display: grid;
  place-items: center;
  border-radius: 50%;
}
.comment-notification-icon {
  width: 34px;
  aspect-ratio: 1;
  color: var(--ej-on-color);
  border: 1px solid currentColor;
  background: var(--studio-lime);
}
.comment-notification-icon svg, .comment-notification-close svg { width: 17px; height: 17px; }
.comment-notification-link { display: grid; gap: 4px; color: inherit; text-decoration: none; }
.comment-notification-heading { font-size: 14px; overflow-wrap: anywhere; }
.comment-notification-article { color: var(--ej-muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.comment-notification-preview { font-size: 13px; white-space: pre-wrap; overflow-wrap: anywhere; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
.comment-notification-action { font-size: 12px; font-weight: 600; margin-top: 2px; }
.comment-notification-link:hover .comment-notification-action { text-decoration: underline; }
.comment-notification-close { width: 28px; height: 28px; border: 0; background: transparent; color: inherit; cursor: pointer; }
.comment-notification-close:hover { background: var(--ej-canvas); }
</style>

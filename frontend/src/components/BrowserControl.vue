<template>
  <div v-if="link" class="browser-control">
    <span role="status">{{ link.state === 'paused' ? '你已接手网页' : link.working ? 'AI 正在操作浏览器' : '浏览器已连接' }}</span>
    <span v-if="link.target?.origin" class="browser-target" :title="link.target.origin">{{ link.target.origin }}</span>
    <button v-if="link.canResume && link.target" type="button" :disabled="busy" @click="focus">查看任务页</button>
    <button v-if="link.working && link.target && link.extensionId" type="button" :disabled="busy" @click="takeover">接手</button>
    <button type="button" :disabled="busy" @click="disconnect">断开</button>
    <span v-if="error" role="alert">{{ error }}</span>
  </div>
  <div v-else-if="ready" class="browser-control" role="status">浏览器助手已就绪，操作前会请求授权</div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { createBrowserPresence } from '@/utils/browserPresence'
import request from '@/utils/request'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from '@/utils/eventBus'
import { sendBrowserExtension } from '@/utils/browserExtension'

type Link = { sessionId: string; state: 'connected' | 'paused'; extensionId?: string; working?: boolean;
  canResume?: boolean; target?: { origin?: string } }

const props = defineProps<{ conversationId: string | null; refreshKey: number }>()
const emit = defineEmits<{ status: [state: string, sessionId: string | null] }>()
const link = ref<Link | null>(null)
const busy = ref(false)
const error = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let revision = 0
const ready = ref(false)
const presence = createBrowserPresence(
  async () => (await request.get('/agent/browser', { params: { probe: true } })).data,
  value => { ready.value = value },
)
defineExpose({ getPresence: presence.current })
function expired() { presence.stop(); reset() }
function authenticated() { presence.stop(); presence.start(); changed() }

function update(value: Link | null) {
  link.value = value
  emit('status', value?.state || 'disconnected', value?.sessionId || null)
}

async function poll() {
  clearTimeout(timer)
  const attempt = ++revision
  if (!props.conversationId || !localStorage.getItem('userId')) { update(null); return }
  try {
    const { data } = await request.get('/agent/browser')
    if (attempt !== revision) return
    update(String(data?.conversationId ?? '') === props.conversationId &&
      ['connected', 'paused'].includes(data?.state) ? data : null)
  } catch {
    if (attempt === revision) update(null)
  } finally {
    if (attempt === revision && link.value) timer = setTimeout(poll, 1500)
  }
}

async function operate(action: (link: Link) => Promise<unknown>) {
  const current = link.value
  if (!current || busy.value) return
  busy.value = true
  error.value = ''
  try { await action(current) }
  catch (reason) { error.value = reason instanceof Error ? reason.message : '浏览器操作失败，请重试。' }
  finally { busy.value = false; void poll() }
}

const focus = () => operate(current => request.post('/agent/browser/focus', {
  sessionId: current.sessionId, conversationId: props.conversationId,
}))
const takeover = () => operate(async current => {
  const reply = await sendBrowserExtension(current.extensionId!, { type: 'easyjob-browser-takeover', sessionId: current.sessionId }, 4000)
  if (!reply?.accepted) throw new Error('任务已结束或扩展暂不可用。')
})
const disconnect = () => operate(current => request.delete('/agent/browser', { params: { sessionId: current.sessionId } }))

function reset() { revision++; clearTimeout(timer); update(null) }
function changed() { reset(); void poll() }
watch(() => props.conversationId, changed)
watch(() => props.refreshKey, poll)
onMounted(() => {
  presence.start()
  window.addEventListener('focus', presence.start)
  eventBus.on(EVENT_AUTH_EXPIRED, expired)
  eventBus.on(EVENT_AUTH_CHANGED, authenticated)
  window.addEventListener('focus', poll)
  void poll()
})
onUnmounted(() => {
  presence.stop()
  window.removeEventListener('focus', presence.start)
  reset()
  eventBus.off(EVENT_AUTH_EXPIRED, expired)
  eventBus.off(EVENT_AUTH_CHANGED, authenticated)
  window.removeEventListener('focus', poll)
})
</script>

<style scoped>
.browser-control { display: flex; align-items: center; flex-wrap: wrap; gap: .5rem; padding: .375rem .875rem; font-size: .8125rem; }
.browser-target { max-width: min(14rem, 65vw); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.browser-control button { border: 1px solid currentColor; border-radius: 20px; padding: 4px 10px; background: transparent; color: inherit; cursor: pointer; }
.browser-control button:disabled { opacity: .5; cursor: default; }
</style>

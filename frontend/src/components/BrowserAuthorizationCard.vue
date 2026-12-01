<template>
  <section class="browser-authorization" aria-label="浏览器授权">
    <strong>允许 AI 操作 {{ origin }}？</strong>
    <p>{{ purpose }}</p>
    <p v-if="expired">这次授权已过期，可以继续用已有资料回答。</p>
    <p v-else-if="error" role="alert">{{ error }}</p>
    <div class="authorization-actions">
      <AppButton v-if="!expired && !extensionMissing" size="small" :disabled="busy || connecting || checking" @click="allow">
        {{ connecting ? '正在连接…' : chromeGrant ? '授予 Chrome 网站访问权限' : '允许并继续' }}
      </AppButton>
      <AppButton size="small" :disabled="busy" @click="decide('deny')">用已有资料回答</AppButton>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import AppButton from '@/components/AppButton.vue'
import request from '@/utils/request'
import { sendBrowserExtension } from '@/utils/browserExtension'

type Grant = { connected?: boolean; extensionId: string; ticket: string; sessionId: string }

const props = defineProps<{ conversationId: string; runId: string; pauseId: string; expiresAt: number;
  origin: string; purpose: string; busy: boolean }>()
const emit = defineEmits<{ decision: ['allow' | 'deny']; connected: [] }>()
const connecting = ref(false)
const checking = ref(true)
const extensionMissing = ref(false)
const extensionAccess = ref<{ id: string; granted: boolean } | null>(null)
const chromeGrant = ref<Grant | null>(null)
const error = ref('')
const now = ref(Date.now())
const expired = computed(() => now.value >= props.expiresAt)
let disposed = false
let attempt = 0
let timeoutHandled = false
let timer: ReturnType<typeof setInterval>

onMounted(() => {
  timer = setInterval(() => { now.value = Date.now() }, 1000)
  void checkExtension()
})
onUnmounted(() => { disposed = true; clearInterval(timer) })
watch([expired, () => props.busy], ([isExpired, busy]) => {
  if (isExpired && !busy && !timeoutHandled) {
    timeoutHandled = true
    decide('deny')
  }
}, { immediate: true })

function decide(decision: 'allow' | 'deny') {
  if (disposed || props.busy) return
  attempt++
  connecting.value = false
  emit('decision', decision)
}

function reportMissingExtension() {
  extensionMissing.value = true
  error.value = '无法联系 EasyJob 扩展。可安装或重新加载扩展，或使用已有资料继续。'
}

async function checkExtension() {
  try {
    const { data } = await request.get('/agent/browser')
    if (disposed || expired.value || !data?.extensionId ||
        (data.state === 'connected' && String(data.conversationId) === props.conversationId)) return
    const reply = await sendBrowserExtension(data.extensionId, { type: 'easyjob-browser-permission' }, 2000)
    if (disposed || connecting.value || attempt || expired.value) return
    if (!reply) reportMissingExtension()
    else extensionAccess.value = { id: data.extensionId, granted: reply.accepted === true }
  } catch { /* The explicit allow path can retry the status and connection. */ }
  finally { if (!disposed) checking.value = false }
}

async function allow() {
  if (props.busy || connecting.value || checking.value || expired.value) return
  const current = ++attempt
  const valid = () => !disposed && attempt === current && !expired.value
  connecting.value = true
  error.value = ''
  try {
    const interactive = chromeGrant.value !== null
    const access = extensionAccess.value
    if (!interactive && access && !access.granted) {
      const reply = await sendBrowserExtension(access.id, { type: 'easyjob-browser-permission', interactive: true })
      if (!valid()) return
      if (!reply) { reportMissingExtension(); return }
      if (!reply.accepted) throw new Error('Chrome 未授予网站访问权限。')
      access.granted = true
    }
    const grant: Grant = chromeGrant.value || (await request.post('/agent/browser/authorization/ticket', {
      conversationId: props.conversationId, runId: props.runId, pauseId: props.pauseId,
    })).data
    if (!valid()) return
    if (!grant.connected) {
      const reply = await sendBrowserExtension(grant.extensionId, {
        type: interactive ? 'easyjob-browser-authorize' : 'easyjob-browser-connect',
        ticket: grant.ticket, scoped: true,
      })
      if (!valid()) return
      if (!reply) {
        reportMissingExtension()
        return
      }
      if (reply.reason === 'permission_required') {
        chromeGrant.value = grant
        error.value = 'Chrome 还需要授予扩展网站访问权限。'
        return
      }
      if (!reply.accepted) throw new Error(reply.reason === 'denied' ? 'Chrome 未授予网站访问权限。' : '无法连接浏览器扩展。')
      for (let i = 0; i < 20; i++) {
        const { data } = await request.get('/agent/browser')
        if (!valid()) return
        if (data?.sessionId === grant.sessionId && data.state === 'connected') break
        if (i === 19) throw new Error('浏览器连接未完成。请重新加载扩展后重试。')
        await new Promise(resolve => setTimeout(resolve, 350))
      }
    }
    chromeGrant.value = null
    emit('connected')
    decide('allow')
  } catch (reason) {
    if (valid()) {
      chromeGrant.value = null
      error.value = reason instanceof Error ? reason.message : '无法连接浏览器扩展。'
    }
  } finally {
    if (attempt === current) connecting.value = false
  }
}
</script>

<style scoped>
.browser-authorization {
  max-width: 34rem;
  padding: 1rem 1.125rem;
  border: 1px solid var(--ej-line, currentColor);
  border-radius: 1rem;
  background: var(--ej-surface);
  overflow-wrap: anywhere;
}
.browser-authorization p { margin: .4rem 0 .8rem; }
.authorization-actions { display: flex; flex-wrap: wrap; gap: .5rem; }
</style>

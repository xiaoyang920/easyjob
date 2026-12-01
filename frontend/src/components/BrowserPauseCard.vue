<template>
  <section class="browser-pause" aria-label="浏览器任务已暂停">
    <strong>{{ expired ? '浏览器授权已失效' : message ? '需要你先处理当前网页' : '你正在控制任务页' }}</strong>
    <p v-if="!expired && message" class="browser-pause-reason">{{ message }}</p>
    <p v-if="target">{{ target }}</p>
    <p v-if="expired">可以结束本轮，再发送请求重新授权。</p>
    <p v-else>处理好网页后，可交还给 AI 继续。授权剩余 {{ timeLeft }}。</p>
    <div class="browser-pause-actions">
      <button v-if="!expired" type="button" :disabled="busy" @click="$emit('focus')">查看任务页</button>
      <button v-if="!expired" type="button" :disabled="busy" @click="$emit('resume')">交还 AI 继续</button>
      <button type="button" :disabled="busy" @click="$emit('end')">结束本轮</button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'

const props = defineProps<{ target?: string; message?: string; expiresAt: number; connected: boolean; busy: boolean }>()
defineEmits<{ focus: []; resume: []; end: [] }>()
const now = ref(Date.now())
const remaining = computed(() => Math.max(0, Math.ceil((props.expiresAt - now.value) / 1000)))
const expired = computed(() => !props.connected || remaining.value === 0)
const timeLeft = computed(() => `${Math.floor(remaining.value / 60)}:${String(remaining.value % 60).padStart(2, '0')}`)
let ticker: ReturnType<typeof setInterval>
onMounted(() => { ticker = setInterval(() => { now.value = Date.now() }, 1000) })
onUnmounted(() => clearInterval(ticker))
</script>

<style scoped>
.browser-pause { border: 1px solid var(--ej-ink); border-radius: 14px; padding: 12px 16px; margin-top: 10px; }
.browser-pause p { margin: 5px 0; overflow-wrap: anywhere; }
.browser-pause-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.browser-pause-actions button { color: inherit; background: transparent; border: 1px solid currentColor;
  border-radius: 16px; padding: 5px 10px; cursor: pointer; }
.browser-pause-actions button:disabled { opacity: .55; cursor: default; }
</style>

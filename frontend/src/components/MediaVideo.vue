<template>
  <video ref="video" controls playsinline preload="metadata" :poster="url + 'cover'" @error="onError" />
  <div class="controls">
    <span>{{ mode }}<template v-if="current"> · {{ current }}</template></span>
    <label v-if="levels.length > 1">清晰度
      <select v-model.number="quality" @change="change">
        <option :value="-1">自动</option>
        <option v-for="(label, i) in levels" :key="i" :value="i">{{ label }}</option>
      </select>
    </label>
  </div>
</template>
<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import type Hls from 'hls.js'

const props = defineProps<{ url: string; hls: boolean }>()
const emit = defineEmits<{failed: []}>()
const video = ref<HTMLVideoElement>()
const levels = ref<string[]>([])
const quality = ref(-1)
const mode = ref('正在加载')
const current = ref('')
let engine: Hls | undefined
let disposed = false
function change() {
  if (engine) engine.nextLevel = quality.value
}
function fallback() {
  if (disposed || !video.value || mode.value === 'MP4') return
  mode.value = 'MP4'
  const player = video.value
  const time = player.currentTime
  const resume = !player.paused
  engine?.destroy()
  engine = undefined
  levels.value = []
  current.value = ''
  player.src = props.url + 'stream'
  player.addEventListener('loadedmetadata', () => {
    if (time) player.currentTime = time
    if (resume) void player.play().catch(() => {})
  }, { once: true })
}
function onError() {
  if (disposed) return
  if (mode.value === 'MP4') emit('failed')
  else fallback()
}
onMounted(async () => {
  const player = video.value!
  if (!props.hls) return fallback()
  try {
    const { default: Hls } = await import('hls.js')
    if (disposed) return
    if (Hls.isSupported()) {
      const hls = new Hls({ maxBufferLength: 30 })
      engine = hls
      mode.value = 'HLS'
      hls.on(Hls.Events.MANIFEST_PARSED, (_, info) => {
        levels.value = info.levels.map(level => Math.min(level.width, level.height) + 'p')
      })
      hls.on(Hls.Events.LEVEL_SWITCHED, (_, info) => { current.value = levels.value[info.level] || '' })
      hls.on(Hls.Events.ERROR, (_, info) => { if (info.fatal) fallback() })
      hls.loadSource(props.url + 'master.m3u8')
      hls.attachMedia(player)
    } else if (player.canPlayType('application/vnd.apple.mpegurl')) {
      mode.value = 'HLS · 自动'
      player.src = props.url + 'master.m3u8'
    } else fallback()
  } catch { fallback() }
})
onBeforeUnmount(() => {
  disposed = true
  engine?.destroy()
})
</script>
<style scoped>
video { width:100%; max-height:56vh; display:block; margin:16px 0 0; background:#111; border-radius:12px }
.controls { display:flex; justify-content:space-between; align-items:center; margin-top:12px; font-size:14px; color:var(--ej-muted) }
select { margin-left:6px; border:1px solid var(--ej-line); border-radius:14px; color:var(--ej-ink); background:var(--ej-surface); padding:5px 10px }
</style>

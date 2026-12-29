<template>
  <div class="media-video">
    <div class="video-stage">
      <video
        ref="video"
        controls
        :autoplay="autoplay"
        playsinline
        preload="metadata"
        :poster="url + 'cover'"
        @error="onError"
        @waiting="buffering = true"
        @playing="buffering = false; emit('started')"
        @canplay="buffering = false"
      />
      <div v-if="buffering" class="stage-status" role="status" aria-live="polite">
        <LoaderCircle :size="16" class="spin" />
        <span>正在缓冲…</span>
      </div>
    </div>

    <div class="controls">
      <div class="status-group">
        <span class="mode-pill" :class="{ hls: mode.startsWith('HLS') }">{{ mode }}</span>
        <span v-if="current" class="res-pill">{{ current }}</span>
        <span v-if="fallbackNotice" class="fallback-hint">已自动切换至兼容播放</span>
      </div>

      <div class="control-group">
        <label class="ctrl-label">
          <span>倍速</span>
          <select v-model.number="speed" aria-label="播放倍速" @change="changeSpeed">
            <option v-for="rate in rates" :key="rate" :value="rate">{{ rate }}x</option>
          </select>
        </label>

        <label v-if="levels.length > 1" class="ctrl-label">
          <span>清晰度</span>
          <select v-model.number="quality" aria-label="清晰度" @change="change">
            <option :value="-1">自动</option>
            <option v-for="(label, i) in levels" :key="i" :value="i">{{ label }}</option>
          </select>
        </label>

        <button
          v-if="pipSupported"
          type="button"
          class="pip-btn"
          title="画中画"
          aria-label="画中画"
          @click="togglePip"
        >
          <PictureInPicture2 :size="15" />
        </button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { LoaderCircle, PictureInPicture2 } from '@lucide/vue'
import type Hls from 'hls.js'

const props = defineProps<{ url: string; hls: boolean; autoplay?: boolean }>()
const emit = defineEmits<{ failed: []; started: [] }>()

const video = ref<HTMLVideoElement>()
const levels = ref<string[]>([])
const quality = ref(-1)
const speed = ref(1)
const rates = [0.75, 1, 1.25, 1.5, 2]
const mode = ref('正在加载')
const current = ref('')
const buffering = ref(false)
const fallbackNotice = ref(false)
const pipSupported = ref(false)

let engine: Hls | undefined
let disposed = false

function change() {
  if (engine) engine.nextLevel = quality.value
}

function changeSpeed() {
  if (video.value) video.value.playbackRate = speed.value
}

async function togglePip() {
  const player = video.value
  if (!player) return
  try {
    if (document.pictureInPictureElement === player) {
      await document.exitPictureInPicture()
    } else {
      await player.requestPictureInPicture()
    }
  } catch {
    /* ignore unsupported / cancelled PiP */
  }
}

function fallback(fromError = false) {
  if (disposed || !video.value || mode.value === 'MP4') return
  mode.value = 'MP4'
  fallbackNotice.value = fromError
  const player = video.value
  const time = player.currentTime
  const resume = !player.paused
  engine?.destroy()
  engine = undefined
  levels.value = []
  current.value = ''
  player.src = props.url + 'stream'
  player.playbackRate = speed.value
  player.addEventListener(
    'loadedmetadata',
    () => {
      if (time) player.currentTime = time
      if (resume) void player.play().catch(() => {})
    },
    { once: true },
  )
}

function onError() {
  if (disposed) return
  if (mode.value === 'MP4') emit('failed')
  else fallback(true)
}

onMounted(async () => {
  const player = video.value!
  pipSupported.value = Boolean(document.pictureInPictureEnabled && player.requestPictureInPicture)
  if (!props.hls) return fallback(false)
  try {
    const { default: Hls } = await import('hls.js')
    if (disposed) return
    if (Hls.isSupported()) {
      const hls = new Hls({ maxBufferLength: 30 })
      engine = hls
      mode.value = 'HLS'
      hls.on(Hls.Events.MANIFEST_PARSED, (_, info) => {
        levels.value = info.levels.map((level) => Math.min(level.width, level.height) + 'p')
      })
      hls.on(Hls.Events.LEVEL_SWITCHED, (_, info) => {
        current.value = levels.value[info.level] || ''
      })
      hls.on(Hls.Events.ERROR, (_, info) => {
        if (info.fatal) fallback(true)
      })
      hls.loadSource(props.url + 'master.m3u8')
      hls.attachMedia(player)
    } else if (player.canPlayType('application/vnd.apple.mpegurl')) {
      mode.value = 'HLS · 自动'
      player.src = props.url + 'master.m3u8'
    } else {
      fallback(false)
    }
  } catch {
    fallback(true)
  }
})

onBeforeUnmount(() => {
  disposed = true
  engine?.destroy()
})
</script>

<style scoped>
.media-video {
  display: grid;
  gap: 12px;
}

.video-stage {
  position: relative;
  border-radius: 14px;
  overflow: hidden;
  background: #0f0f0d;
  border: 1px solid var(--ej-line);
  aspect-ratio: 16 / 9;
  max-height: 62vh;
  display: grid;
  place-items: center;
}

video {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
  background: #0f0f0d;
}

.stage-status {
  position: absolute;
  top: 12px;
  right: 12px;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  background: #11110fcc;
  color: #f2eee5;
  font-size: 12px;
  font-weight: 600;
  pointer-events: none;
  backdrop-filter: blur(8px);
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.controls {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 2px 2px 0;
  font-size: 13px;
  color: var(--ej-muted);
}

.status-group,
.control-group {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.mode-pill,
.res-pill {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  letter-spacing: 0.02em;
}

.mode-pill.hls {
  background: color-mix(in srgb, var(--studio-lime) var(--ej-tint), var(--ej-surface));
  border-color: var(--ej-ink);
  color: var(--ej-ink);
}

.fallback-hint {
  font-size: 12px;
  color: var(--ej-muted);
}

.ctrl-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--ej-muted);
}

select {
  appearance: auto;
  border: 1px solid var(--ej-line);
  border-radius: 999px;
  color: var(--ej-ink);
  background: var(--ej-canvas);
  padding: 5px 10px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: border-color 180ms ease;
}

select:hover,
select:focus-visible {
  border-color: var(--ej-ink);
}

.pip-btn {
  display: inline-grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  cursor: pointer;
  transition: background 180ms ease, border-color 180ms ease, color 180ms ease;
}

.pip-btn:hover {
  background: var(--studio-lime);
  border-color: var(--ej-ink);
  color: var(--ej-on-color);
}
</style>

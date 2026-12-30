<template>
  <section ref="stageEl" class="studio-player" :class="[`tone-${video.theme}`, { playing, fullscreen }]">
    <!-- Future real HLS bridge: when hlsUrl is provided by media-service, mount MediaVideo directly -->
    <MediaVideo v-if="hlsUrl" :url="hlsUrl" :hls="video.hls" />

    <template v-else>
      <div class="cinema-canvas" @click="togglePlay">
        <div class="canvas-grid" aria-hidden="true" />
        <div class="canvas-glow" aria-hidden="true" />

        <div class="canvas-top">
          <span class="stream-badge">
            <i class="live-dot" :class="{ active: playing }" />
            <span>HLS · {{ activeQualityLabel }}</span>
          </span>
          <span class="chapter-pill">{{ activeChapter.label }}</span>
        </div>

        <div class="canvas-center">
          <span class="stage-code">{{ video.coverCode }}</span>
          <h2 class="stage-headline">{{ activeChapter.label }}</h2>
          <p class="stage-desc">{{ activeChapter.summary }}</p>

          <button
            type="button"
            class="center-play-btn"
            :class="{ hidden: playing }"
            :aria-label="playing ? '暂停播放' : '开始播放'"
            @click.stop="togglePlay"
          >
            <Pause v-if="playing" :size="26" />
            <Play v-else :size="26" />
          </button>
        </div>

        <div v-if="showSubtitles && activeSubtitle" class="subtitle-bar" aria-live="off">
          <span>{{ activeSubtitle.text }}</span>
        </div>
      </div>

      <!-- Scrubbable Timeline + Chapter Markers -->
      <div class="controls-dock">
        <div
          ref="railEl"
          class="timeline"
          role="slider"
          aria-label="播放进度"
          :aria-valuemin="0"
          :aria-valuemax="video.durationSec"
          :aria-valuenow="Math.floor(currentTime)"
          tabindex="0"
          @click="seekFromPointer"
          @keydown.left.prevent="seekBy(-10)"
          @keydown.right.prevent="seekBy(10)"
        >
          <div class="timeline-track">
            <div class="timeline-buffer" :style="{ width: Math.min(100, progressPct + 18) + '%' }" />
            <div class="timeline-fill" :style="{ width: progressPct + '%' }" />
            <button
              v-for="ch in video.chapters"
              :key="ch.timeSec"
              type="button"
              class="chapter-dot"
              :style="{ left: (ch.timeSec / video.durationSec) * 100 + '%' }"
              :title="`${formatVideoTime(ch.timeSec)} ${ch.label}`"
              :aria-label="`跳转到章节 ${ch.label}`"
              @click.stop="seekTo(ch.timeSec, true)"
            />
          </div>
          <span class="timeline-thumb" :style="{ left: progressPct + '%' }" />
        </div>

        <div class="controls-row">
          <div class="controls-left">
            <button type="button" class="ctrl-icon primary" :aria-label="playing ? '暂停' : '播放'" @click="togglePlay">
              <Pause v-if="playing" :size="16" />
              <Play v-else :size="16" />
            </button>
            <button type="button" class="ctrl-icon" title="后退 10 秒" aria-label="后退 10 秒" @click="seekBy(-10)">
              <RotateCcw :size="15" />
            </button>
            <button type="button" class="ctrl-icon" title="前进 10 秒" aria-label="前进 10 秒" @click="seekBy(10)">
              <RotateCw :size="15" />
            </button>
            <span class="timecode">{{ formatVideoTime(currentTime) }} <i>/ {{ formatVideoTime(video.durationSec) }}</i></span>
          </div>

          <div class="controls-right">
            <button
              type="button"
              class="ctrl-pill"
              :class="{ active: showSubtitles }"
              @click="showSubtitles = !showSubtitles"
            >
              字幕
            </button>

            <label class="ctrl-select-wrap">
              <span class="sr-only">播放倍速</span>
              <select v-model.number="speed" aria-label="播放倍速">
                <option v-for="rate in rates" :key="rate" :value="rate">{{ rate }}x</option>
              </select>
            </label>

            <label class="ctrl-select-wrap">
              <span class="sr-only">清晰度</span>
              <select v-model="quality" aria-label="清晰度">
                <option value="auto">自动</option>
                <option v-if="video.maxQuality === '1080p'" value="1080p">1080p</option>
                <option value="720p">720p</option>
                <option value="360p">360p</option>
              </select>
            </label>

            <button type="button" class="ctrl-icon" :aria-label="muted ? '取消静音' : '静音'" @click="muted = !muted">
              <VolumeX v-if="muted" :size="15" />
              <Volume2 v-else :size="15" />
            </button>

            <button type="button" class="ctrl-icon" :aria-label="fullscreen ? '退出全屏' : '全屏播放'" @click="toggleFullscreen">
              <Minimize2 v-if="fullscreen" :size="15" />
              <Maximize2 v-else :size="15" />
            </button>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Maximize2, Minimize2, Pause, Play, RotateCcw, RotateCw, Volume2, VolumeX } from '@lucide/vue'
import MediaVideo from '@/components/MediaVideo.vue'
import { formatVideoTime, type ShowcaseVideo } from '@/data/videoShowcase'

const props = defineProps<{
  video: ShowcaseVideo
  hlsUrl?: string
}>()

const emit = defineEmits<{
  'update:currentTime': [seconds: number]
}>()

const stageEl = ref<HTMLElement>()
const railEl = ref<HTMLElement>()

const playing = ref(false)
const currentTime = ref(0)
const speed = ref(1)
const quality = ref('auto')
const muted = ref(false)
const showSubtitles = ref(true)
const fullscreen = ref(false)
const rates = [0.75, 1, 1.25, 1.5, 2]

let raf = 0
let lastTick = 0

const progressPct = computed(() =>
  props.video.durationSec > 0 ? Math.min(100, (currentTime.value / props.video.durationSec) * 100) : 0,
)

const activeQualityLabel = computed(() =>
  quality.value === 'auto' ? `${props.video.maxQuality} 自动` : quality.value,
)

const activeChapter = computed(() => {
  const chapters = props.video.chapters
  return [...chapters].reverse().find((c) => currentTime.value >= c.timeSec) || chapters[0]
})

const activeSubtitle = computed(() =>
  props.video.transcript.find(
    (line) => currentTime.value >= line.startSec && currentTime.value < line.endSec,
  ) || props.video.transcript[0],
)

function step(now: number) {
  if (!playing.value) return
  if (lastTick) {
    const dt = Math.min(0.25, (now - lastTick) / 1000) * speed.value
    const next = currentTime.value + dt
    if (next >= props.video.durationSec) {
      currentTime.value = props.video.durationSec
      playing.value = false
      emit('update:currentTime', currentTime.value)
      return
    }
    currentTime.value = next
    emit('update:currentTime', currentTime.value)
  }
  lastTick = now
  raf = requestAnimationFrame(step)
}

function startLoop() {
  cancelAnimationFrame(raf)
  lastTick = 0
  raf = requestAnimationFrame(step)
}

function togglePlay() {
  if (currentTime.value >= props.video.durationSec) {
    currentTime.value = 0
  }
  playing.value = !playing.value
  if (playing.value) startLoop()
  else cancelAnimationFrame(raf)
}

function seekTo(seconds: number, autoPlay = false) {
  currentTime.value = Math.max(0, Math.min(props.video.durationSec, seconds))
  emit('update:currentTime', currentTime.value)
  if (autoPlay && !playing.value) {
    playing.value = true
    startLoop()
  }
}

function seekBy(delta: number) {
  seekTo(currentTime.value + delta)
}

function seekFromPointer(event: MouseEvent) {
  const rail = railEl.value
  if (!rail) return
  const rect = rail.getBoundingClientRect()
  const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, rect.width)))
  seekTo(ratio * props.video.durationSec)
}

async function toggleFullscreen() {
  try {
    if (document.fullscreenElement) {
      await document.exitFullscreen()
    } else if (stageEl.value?.requestFullscreen) {
      await stageEl.value.requestFullscreen()
    }
  } catch {
    /* ignore */
  }
}

function onFullscreenChange() {
  fullscreen.value = Boolean(document.fullscreenElement)
}

watch(
  () => props.video.id,
  () => {
    cancelAnimationFrame(raf)
    playing.value = false
    currentTime.value = 0
    quality.value = 'auto'
    speed.value = 1
    emit('update:currentTime', 0)
  },
)

onMounted(() => {
  document.addEventListener('fullscreenchange', onFullscreenChange)
})

onBeforeUnmount(() => {
  cancelAnimationFrame(raf)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
})

defineExpose({ seekTo, togglePlay })
</script>

<style scoped>
.studio-player {
  --tone: var(--studio-coral-soft);
  border: 1.5px solid var(--ej-ink);
  border-radius: 22px;
  overflow: hidden;
  background: #121210;
  box-shadow: var(--ej-shadow-lift);
}

.studio-player.tone-violet {
  --tone: var(--studio-violet);
}

.studio-player.tone-lime {
  --tone: var(--studio-lime);
}

.cinema-canvas {
  position: relative;
  aspect-ratio: 16 / 9;
  width: 100%;
  background: linear-gradient(155deg, #191816 0%, #0d0d0c 100%);
  color: #f4f1ea;
  cursor: pointer;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: clamp(14px, 2.4vw, 24px);
}

.canvas-grid {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(to right, #ffffff09 1px, transparent 1px),
    linear-gradient(to bottom, #ffffff09 1px, transparent 1px);
  background-size: 32px 32px;
  pointer-events: none;
}

.canvas-glow {
  position: absolute;
  inset: 0;
  background: radial-gradient(circle at 78% 22%, color-mix(in srgb, var(--tone) 32%, transparent), transparent 56%);
  pointer-events: none;
  transition: opacity 300ms ease;
}

.canvas-top {
  position: relative;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.stream-badge,
.chapter-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 11px;
  border-radius: 999px;
  background: #11110fcc;
  border: 1px solid #ffffff24;
  font-size: 11px;
  font-weight: 700;
  color: #f4f1ea;
  backdrop-filter: blur(8px);
}

.live-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #8a877f;
}

.live-dot.active {
  background: var(--studio-lime);
  box-shadow: 0 0 8px var(--studio-lime);
}

.canvas-center {
  position: relative;
  z-index: 2;
  max-width: 660px;
  margin: auto 0;
  padding: 8px 0;
  display: grid;
  gap: 8px;
}

.stage-code {
  font-family: var(--code-font, monospace);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.16em;
  color: var(--tone);
}

.stage-headline {
  margin: 0;
  font-size: clamp(20px, 2.8vw, 32px);
  font-weight: 850;
  line-height: 1.25;
  letter-spacing: -0.03em;
  color: #fffdf7;
}

.stage-desc {
  margin: 0;
  font-size: clamp(12px, 1.3vw, 14px);
  line-height: 1.65;
  color: #cfc9bc;
  max-width: 540px;
}

.center-play-btn {
  margin-top: 10px;
  width: 58px;
  height: 58px;
  border-radius: 50%;
  border: 2px solid #11110f;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  display: grid;
  place-items: center;
  cursor: pointer;
  box-shadow: 4px 4px 0 #00000088;
  transition: transform 240ms var(--studio-spring), opacity 200ms ease;
}

.center-play-btn svg {
  margin-left: 2px;
}

.center-play-btn:hover {
  transform: scale(1.08);
}

.center-play-btn.hidden {
  opacity: 0;
  pointer-events: none;
}

.cinema-canvas:hover .center-play-btn.hidden {
  opacity: 0.9;
  pointer-events: auto;
}

.subtitle-bar {
  position: relative;
  z-index: 2;
  align-self: center;
  max-width: min(88%, 680px);
  text-align: center;
  padding: 7px 16px;
  border-radius: 10px;
  background: #0d0d0cd9;
  border: 1px solid #ffffff1c;
  color: #fffdf7;
  font-size: clamp(12px, 1.25vw, 14px);
  line-height: 1.55;
  backdrop-filter: blur(8px);
}

/* Controls Dock */
.controls-dock {
  background: #171614;
  border-top: 1px solid #ffffff1a;
  padding: 10px 16px 12px;
  display: grid;
  gap: 10px;
  color: #f2eee5;
}

.timeline {
  position: relative;
  height: 18px;
  display: flex;
  align-items: center;
  cursor: pointer;
}

.timeline-track {
  position: relative;
  width: 100%;
  height: 5px;
  border-radius: 999px;
  background: #ffffff24;
  overflow: visible;
}

.timeline-buffer {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: 999px;
  background: #ffffff28;
}

.timeline-fill {
  position: absolute;
  inset: 0 auto 0 0;
  border-radius: 999px;
  background: var(--studio-lime);
}

.chapter-dot {
  position: absolute;
  top: 50%;
  transform: translate(-50%, -50%);
  width: 9px;
  height: 9px;
  padding: 0;
  border-radius: 50%;
  border: 1.5px solid #171614;
  background: #fffdf7;
  cursor: pointer;
  z-index: 2;
  transition: transform 160ms ease, background 160ms ease;
}

.chapter-dot:hover {
  transform: translate(-50%, -50%) scale(1.4);
  background: var(--studio-coral);
}

.timeline-thumb {
  position: absolute;
  top: 50%;
  transform: translate(-50%, -50%);
  width: 13px;
  height: 13px;
  border-radius: 50%;
  background: var(--studio-lime);
  border: 2px solid #11110f;
  pointer-events: none;
  z-index: 3;
}

.controls-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.controls-left,
.controls-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ctrl-icon {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  border: 1px solid #ffffff26;
  background: #23221f;
  color: #f2eee5;
  display: grid;
  place-items: center;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease, border-color 160ms ease;
}

.ctrl-icon.primary {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--studio-lime);
}

.ctrl-icon:hover {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--studio-lime);
}

.timecode {
  font-size: 12px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  margin-left: 4px;
}

.timecode i {
  font-style: normal;
  color: #9b968c;
}

.ctrl-pill {
  padding: 5px 10px;
  border-radius: 999px;
  border: 1px solid #ffffff28;
  background: #23221f;
  color: #cfc9bc;
  font: inherit;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.ctrl-pill.active {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--studio-lime);
}

.ctrl-select-wrap select {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid #ffffff28;
  background: #23221f;
  color: #f2eee5;
  font: inherit;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
}

@media (max-width: 640px) {
  .cinema-canvas {
    aspect-ratio: auto;
    min-height: 248px;
    padding: 12px 14px;
    gap: 10px;
  }

  .canvas-center {
    padding: 2px 0;
    gap: 5px;
  }

  .stage-headline {
    font-size: 18px;
  }

  .stage-desc {
    font-size: 12px;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }

  .center-play-btn {
    width: 44px;
    height: 44px;
    margin-top: 4px;
  }

  .subtitle-bar {
    max-width: 100%;
    padding: 6px 10px;
    font-size: 12px;
  }
}
</style>

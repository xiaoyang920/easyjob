<template>
  <div class="bili-player" :class="{ 'is-playing': open, 'is-paused': paused }">
    <!-- Poster state before playback (preserves test selector: button "播放 <title>") -->
    <button
      v-if="!open"
      type="button"
      class="poster"
      :aria-label="'播放 ' + video.title"
      @click="startPlayback"
    >
      <img :src="contentUrl(video.id) + 'cover'" alt="" fetchpriority="high" />
      <span class="poster-scrim" aria-hidden="true" />
      <span class="poster-play-icon" aria-hidden="true">
        <Play :size="30" fill="currentColor" />
      </span>
      <span class="poster-bottom-bar" aria-hidden="true">
        <span class="poster-meta-tag">{{ video.hls ? 'HLS 自适应' : '高清原画' }}</span>
        <span class="poster-duration">{{ runtime(video.duration) }}</span>
      </span>
    </button>

    <!-- Error state -->
    <div v-else-if="failed" class="player-failed" role="status">
      <p>暂时无法播放，视频可能已撤回或网络波动。</p>
      <button type="button" class="retry-btn" @click="retryPlayback">重新加载</button>
    </div>

    <!-- Custom Bilibili-style Video Stage -->
    <div
      v-else
      ref="stageRef"
      class="player-stage"
      :class="{
        'controls-visible': controlsVisible || paused || activePopover !== '',
        'web-fullscreen': webFullscreen,
      }"
      @pointermove="revealControls"
      @pointerleave="onStageLeave"
    >
      <video
        ref="videoRef"
        playsinline
        autoplay
        preload="metadata"
        :poster="contentUrl(video.id) + 'cover'"
        @click="onVideoClick"
        @dblclick="toggleFullscreen"
        @loadedmetadata="onLoadedMetadata"
        @timeupdate="onTimeUpdate"
        @seeked="onSeeked"
        @progress="onProgress"
        @play="paused = false"
        @pause="paused = true"
        @playing="onPlaying"
        @waiting="buffering = true"
        @canplay="buffering = false"
        @ended="onEnded"
        @error="onMediaError"
      />

      <!-- Danmaku Overlay Stage (pure text only, zero v-html, pauses & scales with video) -->
      <div
        v-if="danmakuEnabled"
        ref="danmakuStageRef"
        class="danmaku-stage"
        :class="{ 'is-paused': paused }"
        :style="{ opacity: String(danmakuOpacity) }"
        aria-hidden="true"
      >
        <span
          v-for="bullet in activeBullets"
          :key="bullet.key"
          class="danmaku-bullet"
          :class="{ 'is-mine': bullet.mine }"
          :style="{
            top: bullet.top + 'px',
            color: bullet.color,
            fontSize: danmakuFontSize + 'px',
            animationDuration: bullet.durationSec + 's',
          }"
          @animationend="removeActiveBullet(bullet.key)"
        >
          {{ bullet.text }}
        </span>
      </div>

      <!-- Center buffering / subtle bottom-right paused badge (Bilibili style) -->
      <div v-if="buffering" class="center-indicator" aria-live="polite">
        <LoaderCircle :size="28" class="spin" />
      </div>
      <button
        v-else-if="paused"
        type="button"
        class="corner-play-btn"
        aria-label="继续播放"
        @click="togglePlay"
      >
        <Play :size="24" fill="currentColor" />
      </button>

      <!-- Sleek Bottom Gradient Overlay Control Bar -->
      <div class="overlay-controls" @click.stop>
        <!-- Progress scrubber -->
        <div
          ref="progressRef"
          class="scrubber"
          role="slider"
          aria-label="播放进度"
          :aria-valuemin="0"
          :aria-valuemax="Math.round(duration || video.duration || 0)"
          :aria-valuenow="Math.round(currentTime)"
          tabindex="0"
          @pointerdown="startScrub"
        >
          <div class="scrubber-track">
            <div class="scrubber-buffered" :style="{ width: bufferedPercent + '%' }" />
            <div class="scrubber-played" :style="{ width: playedPercent + '%' }" />
            <span class="scrubber-thumb" :style="{ left: playedPercent + '%' }" />
          </div>
        </div>

        <div class="ctrl-row">
          <div class="ctrl-left">
            <button
              type="button"
              class="icon-btn"
              :aria-label="paused ? '播放' : '暂停'"
              @click="togglePlay"
            >
              <Play v-if="paused" :size="19" fill="currentColor" />
              <Pause v-else :size="19" fill="currentColor" />
            </button>
            <span class="time-readout">
              {{ runtime(currentTime) }}<span class="time-total"> / {{ runtime(duration || video.duration) }}</span>
            </span>
          </div>

          <div class="ctrl-right">
            <!-- Quality popover -->
            <div
              v-if="levels.length > 0"
              class="popover-wrap"
              @pointerenter="onHover($event, 'quality')"
              @pointerleave="onHover($event, '')"
            >
              <button
                type="button"
                class="text-btn"
                aria-label="清晰度"
                :aria-expanded="activePopover === 'quality'"
                @click="toggleMenu($event, 'quality')"
              >
                {{ quality === -1 ? (currentLevel ? `自动 ${currentLevel}` : '自动') : levels[quality] }}
              </button>
              <div v-if="activePopover === 'quality'" class="ctrl-popover choice-menu">
                <button
                  type="button"
                  :class="{ active: quality === -1 }"
                  :aria-pressed="quality === -1"
                  @click="selectQuality(-1)"
                >
                  自动{{ currentLevel ? ` (${currentLevel})` : '' }}
                </button>
                <button
                  v-for="(label, idx) in levels"
                  :key="label + idx"
                  type="button"
                  :class="{ active: quality === idx }"
                  :aria-pressed="quality === idx"
                  @click="selectQuality(idx)"
                >
                  {{ label }}
                </button>
              </div>
            </div>

            <!-- Playback speed popover -->
            <div
              class="popover-wrap"
              @pointerenter="onHover($event, 'speed')"
              @pointerleave="onHover($event, '')"
            >
              <button
                type="button"
                class="text-btn"
                :aria-expanded="activePopover === 'speed'"
                @click="toggleMenu($event, 'speed')"
              >
                {{ speed === 1 ? '倍速' : speed + 'x' }}
              </button>
              <div v-if="activePopover === 'speed'" class="ctrl-popover choice-menu">
                <button
                  v-for="r in rates"
                  :key="r"
                  type="button"
                  :class="{ active: speed === r }"
                  @click="selectSpeed(r)"
                >
                  {{ r }}x
                </button>
              </div>
            </div>

            <!-- Volume -->
            <div
              class="popover-wrap"
              @pointerenter="onHover($event, 'volume')"
              @pointerleave="onHover($event, '')"
            >
              <button
                type="button"
                class="icon-btn"
                :aria-label="muted || volume === 0 ? '取消静音' : '静音'"
                @click="toggleMute"
              >
                <VolumeX v-if="muted || volume === 0" :size="18" />
                <Volume2 v-else :size="18" />
              </button>
              <div v-if="activePopover === 'volume'" class="ctrl-popover volume-popover">
                <span class="vol-num">{{ muted ? 0 : Math.round(volume * 100) }}</span>
                <input
                  type="range"
                  min="0"
                  max="1"
                  step="0.05"
                  :value="muted ? 0 : volume"
                  aria-label="音量"
                  class="vol-slider"
                  @input="onVolumeInput"
                />
              </div>
            </div>

            <!-- Picture-in-Picture -->
            <button
              v-if="pipSupported"
              type="button"
              class="icon-btn pip-btn"
              title="画中画"
              aria-label="画中画"
              @click="togglePip"
            >
              <PictureInPicture2 :size="17" />
            </button>

            <!-- Fullscreen -->
            <button
              type="button"
              class="icon-btn"
              :title="isFullscreen ? '退出全屏' : '全屏'"
              :aria-label="isFullscreen ? '退出全屏' : '全屏'"
              @click="toggleFullscreen"
            >
              <Minimize v-if="isFullscreen" :size="17" />
              <Maximize v-else :size="17" />
            </button>
          </div>
        </div>
      </div>
    </div>

    <!-- Attached Bilibili-style Bottom Danmaku Control & Send Bar -->
    <div class="player-footer-bar">
      <div class="footer-status">
        <span class="footer-meta">
          {{ video.views.toLocaleString() }} 次播放 · {{ danmakuCount }} 条弹幕
        </span>
      </div>

      <div class="footer-danmaku-controls">
        <!-- Danmaku on/off toggle -->
        <button
          type="button"
          class="dm-toggle-btn"
          :class="{ active: danmakuEnabled }"
          :aria-pressed="danmakuEnabled"
          :title="danmakuEnabled ? '关闭弹幕' : '开启弹幕'"
          aria-label="弹幕开关"
          @click="toggleDanmakuEnabled"
        >
          <span class="dm-toggle-icon">弹</span>
          <span class="dm-toggle-dot" aria-hidden="true" />
        </button>

        <!-- Danmaku display settings popover (size / opacity / area) -->
        <div class="dm-popover-wrap">
          <button
            type="button"
            class="dm-icon-btn"
            :class="{ active: footerPopover === 'settings' }"
            title="弹幕显示设置"
            aria-label="弹幕显示设置"
            @click.stop="toggleFooterPopover('settings')"
          >
            <SlidersHorizontal :size="16" />
          </button>
          <div v-if="footerPopover === 'settings'" class="dm-popover dm-settings-popover" @click.stop>
            <div class="dm-setting-row">
              <span class="dm-setting-label">字号</span>
              <div class="dm-seg-group">
                <button
                  v-for="opt in fontSizeOptions"
                  :key="opt.value"
                  type="button"
                  :class="{ active: danmakuFontSize === opt.value }"
                  @click="danmakuFontSize = opt.value"
                >
                  {{ opt.label }}
                </button>
              </div>
            </div>
            <div class="dm-setting-row">
              <span class="dm-setting-label">不透明度 {{ Math.round(danmakuOpacity * 100) }}%</span>
              <input
                v-model.number="danmakuOpacity"
                type="range"
                min="0.3"
                max="1"
                step="0.05"
                class="dm-range"
                aria-label="弹幕不透明度"
              />
            </div>
            <div class="dm-setting-row">
              <span class="dm-setting-label">显示区域</span>
              <div class="dm-seg-group">
                <button
                  v-for="opt in areaOptions"
                  :key="opt.value"
                  type="button"
                  :class="{ active: danmakuArea === opt.value }"
                  @click="danmakuArea = opt.value"
                >
                  {{ opt.label }}
                </button>
              </div>
            </div>
          </div>
        </div>

        <!-- Danmaku Input + Color Picker + Send -->
        <form class="footer-dm-form" @submit.prevent="submitDanmaku">
          <div class="dm-popover-wrap dm-color-trigger-wrap">
            <button
              type="button"
              class="dm-color-btn"
              title="选择弹幕颜色"
              aria-label="选择弹幕颜色"
              @click.stop="toggleFooterPopover('color')"
            >
              <span class="dm-color-letter">A</span>
              <span class="dm-color-bar" :style="{ background: danmakuColor }" />
            </button>
            <div v-if="footerPopover === 'color'" class="dm-popover dm-color-popover" @click.stop>
              <div class="dm-color-title">弹幕颜色</div>
              <div class="dm-color-grid">
                <button
                  v-for="swatch in DANMAKU_COLORS"
                  :key="swatch.value"
                  type="button"
                  class="dm-color-swatch"
                  :class="{ active: danmakuColor === swatch.value }"
                  :style="{ background: swatch.value }"
                  :title="swatch.label"
                  :aria-label="swatch.label"
                  @click="selectColor(swatch.value)"
                />
              </div>
              <div class="dm-color-custom">
                <span>自定义</span>
                <input
                  v-model="customColorInput"
                  type="text"
                  maxlength="7"
                  placeholder="#FFFFFF"
                  aria-label="自定义十六进制颜色"
                  @change="applyCustomColor"
                />
              </div>
            </div>
          </div>

          <input
            v-model="danmakuText"
            type="text"
            :maxlength="MAX_DANMAKU_TEXT_LEN"
            :disabled="danmakuBusy"
            :placeholder="danmakuPlaceholder || '发个友善的弹幕见证当下'"
            aria-label="发送视频弹幕"
          />
          <button
            type="submit"
            class="footer-dm-btn"
            :disabled="danmakuBusy || !danmakuText.trim()"
          >
            {{ danmakuBusy ? '发送中…' : '发送' }}
          </button>
        </form>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  LoaderCircle,
  Maximize,
  Minimize,
  Pause,
  PictureInPicture2,
  Play,
  SlidersHorizontal,
  Volume2,
  VolumeX,
} from '@lucide/vue'
import type Hls from 'hls.js'
import {
  contentUrl,
  readInitialBandwidthEstimate,
  runtime,
  saveBandwidthEstimate,
  type ChannelVideo,
} from '@/utils/videoChannel'
import {
  clampDanmakuAtMs,
  DANMAKU_COLORS,
  MAX_DANMAKU_TEXT_LEN,
  normalizeDanmakuColor,
  sanitizeDanmakuText,
  type DanmakuItem,
} from '@/utils/videoInteractions'
import request from '@/utils/request'

type ActiveBullet = {
  key: string
  id: string
  text: string
  color: string
  mine: boolean
  top: number
  durationSec: number
}

const props = withDefaults(
  defineProps<{
    video: ChannelVideo
    initialTime?: number | null
    danmakuList?: DanmakuItem[]
    danmakuBusy?: boolean
    danmakuPlaceholder?: string
  }>(),
  {
    danmakuList: () => [],
    danmakuBusy: false,
    danmakuPlaceholder: '',
  },
)
const emit = defineEmits<{
  viewed: []
  timeupdate: [sec: number]
  sendDanmaku: [payload: { text: string; atMs: number; color: string }]
}>()
const danmakuText = defineModel<string>('danmakuText', { default: '' })

const stageRef = ref<HTMLElement>()
const videoRef = ref<HTMLVideoElement>()
const progressRef = ref<HTMLElement>()
const danmakuStageRef = ref<HTMLElement>()

const open = ref(false)
const failed = ref(false)
const paused = ref(false)
const buffering = ref(false)
const currentTime = ref(0)
const duration = ref(0)
const bufferedEnd = ref(0)
const volume = ref(1)
const muted = ref(false)
const speed = ref(1)
const rates = [2, 1.5, 1.25, 1, 0.75]
const levels = ref<string[]>([])
const quality = ref(-1)
const currentLevel = ref('')
const modeLabel = ref('正在加载')
const pipSupported = ref(false)
const nativeFullscreen = ref(false)
const webFullscreen = ref(false)
const isFullscreen = computed(() => nativeFullscreen.value || webFullscreen.value)
const controlsVisible = ref(true)
type PlayerMenu = '' | 'quality' | 'speed' | 'volume'
const activePopover = ref<PlayerMenu>('')

// Danmaku local display settings & state
const danmakuEnabled = ref(true)
const danmakuFontSize = ref(20)
const danmakuOpacity = ref(0.9)
const danmakuArea = ref(0.75)
const danmakuColor = ref('#FFFFFF')
const customColorInput = ref('#FFFFFF')
const footerPopover = ref<'' | 'settings' | 'color'>('')
const activeBullets = ref<ActiveBullet[]>([])

const fontSizeOptions = [
  { label: '小', value: 16 },
  { label: '中', value: 20 },
  { label: '大', value: 24 },
]
const areaOptions = [
  { label: '半屏', value: 0.5 },
  { label: '3/4屏', value: 0.75 },
  { label: '全屏', value: 1 },
]

const danmakuCount = computed(() => props.danmakuList.length)

let engine: Hls | undefined
let pendingPausedLevel: number | null = null
let nativePlaylists: string[] = []
let resumeAfterSwitch: boolean | null = null
let disposed = false
let viewCounted = false
let hideTimer: number | undefined
let pendingSeekSec: number | null = null
let lastDanmakuSyncMs = -1
let bulletSeq = 0
const firedDanmakuIds = new Set<string>()
let laneFreeUntil: number[] = []

const playedPercent = computed(() => {
  const total = duration.value || props.video.duration || 0
  if (!total) return 0
  return Math.min(100, Math.max(0, (currentTime.value / total) * 100))
})

const bufferedPercent = computed(() => {
  const total = duration.value || props.video.duration || 0
  if (!total) return 0
  return Math.min(100, Math.max(0, (bufferedEnd.value / total) * 100))
})

function revealControls() {
  controlsVisible.value = true
  window.clearTimeout(hideTimer)
  if (!paused.value && !activePopover.value) {
    hideTimer = window.setTimeout(() => {
      controlsVisible.value = false
    }, 2400)
  }
}

function onHover(event: PointerEvent, menu: PlayerMenu) {
  if (event.pointerType === 'mouse') activePopover.value = menu
}

function toggleMenu(event: MouseEvent, menu: 'quality' | 'speed') {
  // A mouse already opened the menu on hover. Touch and keyboard toggle it explicitly.
  const mouse = 'pointerType' in event && event.pointerType === 'mouse'
  activePopover.value = !mouse && activePopover.value === menu ? '' : menu
}

watch(activePopover, revealControls)
watch(webFullscreen, (enabled, _, onCleanup) => {
  if (!enabled) return
  const root = document.documentElement
  root.classList.add('video-web-fullscreen')
  onCleanup(() => root.classList.remove('video-web-fullscreen'))
})

function onVideoClick() {
  if (activePopover.value || (!controlsVisible.value && !paused.value)) {
    activePopover.value = ''
    revealControls()
    return
  }
  togglePlay()
}

function onStageLeave(event: PointerEvent) {
  // Touch generates pointerleave on every finger lift, including menu taps.
  if (event.pointerType !== 'mouse') return
  activePopover.value = ''
  if (!paused.value) {
    window.clearTimeout(hideTimer)
    hideTimer = window.setTimeout(() => {
      controlsVisible.value = false
    }, 600)
  }
}

async function countView() {
  if (viewCounted) return
  viewCounted = true
  const id = props.video.id
  const key = 'video-played:' + id
  try {
    if (sessionStorage.getItem(key)) return
    sessionStorage.setItem(key, '1')
    await request.post('/media/videos/' + id + '/view')
    if (id === props.video.id) emit('viewed')
  } catch {
    viewCounted = false
    try {
      sessionStorage.removeItem(key)
    } catch {
      /* Storage disabled */
    }
  }
}

function onPlaying() {
  buffering.value = false
  paused.value = false
  revealControls()
  void countView()
}

function applySeekToElement(el: HTMLVideoElement, sec: number) {
  const maxDur = Number.isFinite(el.duration) && el.duration > 0 ? el.duration : props.video.duration || 0
  const target = maxDur > 0 ? Math.max(0, Math.min(sec, maxDur)) : Math.max(0, sec)
  el.currentTime = target
  currentTime.value = target
  emit('timeupdate', target)
}

function seekTo(sec: number | null | undefined) {
  if (sec == null || !Number.isFinite(sec)) return
  const normalized = Math.max(0, sec)
  if (!open.value) {
    pendingSeekSec = normalized
    startPlayback()
    return
  }
  const el = videoRef.value
  if (el && el.readyState >= 1) {
    pendingSeekSec = null
    applySeekToElement(el, normalized)
    if (el.paused) void el.play().catch(() => {})
    revealControls()
  } else {
    pendingSeekSec = normalized
  }
}

function getCurrentTime(): number {
  const el = videoRef.value
  if (el && Number.isFinite(el.currentTime)) return el.currentTime
  return currentTime.value
}

function onLoadedMetadata() {
  const el = videoRef.value
  if (!el) return
  if (Number.isFinite(el.duration) && el.duration > 0) {
    duration.value = el.duration
  }
  el.playbackRate = speed.value
  el.volume = volume.value
  el.muted = muted.value
  if (pendingSeekSec != null) {
    const target = pendingSeekSec
    pendingSeekSec = null
    applySeekToElement(el, target)
    if (resumeAfterSwitch !== false) {
      void el.play().catch(() => {
        paused.value = true
      })
    }
  }
  resumeAfterSwitch = null
}

function toggleFooterPopover(target: 'settings' | 'color') {
  footerPopover.value = footerPopover.value === target ? '' : target
}

function closeFooterPopovers() {
  footerPopover.value = ''
}

function selectColor(hex: string) {
  danmakuColor.value = normalizeDanmakuColor(hex)
  customColorInput.value = danmakuColor.value
  footerPopover.value = ''
}

function applyCustomColor() {
  const normalized = normalizeDanmakuColor(customColorInput.value)
  danmakuColor.value = normalized
  customColorInput.value = normalized
}

function clearActiveDanmaku() {
  activeBullets.value = []
  laneFreeUntil = []
  firedDanmakuIds.clear()
}

function resyncDanmaku(atSec?: number) {
  clearActiveDanmaku()
  const sec = atSec !== undefined ? atSec : currentTime.value
  lastDanmakuSyncMs = Math.max(0, Math.floor(sec * 1000)) - 1
}

function toggleDanmakuEnabled() {
  danmakuEnabled.value = !danmakuEnabled.value
  if (!danmakuEnabled.value) {
    clearActiveDanmaku()
  } else {
    resyncDanmaku()
  }
}

function removeActiveBullet(key: string) {
  activeBullets.value = activeBullets.value.filter((b) => b.key !== key)
}

function removeDanmaku(id: string) {
  const target = String(id)
  activeBullets.value = activeBullets.value.filter((b) => b.id !== target)
}

function pickDanmakuLane(text: string, durationMs: number): number {
  const stageH = danmakuStageRef.value?.clientHeight || 360
  const stageW = danmakuStageRef.value?.clientWidth || 720
  const laneHeight = danmakuFontSize.value + 12
  const maxLanes = Math.max(2, Math.floor((stageH * danmakuArea.value) / laneHeight))
  if (laneFreeUntil.length !== maxLanes) {
    laneFreeUntil = Array.from({ length: maxLanes }, (_, i) => laneFreeUntil[i] || 0)
  }
  const now = performance.now()
  const estWidth = Math.min(stageW * 0.85, text.length * danmakuFontSize.value * 0.85 + 32)
  const enterTimeMs = (estWidth / (stageW + estWidth)) * durationMs + 350

  let chosen = 0
  let earliest = Infinity
  for (let i = 0; i < maxLanes; i++) {
    if (laneFreeUntil[i] <= now) {
      chosen = i
      break
    }
    if (laneFreeUntil[i] < earliest) {
      earliest = laneFreeUntil[i]
      chosen = i
    }
  }
  laneFreeUntil[chosen] = now + enterTimeMs
  return chosen * laneHeight + 10
}

function fireDanmaku(item: DanmakuItem) {
  if (!open.value || !danmakuEnabled.value) return
  const id = String(item.id)
  if (firedDanmakuIds.has(id) || activeBullets.value.some((b) => b.id === id)) return
  firedDanmakuIds.add(id)
  const baseDurationMs = 7600 / Math.max(0.5, speed.value)
  const top = pickDanmakuLane(item.text, baseDurationMs)
  if (activeBullets.value.length > 60) {
    activeBullets.value.shift()
  }
  activeBullets.value.push({
    key: `${id}-${++bulletSeq}`,
    id,
    text: item.text,
    color: normalizeDanmakuColor(item.color),
    mine: Boolean(item.mine),
    top,
    durationSec: Number((baseDurationMs / 1000).toFixed(2)),
  })
}

function syncDanmakuTimeline(nowSec: number) {
  if (!open.value || !danmakuEnabled.value || paused.value) return
  const nowMs = Math.max(0, Math.floor(nowSec * 1000))
  if (lastDanmakuSyncMs < 0 || nowMs < lastDanmakuSyncMs - 200 || nowMs - lastDanmakuSyncMs > 1800) {
    resyncDanmaku(nowSec)
  }
  const fromMs = lastDanmakuSyncMs
  const toMs = nowMs + 150
  lastDanmakuSyncMs = nowMs

  for (const item of props.danmakuList) {
    if (item.atMs < fromMs) continue
    if (item.atMs > toMs) break
    fireDanmaku(item)
  }
}

function onTimeUpdate() {
  const el = videoRef.value
  if (el && resumeAfterSwitch === null) {
    currentTime.value = el.currentTime || 0
    emit('timeupdate', currentTime.value)
    syncDanmakuTimeline(currentTime.value)
  }
}

function onSeeked() {
  resyncDanmaku()
}

function onEnded() {
  paused.value = true
  resyncDanmaku(0)
}

function onProgress() {
  const el = videoRef.value
  if (!el || !el.buffered.length) return
  bufferedEnd.value = el.buffered.end(el.buffered.length - 1)
}

function togglePlay() {
  const el = videoRef.value
  if (!el) return
  if (el.paused) {
    void el.play().catch(() => {})
  } else {
    el.pause()
  }
  revealControls()
}

function seekByClientX(clientX: number) {
  const bar = progressRef.value
  const el = videoRef.value
  const total = duration.value || props.video.duration || 0
  if (!bar || !el || !total) return
  const rect = bar.getBoundingClientRect()
  const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width))
  el.currentTime = ratio * total
  currentTime.value = el.currentTime
}

function startScrub(e: PointerEvent) {
  seekByClientX(e.clientX)
  const onMove = (ev: PointerEvent) => seekByClientX(ev.clientX)
  const onUp = () => {
    window.removeEventListener('pointermove', onMove)
    window.removeEventListener('pointerup', onUp)
  }
  window.addEventListener('pointermove', onMove)
  window.addEventListener('pointerup', onUp)
}

function selectQuality(idx: number) {
  activePopover.value = ''
  if (idx === quality.value || (idx !== -1 && !levels.value[idx])) return
  if (engine) {
    // A short video can already be buffered to the end. Switch the current fragment too.
    const switchNow = idx !== -1 && idx !== engine.currentLevel
    pendingPausedLevel = switchNow && videoRef.value?.paused ? idx : null
    if (switchNow) engine.currentLevel = idx
    else engine.nextLevel = idx
  } else if (nativePlaylists.length && videoRef.value) {
    const playlist = idx === -1 ? 'master.m3u8' : nativePlaylists[idx]
    replaceSource(videoRef.value, playlist)
  } else return
  quality.value = idx
}

// Native HLS has no JS level selector. Only accept renditions produced by our transcoder.
async function loadNativePlaylists(baseUrl: string) {
  try {
    const response = await fetch(baseUrl + 'master.m3u8')
    if (!response.ok) return
    const manifest = await response.text()
    if (disposed || modeLabel.value !== 'HLS' || engine) return
    const rendition = /^#EXT-X-STREAM-INF:.*\bRESOLUTION=(\d+)x(\d+).*\r?\n(v[0-2]\.m3u8)\r?$/gm
    const variants = [...manifest.matchAll(rendition)]
    nativePlaylists = variants.map((match) => match[3])
    levels.value = variants.map((match) => Math.min(Number(match[1]), Number(match[2])) + 'p')
  } catch {
    // Let the browser keep playing the adaptive master if the separate lookup failed.
  }
}

function selectSpeed(r: number) {
  speed.value = r
  if (videoRef.value) videoRef.value.playbackRate = r
  activePopover.value = ''
  resyncDanmaku()
}

function toggleMute() {
  muted.value = !muted.value
  if (videoRef.value) videoRef.value.muted = muted.value
}

function onVolumeInput(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  volume.value = val
  muted.value = val === 0
  if (videoRef.value) {
    videoRef.value.volume = val
    videoRef.value.muted = muted.value
  }
}

async function togglePip() {
  const el = videoRef.value
  if (!el) return
  try {
    if (document.pictureInPictureElement === el) {
      await document.exitPictureInPicture()
    } else {
      await el.requestPictureInPicture()
    }
  } catch {
    /* ignore */
  }
}

async function toggleFullscreen() {
  const el = stageRef.value
  if (!el) return
  activePopover.value = ''
  revealControls()
  if (webFullscreen.value) {
    webFullscreen.value = false
    return
  }
  if (document.fullscreenElement === el) {
    await document.exitFullscreen().catch(onFullscreenChange)
    return
  }
  try {
    await el.requestFullscreen()
  } catch {
    // Embedded browsers may reject container fullscreen. Keep our controls and danmaku.
    if (stageRef.value === el) webFullscreen.value = true
  }
}

function onEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  if (activePopover.value) activePopover.value = ''
  else webFullscreen.value = false
}

function dismissMenu(event: PointerEvent) {
  const target = event.target
  if (target === videoRef.value || !(target instanceof Element) || target.closest('.popover-wrap')) {
    return
  }
  activePopover.value = ''
}

function replaceSource(el: HTMLVideoElement, part: string) {
  // Keep the original position and play intent even across rapid successive selections.
  resumeAfterSwitch ??= !el.paused || pendingSeekSec != null || !el.currentSrc
  pendingSeekSec ??= el.currentTime || null
  engine?.destroy()
  engine = undefined
  el.autoplay = resumeAfterSwitch
  bufferedEnd.value = 0
  el.src = contentUrl(props.video.id) + part
  el.playbackRate = speed.value
}

function fallbackMp4() {
  if (disposed || !videoRef.value || modeLabel.value === 'MP4') return
  const el = videoRef.value
  modeLabel.value = 'MP4'
  nativePlaylists = []
  levels.value = []
  quality.value = -1
  currentLevel.value = ''
  replaceSource(el, 'stream')
}

function onMediaError() {
  if (disposed) return
  if (modeLabel.value === 'MP4') {
    webFullscreen.value = false
    resumeAfterSwitch = null
    failed.value = true
  } else {
    fallbackMp4()
  }
}

async function attachStream() {
  await nextTick()
  const el = videoRef.value
  if (!el || disposed) return
  pipSupported.value = Boolean(document.pictureInPictureEnabled && el.requestPictureInPicture)
  const baseUrl = contentUrl(props.video.id)

  if (!props.video.hls) {
    fallbackMp4()
    void el.play().catch(() => {
      paused.value = true
    })
    return
  }

  try {
    const { default: HlsLib } = await import('hls.js')
    if (disposed || !videoRef.value) return
    if (HlsLib.isSupported()) {
      const hls = new HlsLib({
        maxBufferLength: 30,
        capLevelToPlayerSize: true,
        abrEwmaDefaultEstimate: readInitialBandwidthEstimate(),
      })
      engine = hls
      modeLabel.value = 'HLS'
      hls.on(HlsLib.Events.MANIFEST_PARSED, (_, info) => {
        levels.value = info.levels.map((level) => Math.min(level.width, level.height) + 'p')
        void el.play().catch(() => {
          paused.value = true
        })
      })
      hls.on(HlsLib.Events.LEVEL_SWITCHED, (_, info) => {
        currentLevel.value = levels.value[info.level] || ''
      })
      hls.on(HlsLib.Events.FRAG_BUFFERED, (_, { frag }) => {
        // Paused decoders can keep displaying the old frame after the buffer was replaced.
        if (frag.type !== 'main' || frag.level !== pendingPausedLevel) return
        const time = el.currentTime
        if (time < frag.start || time >= frag.end) return
        pendingPausedLevel = null
        if (el.paused) el.currentTime = time
      })
      hls.on(HlsLib.Events.FRAG_LOADED, () => {
        saveBandwidthEstimate(hls.bandwidthEstimate)
      })
      hls.on(HlsLib.Events.ERROR, (_, info) => {
        if (info.fatal) fallbackMp4()
      })
      hls.loadSource(baseUrl + 'master.m3u8')
      hls.attachMedia(el)
    } else if (el.canPlayType('application/vnd.apple.mpegurl')) {
      modeLabel.value = 'HLS'
      el.src = baseUrl + 'master.m3u8'
      void loadNativePlaylists(baseUrl)
      void el.play().catch(() => {
        paused.value = true
      })
    } else {
      fallbackMp4()
    }
  } catch {
    fallbackMp4()
  }
}

function startPlayback() {
  open.value = true
  failed.value = false
  void attachStream()
}

function retryPlayback() {
  failed.value = false
  modeLabel.value = '正在加载'
  void attachStream()
}

function submitDanmaku() {
  const text = sanitizeDanmakuText(danmakuText.value)
  if (!text || props.danmakuBusy) return
  const dur = duration.value || props.video.duration || 0
  const atMs = clampDanmakuAtMs(getCurrentTime(), dur)
  if (atMs === null) return
  emit('sendDanmaku', { text, atMs, color: danmakuColor.value })
}

function onFullscreenChange() {
  nativeFullscreen.value = document.fullscreenElement === stageRef.value
  revealControls()
}

watch(
  () => props.initialTime,
  (sec) => {
    if (sec != null && Number.isFinite(sec) && sec >= 0) {
      seekTo(sec)
    }
  },
  { immediate: true },
)

onMounted(() => {
  document.addEventListener('fullscreenchange', onFullscreenChange)
  document.addEventListener('keydown', onEscape)
  document.addEventListener('pointerdown', dismissMenu)
  document.addEventListener('click', closeFooterPopovers)
})

onBeforeUnmount(() => {
  disposed = true
  window.clearTimeout(hideTimer)
  document.removeEventListener('fullscreenchange', onFullscreenChange)
  document.removeEventListener('keydown', onEscape)
  document.removeEventListener('pointerdown', dismissMenu)
  document.removeEventListener('click', closeFooterPopovers)
  clearActiveDanmaku()
  if (engine) saveBandwidthEstimate(engine.bandwidthEstimate)
  engine?.destroy()
})

defineExpose({
  seekTo,
  getCurrentTime,
  currentTime,
  fireDanmaku,
  removeDanmaku,
  resyncDanmaku,
})
</script>

<style scoped>
.bili-player {
  --bili-blue: var(--ej-accent, #1e80ff);
  --bili-blue-hover: var(--ej-accent-hover, #1171ee);
  min-width: 0;
  width: 100%;
  border-radius: 0;
  overflow: visible;
  background: var(--ej-surface);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.06);
}

.poster,
.player-failed,
.player-stage {
  border-radius: 0;
  overflow: hidden;
}

.poster,
.player-failed {
  position: relative;
  display: grid;
  place-items: center;
  width: 100%;
  aspect-ratio: 16 / 9;
  border: 0;
  padding: 0;
  background: #0d0d0f;
  color: #fff;
}

.poster {
  cursor: pointer;
}

.poster img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 320ms ease;
}

.poster:hover img {
  transform: scale(1.015);
}

.poster-scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(0, 0, 0, 0.14) 0%,
    rgba(0, 0, 0, 0.08) 50%,
    rgba(0, 0, 0, 0.56) 100%
  );
  pointer-events: none;
}

.poster-play-icon {
  position: relative;
  z-index: 2;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: rgba(17, 17, 20, 0.62);
  backdrop-filter: blur(8px);
  color: #fff;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.32);
  transition: transform 200ms ease, background 200ms ease;
}

.poster-play-icon svg {
  margin-left: 3px;
}

.poster:hover .poster-play-icon {
  transform: scale(1.06);
  background: var(--bili-blue);
}

.poster-bottom-bar {
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 12px;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: space-between;
  pointer-events: none;
}

.poster-meta-tag,
.poster-duration {
  padding: 3px 8px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.58);
  color: rgba(255, 255, 255, 0.94);
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}

.player-failed {
  align-content: center;
  gap: 12px;
  padding: 24px;
  text-align: center;
}

.retry-btn {
  padding: 7px 18px;
  border-radius: 6px;
  border: 0;
  background: var(--bili-blue);
  color: #fff;
  font: inherit;
  font-size: 13px;
  font-weight: 550;
  cursor: pointer;
}

.retry-btn:hover {
  background: var(--bili-blue-hover);
}

/* Custom Video Stage */
.player-stage {
  position: relative;
  width: 100%;
  aspect-ratio: 16 / 9;
  background: #000;
  overflow: hidden;
}

.player-stage video {
  width: 100%;
  height: 100%;
  display: block;
  object-fit: contain;
  background: #000;
  cursor: pointer;
}

/* On-video Danmaku Overlay */
.danmaku-stage {
  position: absolute;
  inset: 0;
  z-index: 2;
  pointer-events: none;
  overflow: hidden;
}

.danmaku-bullet {
  position: absolute;
  left: 100%;
  white-space: nowrap;
  font-weight: 600;
  line-height: 1.25;
  text-shadow:
    1px 0 2px rgba(0, 0, 0, 0.88),
    -1px 0 2px rgba(0, 0, 0, 0.88),
    0 1px 2px rgba(0, 0, 0, 0.88),
    0 -1px 2px rgba(0, 0, 0, 0.88);
  will-change: transform;
  animation-name: danmaku-scroll;
  animation-timing-function: linear;
  animation-fill-mode: forwards;
}

.danmaku-bullet.is-mine {
  padding: 1px 8px;
  border-radius: 4px;
  border: 1.5px solid var(--bili-blue);
  background: rgba(0, 0, 0, 0.28);
}

.danmaku-stage.is-paused .danmaku-bullet {
  animation-play-state: paused;
}

@keyframes danmaku-scroll {
  from {
    transform: translate3d(0, 0, 0);
  }
  to {
    transform: translate3d(calc(-100% - 100cqw), 0, 0);
  }
}

.player-stage {
  container-type: size;
}

.player-stage:fullscreen,
.player-stage.web-fullscreen {
  width: 100%;
  height: 100%;
  aspect-ratio: auto;
}

.player-stage.web-fullscreen {
  position: fixed;
  inset: 0;
  height: 100%;
  height: 100dvh;
  z-index: 10000;
  overscroll-behavior: contain;
}

:global(html.video-web-fullscreen),
:global(html.video-web-fullscreen body) {
  overflow: hidden;
}

:global(html.video-web-fullscreen .page-frame) {
  z-index: auto;
}

.player-stage:is(:fullscreen, .web-fullscreen) .overlay-controls {
  padding-bottom: max(8px, env(safe-area-inset-bottom));
  padding-left: max(14px, env(safe-area-inset-left));
  padding-right: max(14px, env(safe-area-inset-right));
}

.center-indicator {
  position: absolute;
  left: 50%;
  top: 50%;
  transform: translate(-50%, -50%);
  z-index: 3;
  width: 52px;
  height: 52px;
  border-radius: 50%;
  display: grid;
  place-items: center;
  background: rgba(0, 0, 0, 0.52);
  color: #fff;
}

.corner-play-btn {
  position: absolute;
  right: 26px;
  bottom: 58px;
  z-index: 3;
  width: 56px;
  height: 46px;
  border-radius: 12px;
  display: grid;
  place-items: center;
  background: rgba(255, 255, 255, 0.86);
  color: #18191c;
  border: 0;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.28);
  cursor: pointer;
  transition: transform 160ms ease, background 160ms ease;
}

.corner-play-btn svg {
  margin-left: 2px;
}

.corner-play-btn:hover {
  transform: scale(1.05);
  background: #ffffff;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

/* Bilibili-style Bottom Gradient Overlay Controls */
.overlay-controls {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 4;
  padding: 26px 14px 8px;
  background: linear-gradient(180deg, transparent 0%, rgba(0, 0, 0, 0.72) 100%);
  color: #fff;
  opacity: 0;
  pointer-events: none;
  transition: opacity 220ms ease;
}

.player-stage.controls-visible .overlay-controls,
.overlay-controls:has(:focus-visible) {
  opacity: 1;
  pointer-events: auto;
}

.scrubber {
  position: relative;
  padding: 7px 0;
  cursor: pointer;
  outline: none;
  touch-action: none;
}

.scrubber-track {
  position: relative;
  height: 3px;
  border-radius: 99px;
  background: rgba(255, 255, 255, 0.28);
  transition: height 140ms ease;
}

.scrubber:hover .scrubber-track {
  height: 5px;
}

.scrubber-buffered,
.scrubber-played {
  position: absolute;
  left: 0;
  top: 0;
  bottom: 0;
  border-radius: inherit;
}

.scrubber-buffered {
  background: rgba(255, 255, 255, 0.42);
}

.scrubber-played {
  background: var(--bili-blue);
}

.scrubber-thumb {
  position: absolute;
  top: 50%;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #fff;
  transform: translate(-50%, -50%) scale(0);
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.4);
  transition: transform 140ms ease;
}

.scrubber:hover .scrubber-thumb {
  transform: translate(-50%, -50%) scale(1);
}

.ctrl-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-top: 2px;
}

.ctrl-left,
.ctrl-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.icon-btn,
.text-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  background: transparent;
  color: rgba(255, 255, 255, 0.92);
  font: inherit;
  cursor: pointer;
  padding: 4px 6px;
  border-radius: 4px;
  transition: color 140ms ease, background 140ms ease;
}

.icon-btn:hover,
.text-btn:hover {
  color: #fff;
  background: rgba(255, 255, 255, 0.14);
}

.text-btn {
  font-size: 13px;
  font-weight: 500;
  white-space: nowrap;
}

.time-readout {
  font-size: 12.5px;
  color: rgba(255, 255, 255, 0.88);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.popover-wrap {
  position: relative;
}

.ctrl-popover {
  position: absolute;
  bottom: calc(100% + 6px);
  left: 50%;
  transform: translateX(-50%);
  min-width: 78px;
  padding: 6px 4px;
  border-radius: 6px;
  background: rgba(21, 21, 24, 0.92);
  backdrop-filter: blur(10px);
  box-shadow: 0 6px 20px rgba(0, 0, 0, 0.35);
  display: grid;
  gap: 2px;
}

.volume-popover::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  top: 100%;
  height: 8px;
}

.ctrl-popover button {
  border: 0;
  background: transparent;
  color: rgba(255, 255, 255, 0.86);
  font: inherit;
  font-size: 12.5px;
  padding: 6px 10px;
  border-radius: 4px;
  cursor: pointer;
  white-space: nowrap;
  text-align: center;
}

.ctrl-popover button:hover {
  background: rgba(255, 255, 255, 0.12);
  color: #fff;
}

.ctrl-popover button.active {
  color: var(--bili-blue);
  font-weight: 600;
}

.choice-menu {
  z-index: 1;
  max-height: calc(100cqh - 64px);
  overflow-y: auto;
  overscroll-behavior: contain;
}

/* Keep the menu and its hover bridge connected, even with scrollable options. */
.popover-wrap:has(.choice-menu)::before {
  content: '';
  position: absolute;
  inset: -8px 0 100%;
}

@media (pointer: coarse) {
  .ctrl-row button {
    min-height: 40px;
    min-width: 40px;
    touch-action: manipulation;
  }

  .ctrl-row,
  .ctrl-left,
  .ctrl-right {
    gap: 2px;
  }
}

@container (max-width: 480px) {
  .ctrl-row,
  .ctrl-left,
  .ctrl-right {
    gap: 0;
  }

  .pip-btn {
    display: none;
  }

  .choice-menu {
    grid-template-columns: repeat(2, minmax(64px, auto));
    left: auto;
    right: -32px;
    transform: none;
  }

  .choice-menu button {
    padding: 4px 8px;
  }
}

@container (max-width: 370px) {
  .time-total {
    display: none;
  }

  .ctrl-row button {
    padding-inline: 3px;
    min-width: 34px;
  }
}

.volume-popover {
  min-width: 44px;
  padding: 10px 8px;
  justify-items: center;
  gap: 8px;
}

.vol-num {
  font-size: 11px;
  color: rgba(255, 255, 255, 0.85);
  font-variant-numeric: tabular-nums;
}

.vol-slider {
  writing-mode: vertical-lr;
  direction: rtl;
  height: 76px;
  width: 4px;
  accent-color: var(--bili-blue);
  cursor: pointer;
}

/* Attached Bilibili-style Under-Player Danmaku Bar */
.player-footer-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  min-height: 46px;
  padding: 7px 14px;
  background: var(--ej-surface);
  border-top: 0;
  border-radius: 0;
}

.footer-status {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--ej-muted);
  white-space: nowrap;
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}

.footer-danmaku-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  justify-content: flex-end;
  min-width: 0;
}

.dm-toggle-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 26px;
  padding: 0;
  border: 1.5px solid var(--ej-body);
  border-radius: 5px;
  background: transparent;
  color: var(--ej-body);
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  flex-shrink: 0;
  transition: border-color 140ms ease, color 140ms ease;
}

.dm-toggle-btn.active {
  border-color: var(--ej-body);
  color: var(--ej-ink);
  background: transparent;
}

.dm-toggle-dot {
  position: absolute;
  right: -4px;
  bottom: -4px;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--ej-muted);
  border: 1.5px solid var(--ej-surface);
}

.dm-toggle-btn.active .dm-toggle-dot {
  background: var(--bili-blue);
}

.dm-popover-wrap {
  position: relative;
  flex-shrink: 0;
}

.dm-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ej-muted);
  cursor: pointer;
  transition: color 140ms ease, background 140ms ease;
}

.dm-icon-btn:hover,
.dm-icon-btn.active {
  color: var(--bili-blue);
  background: var(--ej-soft);
}

.dm-popover {
  position: absolute;
  bottom: calc(100% + 10px);
  left: 50%;
  transform: translateX(-50%);
  z-index: 20;
  padding: 12px 14px;
  border-radius: 8px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-hairline);
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.16);
  color: var(--ej-ink);
}

.dm-settings-popover {
  width: 220px;
  display: grid;
  gap: 10px;
}

.dm-setting-row {
  display: grid;
  gap: 6px;
}

.dm-setting-label {
  font-size: 12px;
  color: var(--ej-muted);
}

.dm-seg-group {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 4px;
}

.dm-seg-group button {
  padding: 4px 6px;
  border: 0;
  border-radius: 5px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.dm-seg-group button.active {
  background: var(--bili-blue);
  color: #fff;
  font-weight: 500;
}

.dm-range {
  width: 100%;
  accent-color: var(--bili-blue);
  cursor: pointer;
}

.footer-dm-form {
  display: flex;
  align-items: center;
  flex: 1;
  max-width: 480px;
  height: 32px;
  border-radius: 6px;
  background: var(--ej-soft);
}

.dm-color-trigger-wrap {
  height: 100%;
  display: flex;
  align-items: center;
}

.dm-color-btn {
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 1px;
  width: 34px;
  height: 100%;
  padding: 0;
  border: 0;
  border-radius: 8px 0 0 8px;
  background: transparent;
  color: var(--ej-body);
  font: inherit;
  cursor: pointer;
}

.dm-color-btn:hover {
  color: var(--bili-blue);
}

.dm-color-letter {
  font-size: 12px;
  font-weight: 700;
  line-height: 1;
}

.dm-color-bar {
  width: 14px;
  height: 3px;
  border-radius: 2px;
  border: 1px solid rgba(0, 0, 0, 0.22);
}

.dm-color-popover {
  left: 0;
  transform: none;
  width: 196px;
  display: grid;
  gap: 8px;
}

.dm-color-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--ej-ink);
}

.dm-color-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
}

.dm-color-swatch {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 1.5px solid rgba(0, 0, 0, 0.2);
  cursor: pointer;
  justify-self: center;
  transition: transform 120ms ease;
}

.dm-color-swatch:hover {
  transform: scale(1.1);
}

.dm-color-swatch.active {
  outline: 2px solid var(--bili-blue);
  outline-offset: 2px;
}

.dm-color-custom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--ej-muted);
}

.dm-color-custom input {
  width: 86px;
  height: 24px;
  padding: 0 6px;
  border: 1px solid var(--ej-hairline);
  border-radius: 4px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-family: ui-monospace, SFMono-Regular, monospace;
  font-size: 11.5px;
}

.footer-dm-form > input {
  flex: 1;
  min-width: 0;
  height: 100%;
  border: 0;
  background: transparent;
  padding: 0 10px 0 4px;
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  outline: none;
}

.footer-dm-form > input::placeholder {
  color: var(--ej-muted);
}

.footer-dm-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 100%;
  min-width: 62px;
  padding: 0 16px;
  margin: 0;
  border: 0;
  border-radius: 0 6px 6px 0;
  background: var(--bili-blue);
  color: #fff;
  font: inherit;
  font-size: 13px;
  font-weight: 400;
  cursor: pointer;
  white-space: nowrap;
  transition: background 150ms ease;
}

.footer-dm-btn:hover:not(:disabled) {
  background: var(--bili-blue-hover);
}

.footer-dm-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

@media (max-width: 640px) {
  .player-footer-bar {
    flex-direction: column;
    align-items: stretch;
    gap: 8px;
  }

  .footer-danmaku-controls {
    width: 100%;
  }

  .footer-dm-form {
    max-width: none;
  }
}
</style>

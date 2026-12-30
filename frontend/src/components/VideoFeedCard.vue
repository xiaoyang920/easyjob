<template>
  <article class="bili-video-item" :class="{ 'is-menu-open': menuOpen }">
    <div class="bili-cover-wrap">
      <RouterLink
        class="bili-cover-link"
        :to="to"
        draggable="false"
        :aria-label="'观看视频：' + video.title"
        @click="handleSelect"
        @pointerenter="previewAfterDelay"
        @pointerleave="stopPreview"
        @pointercancel="stopPreview"
      >
        <div class="bili-cover">
          <img class="bili-cover-img" :src="video.coverUrl" alt="" loading="lazy" draggable="false" />
          <video
            v-if="previewing"
            ref="previewVideoRef"
            :src="video.streamUrl"
            muted
            autoplay
            playsinline
            loop
            preload="metadata"
            aria-hidden="true"
            @error="stopPreview"
          />
          <span
            v-if="hasMatchSec"
            class="bili-match-badge"
            :title="'跳转到命中片段 ' + runtime(video.matchStartSec!)"
          >
            定位 {{ runtime(video.matchStartSec!) }}
          </span>
          <span v-else-if="showTypeBadge" class="bili-type-badge" aria-hidden="true">视频</span>
          <span v-if="video.hls && !allowFeedback" class="bili-hover-badge" aria-hidden="true">HLS</span>
          <div class="bili-cover-mask">
            <div class="bili-cover-metrics">
              <span class="bili-metric">
                <svg
                  viewBox="0 0 18 18"
                  width="14"
                  height="14"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.6"
                  aria-hidden="true"
                >
                  <rect x="2.2" y="3.2" width="13.6" height="11.6" rx="2.6" />
                  <path d="M7.6 6.6 11.8 9l-4.2 2.4V6.6Z" fill="currentColor" stroke="none" />
                </svg>
                <span>{{ formatCompactCount(video.views) }}</span>
              </span>
            </div>
            <span class="bili-duration">{{ runtime(video.duration) }}</span>
          </div>
        </div>
      </RouterLink>

      <div v-if="opening" class="bili-opening" role="status">
        正在打开视频…
        <!-- A full navigation can recover when the SPA's lazy import is stuck. -->
        <a v-if="slowNavigation" :href="router.resolve(to).href">直接打开</a>
      </div>

      <div v-if="allowFeedback" class="bili-card-top-right" @click.stop @keydown.stop>
        <el-dropdown
          trigger="click"
          @command="(kind: string) => onFeedbackCommand(kind)"
          @visible-change="(open: boolean) => { menuOpen = open }"
        >
          <button
            type="button"
            class="bili-card-more"
            :disabled="feedbackBusy"
            :aria-label="`调整《${video.title}》的推荐`"
          >
            ⋯
          </button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="not_interested">不感兴趣</el-dropdown-item>
              <el-dropdown-item command="hide_author">不再推荐该作者</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>

    <RouterLink class="bili-info-link" :to="to" tabindex="-1" draggable="false" @click="handleSelect">
      <div class="bili-info">
        <h3 class="bili-title" :title="video.title">{{ video.title }}</h3>
        <div class="bili-meta">
          <span v-if="recommendationReason" class="bili-reason-tag" :title="recommendationReason">
            {{ recommendationReason }}
          </span>
          <span v-else-if="resolvedAuthorName" class="bili-up-badge" aria-hidden="true">UP</span>
          <span v-else-if="video.topic" class="bili-topic-badge">{{ video.topic }}</span>
          <span v-if="resolvedAuthorName || publishedDate" class="bili-author-line">
            <template v-if="resolvedAuthorName">{{ resolvedAuthorName }}</template>
            <template v-if="resolvedAuthorName && publishedDate"> · </template>
            <template v-if="publishedDate">{{ publishedDate }}</template>
          </span>
        </div>
      </div>
    </RouterLink>
  </article>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter, type RouteLocationRaw } from 'vue-router'
import { getPendingRoutePath } from '@/utils/chunkRecovery'
import { dateLabel, runtime, type ChannelVideo } from '@/utils/videoChannel'
import type { RecommendationFeedbackKind } from '@/utils/unifiedFeed'

const props = defineProps<{
  video: ChannelVideo & { authorName?: string | null }
  authorName?: string
  to: RouteLocationRaw
  disableHoverPreview?: boolean
  showTypeBadge?: boolean
  recommendationReason?: string
  allowFeedback?: boolean
  feedbackBusy?: boolean
}>()

const emit = defineEmits<{
  select: []
  feedback: [kind: RecommendationFeedbackKind]
}>()

const hasMatchSec = computed(
  () =>
    props.video.matchStartSec != null &&
    Number.isFinite(props.video.matchStartSec) &&
    props.video.matchStartSec >= 0,
)

const resolvedAuthorName = computed(() => props.authorName || props.video.authorName || '')
const publishedDate = computed(() => dateLabel(props.video.publishedAt))

const router = useRouter()
const opening = computed(() => {
  const pending = getPendingRoutePath()
  return !!pending && pending === router.resolve(props.to).fullPath
})
const slowNavigation = ref(false)
watch(opening, (pending, _, onCleanup) => {
  slowNavigation.value = false
  if (!pending) return
  const timeout = window.setTimeout(() => { slowNavigation.value = true }, 3000)
  onCleanup(() => window.clearTimeout(timeout))
})

const previewing = ref(false)
const previewVideoRef = ref<HTMLVideoElement>()
const menuOpen = ref(false)
let timer: number | undefined

const formatCompactCount = (n: number) => (n >= 10000 ? (n / 10000).toFixed(1) + '万' : String(n))

function onFeedbackCommand(kind: string) {
  if (kind === 'not_interested' || kind === 'hide_author') {
    emit('feedback', kind)
  }
}

function stopPreview() {
  window.clearTimeout(timer)
  const el = previewVideoRef.value
  if (el) {
    el.pause()
    el.removeAttribute('src')
    el.load()
  }
  previewing.value = false
}

function handleSelect() {
  stopPreview()
  emit('select')
}

function previewAfterDelay(e: PointerEvent) {
  if (props.disableHoverPreview || opening.value) return
  stopPreview()
  if (e.pointerType !== 'mouse' || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  timer = window.setTimeout(() => {
    previewing.value = true
  }, 400)
}

onBeforeUnmount(stopPreview)
</script>

<style scoped>
.bili-video-item {
  background: transparent;
  border: none;
  padding: 0;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.bili-cover-wrap {
  position: relative;
}

.bili-cover-link,
.bili-info-link {
  text-decoration: none;
  color: inherit;
  display: block;
  outline: none;
}

.bili-cover-link:focus-visible .bili-cover {
  outline: 2px solid var(--ej-ink);
  outline-offset: 3px;
}

.bili-cover {
  position: relative;
  aspect-ratio: 16 / 9;
  border-radius: 6px;
  overflow: hidden;
  background: var(--ej-soft, #e5e7eb);
  border: 1px solid color-mix(in srgb, var(--ej-ink) 7%, transparent);
}

.bili-cover-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: transform 280ms ease;
}

.bili-video-item:hover .bili-cover-img {
  transform: scale(1.04);
}

.bili-opening {
  position: absolute;
  inset: 0;
  z-index: 3;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border-radius: 6px;
  background: rgb(0 0 0 / 48%);
  color: white;
  font-size: 14px;
  pointer-events: none;
}

.bili-opening a {
  padding: 6px;
  color: inherit;
  text-decoration: underline;
  pointer-events: auto;
}

.bili-cover video {
  position: absolute;
  inset: 0;
  object-fit: cover;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.bili-card-top-right {
  position: absolute;
  top: 7px;
  right: 7px;
  z-index: 4;
  display: inline-flex;
  align-items: center;
}

.bili-card-more {
  width: 26px;
  height: 26px;
  display: grid;
  place-items: center;
  padding: 0 0 2px;
  border: 1px solid rgba(255, 255, 255, 0.28);
  border-radius: 50%;
  background: rgba(17, 17, 15, 0.72);
  color: #fff;
  font-size: 16px;
  font-weight: 800;
  line-height: 1;
  cursor: pointer;
  opacity: 0;
  backdrop-filter: blur(6px);
  transition: opacity 160ms, background 160ms, border-color 160ms, color 160ms;
}

.bili-video-item:is(:hover, :focus-within, .is-menu-open) .bili-card-more {
  opacity: 1;
}

.bili-card-more:is(:hover, :focus-visible) {
  background: #ffffff;
  border-color: #ffffff;
  color: #18191c;
}

.bili-card-more:disabled {
  cursor: wait;
  opacity: 0.4;
}

@media (hover: none) {
  .bili-card-more {
    opacity: 1;
  }
}

.bili-type-badge {
  position: absolute;
  top: 7px;
  left: 7px;
  z-index: 2;
  padding: 2px 7px;
  border-radius: 4px;
  background: rgba(24, 25, 28, 0.72);
  color: #ffffff;
  font-size: 10.5px;
  font-weight: 650;
  letter-spacing: 0.02em;
  backdrop-filter: blur(4px);
  pointer-events: none;
}

.bili-match-badge {
  position: absolute;
  top: 7px;
  left: 7px;
  z-index: 2;
  padding: 2px 7px;
  border-radius: 4px;
  background: var(--ej-accent, #1e80ff);
  color: #ffffff;
  font-size: 10.5px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  backdrop-filter: blur(4px);
  pointer-events: none;
}

.bili-hover-badge {
  position: absolute;
  top: 8px;
  right: 8px;
  z-index: 2;
  padding: 2px 7px;
  border-radius: 5px;
  background: rgba(0, 0, 0, 0.7);
  color: #fff;
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.04em;
  opacity: 0;
  transition: opacity 180ms ease;
  pointer-events: none;
}

.bili-video-item:hover .bili-hover-badge {
  opacity: 1;
}

.bili-cover-mask {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 44px;
  padding: 0 9px 7px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 6px;
  background: linear-gradient(180deg, transparent 0%, rgba(0, 0, 0, 0.74) 100%);
  color: #fff;
  font-size: 12px;
  line-height: 1;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}

.bili-cover-metrics {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.bili-metric {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}

.bili-metric svg {
  flex-shrink: 0;
  opacity: 0.94;
}

.bili-duration {
  flex-shrink: 0;
  white-space: nowrap;
  font-weight: 500;
}

.bili-info {
  margin-top: 9px;
  padding: 0 1px;
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}

.bili-title {
  margin: 0;
  font-size: 14.5px;
  font-weight: 600;
  line-height: 1.45;
  color: var(--ej-ink);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  height: calc(14.5px * 1.45 * 2);
  transition: color 160ms ease;
}

.bili-video-item:hover .bili-title {
  color: var(--bili-hover-accent, var(--ej-accent));
}

.bili-meta {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
  font-size: 12.5px;
  color: var(--ej-muted);
  line-height: 1.3;
}

.bili-reason-tag {
  flex-shrink: 0;
  max-width: 55%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bili-warm-bg, rgba(255, 102, 51, 0.12));
  color: var(--bili-warm-fg, #ff6633);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1.25;
}

.bili-up-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 14px;
  padding: 0 3px;
  border-radius: 3px;
  border: 1px solid currentColor;
  font-size: 9px;
  font-weight: 700;
  line-height: 1;
  flex-shrink: 0;
  opacity: 0.85;
}

.bili-topic-badge {
  flex-shrink: 0;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1.25;
}

.bili-author-line {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
}

.bili-video-item:hover .bili-meta {
  color: var(--ej-body);
}

@media (max-width: 520px) {
  .bili-cover {
    border-radius: 8px;
  }

  .bili-cover-mask {
    height: 34px;
    padding: 0 6px 5px;
    font-size: 11px;
  }

  .bili-title {
    font-size: 13px;
    line-height: 1.4;
    height: calc(13px * 1.4 * 2);
  }

  .bili-meta {
    font-size: 11.5px;
  }
}
</style>

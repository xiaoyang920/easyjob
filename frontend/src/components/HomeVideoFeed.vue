<template>
  <section class="bili-feed-shell" aria-label="视频列表">
    <div class="bili-toolbar">
      <form class="bili-search" role="search" @submit.prevent="change({ vq: input.trim() })">
        <input
          v-model="input"
          type="search"
          aria-label="搜索视频"
          placeholder="搜索公开视频…"
          maxlength="100"
          @input="!input && q && change({ vq: '' })"
        />
        <button type="submit" aria-label="搜索"><Search :size="15" /></button>
      </form>

      <div class="bili-toolbar-right">
        <button
          v-if="q || topic"
          type="button"
          class="bili-filter-reset"
          @click="change({ vq: '', vtopic: '' })"
        >
          清除筛选 ×
        </button>
        <span v-else-if="!loading && !error && items.length" class="bili-count">
          当前页 {{ items.length }} 个视频
        </span>
        <RouterLink to="/my-media" class="bili-media-link">
          <Upload :size="13" />
          <span>我的媒体库 ↗</span>
        </RouterLink>
      </div>
    </div>

    <div v-if="loading" class="bili-empty" role="status">正在加载视频…</div>
    <div v-else-if="error" class="bili-empty" role="alert">
      <Film :size="28" />
      <p>视频暂时无法加载</p>
      <button type="button" class="bili-reset-btn" @click="load">重新加载</button>
    </div>
    <div v-else-if="!items.length" class="bili-empty" role="status">
      <Film :size="28" />
      <p>{{ q || topic || page > 1 ? '没有找到匹配的视频' : '暂时还没有公开视频' }}</p>
      <button
        v-if="q || topic || page > 1"
        type="button"
        class="bili-reset-btn"
        @click="change({ vq: '', vtopic: '' })"
      >
        查看全部视频
      </button>
      <RouterLink v-else to="/my-media" class="bili-reset-btn">
        前往我的媒体库发布 ↗
      </RouterLink>
    </div>

    <div v-else class="bili-video-grid">
      <RouterLink
        v-for="video in items"
        :key="video.id"
        class="bili-video-item"
        :to="detail(video.id)"
        :aria-label="'观看视频：' + video.title"
        @click="remember"
        @pointerenter="previewAfterDelay($event, video.id)"
        @pointerleave="stopPreview"
        @pointercancel="stopPreview"
      >
        <div class="bili-cover">
          <img class="bili-cover-img" :src="video.coverUrl" alt="" loading="lazy" />
          <video
            v-if="preview === video.id"
            :src="video.streamUrl"
            muted
            autoplay
            playsinline
            loop
            aria-hidden="true"
            @error="stopPreview"
          />
          <span v-if="video.hls" class="bili-hover-badge" aria-hidden="true">HLS</span>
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
        <div class="bili-info">
          <h3 class="bili-title" :title="video.title">{{ video.title }}</h3>
          <div class="bili-meta">
            <span v-if="names[video.authorId]" class="bili-up-badge" aria-hidden="true">UP</span>
            <span v-else-if="video.topic" class="bili-topic-badge">{{ video.topic }}</span>
            <span v-if="names[video.authorId] || dateLabel(video.publishedAt)" class="bili-author-line">
              <template v-if="names[video.authorId]">{{ names[video.authorId] }}</template>
              <template v-if="names[video.authorId] && dateLabel(video.publishedAt)"> · </template>
              <template v-if="dateLabel(video.publishedAt)">{{ dateLabel(video.publishedAt) }}</template>
            </span>
          </div>
        </div>
      </RouterLink>
    </div>

    <nav v-if="!loading && !error && (page > 1 || more)" class="bili-pagination" aria-label="视频分页">
      <button type="button" class="bili-page-btn" :disabled="page <= 1" @click="change({}, page - 1)">
        上一页
      </button>
      <span class="bili-page-info">第 {{ page }} 页</span>
      <button type="button" class="bili-page-btn" :disabled="!more" @click="change({}, page + 1)">
        下一页
      </button>
    </nav>
  </section>
</template>

<script setup lang="ts">
import { ref, computed, watch, onBeforeUnmount, nextTick } from 'vue'
import { useRouter, useRoute, type LocationQueryRaw } from 'vue-router'
import { Film, Search, Upload } from '@lucide/vue'
import request from '@/utils/request'
import { latestRequest } from '@/utils/latestRequest'
import { dateLabel, runtime, topics, type ChannelVideo, type VideoPage } from '@/utils/videoChannel'

const route = useRoute()
const router = useRouter()

const q = computed(() =>
  String(route.query.vq || '')
    .trim()
    .slice(0, 100),
)
const topic = computed(() => topics.find((name) => name === route.query.vtopic) || '')
const sort = computed(() =>
  route.query.vsort === 'latest'
    ? 'latest'
    : route.query.vsort === 'popular'
      ? 'popular'
      : 'recommend',
)
const page = computed(() =>
  Math.max(1, Math.min(Math.floor(Number(route.query.vpage) || 1), 10000)),
)

const input = ref(q.value)
const items = ref<ChannelVideo[]>([])
const more = ref(false)
const loading = ref(true)
const error = ref(false)
const names = ref<Record<string, string>>({})

const formatCompactCount = (n: number) => (n >= 10000 ? (n / 10000).toFixed(1) + '万' : String(n))

async function loadAuthors(videos: ChannelVideo[], run: ReturnType<typeof requests.begin>) {
  const ids = [...new Set(videos.map((v) => v.authorId).filter(Boolean))].join(',')
  if (!ids) return
  try {
    const result = await request.get<Record<string, string>>('/user/space/names', {
      params: { ids },
      signal: run.signal,
    })
    if (run.isCurrent()) names.value = result.data
  } catch {
    // Metadata is optional. Keep video links playable while profiles are unavailable.
  }
}

const requests = latestRequest()
const preview = ref('')
let timer: number | undefined

function stopPreview() {
  window.clearTimeout(timer)
  preview.value = ''
}

function previewAfterDelay(e: PointerEvent, id: string) {
  stopPreview()
  if (e.pointerType !== 'mouse' || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  timer = window.setTimeout(() => (preview.value = id), 400)
}

function change(filter: Record<string, string>, n = 1) {
  const query: LocationQueryRaw = {
    ...route.query,
    ...filter,
    vpage: n === 1 ? undefined : String(n),
  }
  for (const key of ['vq', 'vtopic', 'vsort'] as const) {
    if (!query[key]) delete query[key]
  }
  void router.replace({ query })
}

function detail(id: string) {
  return {
    name: 'VideoDetail',
    params: { id },
    query: {
      tab: 'videos',
      vq: q.value || undefined,
      vtopic: topic.value || undefined,
      vsort: sort.value,
      vpage: String(page.value),
    },
  }
}

function remember() {
  try {
    sessionStorage.setItem(
      'video-return',
      JSON.stringify({ query: filterKey.value, y: window.scrollY }),
    )
  } catch {
    /* optional */
  }
}

const filterKey = computed(() => JSON.stringify([q.value, topic.value, sort.value, page.value]))

async function load() {
  if (route.name !== 'Home' || route.query.tab !== 'videos') return
  const run = requests.begin()
  stopPreview()
  input.value = q.value
  loading.value = true
  error.value = false
  try {
    const { data } = await request.get<VideoPage>('/media/videos', {
      params: { q: q.value, topic: topic.value, sort: sort.value, page: page.value },
      signal: run.signal,
    })
    if (!run.isCurrent()) return
    names.value = {}
    items.value = data.items
    void loadAuthors(data.items, run)
    more.value = data.more
  } catch {
    if (run.isCurrent()) error.value = true
  } finally {
    if (run.isCurrent()) loading.value = false
  }
  await nextTick()
  if (!run.isCurrent()) return
  try {
    const saved = JSON.parse(sessionStorage.getItem('video-return') || 'null')
    sessionStorage.removeItem('video-return')
    if (saved?.query === filterKey.value) window.scrollTo(0, saved.y)
  } catch {
    /* optional */
  }
}

watch(filterKey, load, { immediate: true })
onBeforeUnmount(() => {
  requests.cancel()
  stopPreview()
})
</script>

<style scoped>
.bili-feed-shell {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 20px;
}

.bili-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px 16px;
}

.bili-search {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  width: min(320px, 100%);
  padding: 0 14px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  transition: border-color 160ms ease, box-shadow 160ms ease;
}

.bili-search:focus-within {
  border-color: var(--ej-ink);
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.45), transparent);
}

.bili-search input,
.bili-search button {
  background: transparent;
  border: 0;
  outline: none;
  padding: 0;
  color: inherit;
  font: inherit;
  font-size: 13px;
}

.bili-search input {
  flex: 1;
  min-width: 0;
}

.bili-search input::placeholder {
  color: var(--ej-muted);
}

.bili-search button {
  display: grid;
  place-items: center;
  color: var(--ej-muted);
  cursor: pointer;
  padding: 3px;
  transition: color 160ms ease;
}

.bili-search button:hover {
  color: var(--ej-ink);
}

.bili-toolbar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 14px;
  margin-left: auto;
}

.bili-count {
  font-size: 12px;
  color: var(--ej-muted);
  white-space: nowrap;
}

.bili-filter-reset {
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: color-mix(in srgb, var(--studio-coral) 12%, var(--ej-surface));
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.bili-filter-reset:hover {
  border-color: var(--ej-ink);
}

.bili-media-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 34px;
  padding: 0 14px;
  border-radius: 999px;
  border: 1px solid var(--ej-ink);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font-size: 12px;
  font-weight: 700;
  text-decoration: none;
  white-space: nowrap;
  transition: background 160ms ease, color 160ms ease, transform 160ms ease;
}

.bili-media-link:hover {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  transform: translateY(-1px);
}

.bili-empty {
  padding: 60px 24px;
  border-radius: 18px;
  border: 1.5px dashed var(--ej-line);
  background: color-mix(in srgb, var(--ej-surface) 65%, transparent);
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 10px;
  color: var(--ej-muted);
}

.bili-empty p {
  margin: 0;
  color: var(--ej-ink);
  font-size: 15px;
  font-weight: 700;
}

.bili-reset-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 18px;
  border-radius: 999px;
  border: 1.5px solid var(--ej-ink);
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font: inherit;
  font-size: 13px;
  font-weight: 700;
  text-decoration: none;
  cursor: pointer;
}

/* Bilibili-style borderless feed grid */
.bili-video-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 28px 18px;
}

.bili-video-item {
  text-decoration: none;
  background: transparent;
  border: none;
  padding: 0;
  display: flex;
  flex-direction: column;
  cursor: pointer;
  min-width: 0;
  outline: none;
}

.bili-video-item:focus-visible .bili-cover {
  outline: 2px solid var(--ej-ink);
  outline-offset: 3px;
}

.bili-cover {
  position: relative;
  aspect-ratio: 16 / 9;
  border-radius: 10px;
  overflow: hidden;
  background: #18181b;
  border: 1px solid color-mix(in srgb, var(--ej-ink) 10%, transparent);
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

.bili-cover video {
  position: absolute;
  inset: 0;
  object-fit: cover;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.bili-hover-badge {
  position: absolute;
  top: 8px;
  right: 8px;
  padding: 3px 7px;
  border-radius: 4px;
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
  color: var(--studio-coral);
}

:global(html.dark) .bili-video-item:hover .bili-title {
  color: var(--studio-lime);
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
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.42), var(--ej-surface));
  color: var(--ej-ink);
  font-size: 10.5px;
  font-weight: 650;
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

.bili-pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding-top: 8px;
}

.bili-page-btn {
  padding: 7px 16px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease;
}

.bili-page-btn:hover:not(:disabled) {
  border-color: var(--ej-ink);
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.4), var(--ej-surface));
}

.bili-page-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.bili-page-info {
  font-size: 13px;
  color: var(--ej-muted);
  font-weight: 600;
}

@media (max-width: 1039px) {
  .bili-video-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 22px 14px;
  }
}

@media (max-width: 719px) {
  .bili-toolbar-right {
    margin-left: 0;
  }

  .bili-video-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 18px 10px;
  }
}

@media (max-width: 520px) {
  .bili-search {
    width: 100%;
  }

  .bili-toolbar-right {
    width: 100%;
    justify-content: space-between;
  }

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

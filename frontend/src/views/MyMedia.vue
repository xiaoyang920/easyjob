<template>
  <main class="my-media-page">
    <div class="shell">
      <div class="top-row">
        <RouterLink to="/user-space" class="back-link">
          <ArrowLeft :size="15" />
          <span>我的空间</span>
        </RouterLink>
        <RouterLink class="back-link" to="/?tab=videos"><Video :size="15" />视频频道</RouterLink>
        <span class="privacy-badge">
          <Lock :size="12" />
          <span>默认仅自己可见</span>
        </span>
      </div>

      <header class="hero">
        <div class="hero-copy">
          <h1>我的媒体</h1>
          <p class="subtitle">
            上传视频与音频素材，支持分片断点续传、多清晰度 HLS 播放。视频转码完成后，可选择发布到视频频道。
          </p>
        </div>
        <div class="hero-actions">
          <button type="button" class="btn-secondary" :disabled="loading" @click="load">
            <RefreshCw :size="15" :class="{ spin: loading }" />
            <span>刷新</span>
          </button>
          <button type="button" class="btn-primary" :disabled="busy" @click="pick()">
            <Upload :size="16" />
            <span>上传文件</span>
          </button>
        </div>
        <input ref="picker" hidden type="file" accept="video/*,audio/*" @change="upload" />
      </header>

      <!-- Quota & Library Overview -->
      <section class="overview" aria-label="媒体库概览">
        <article class="stat-card quota-card">
          <div class="stat-head">
            <span class="stat-label"><HardDrive :size="14" /> 已用容量</span>
            <strong class="stat-value">{{ formatBytes(totalBytes) }} <small>/ 2 GiB</small></strong>
          </div>
          <div class="quota-track" role="progressbar" :aria-valuenow="quotaPercent" aria-valuemin="0" aria-valuemax="100">
            <i :style="{ width: Math.min(100, quotaPercent) + '%' }" :class="{ warn: quotaPercent >= 85 }" />
          </div>
          <div class="stat-foot">
            <span>{{ quotaPercent }}% 已占用</span>
            <span>{{ items.length }} / 100 个文件</span>
          </div>
        </article>

        <article class="stat-card">
          <div class="stat-head">
            <span class="stat-label"><CircleCheck :size="14" /> 可播放</span>
          </div>
          <div class="stat-big">{{ readyCount }}</div>
          <div class="stat-foot">
            <span>视频 {{ videoCount }} · 音频 {{ audioCount }}</span>
          </div>
        </article>

        <article class="stat-card">
          <div class="stat-head">
            <span class="stat-label">
              <LoaderCircle v-if="activeCount" :size="14" class="spin" />
              <Clock v-else :size="14" />
              任务状态
            </span>
          </div>
          <div class="stat-big">{{ activeCount }}</div>
          <div class="stat-foot">
            <span>待续传 {{ uploadingCount }} · 失败 {{ failedCount }}</span>
          </div>
        </article>
      </section>

      <!-- Error Alert -->
      <div v-if="error" class="alert-banner" role="alert">
        <CircleX :size="18" />
        <span class="alert-text">{{ error }}</span>
        <button type="button" class="btn-secondary btn-sm" @click="load">刷新列表</button>
      </div>

      <!-- Active Player Theater -->
      <section v-if="playing" class="player-card" aria-label="媒体播放器">
        <div class="player-head">
          <div class="player-title-wrap">
            <span class="kind-chip" :class="playing.kind || 'video'">
              <Video v-if="playing.kind === 'video'" :size="13" />
              <AudioLines v-else :size="13" />
              <span>{{ playing.kind === 'video' ? '视频' : '音频' }}</span>
            </span>
            <h2>{{ playing.name }}</h2>
          </div>
          <button type="button" class="btn-icon" aria-label="关闭" @click="playing = null">
            <X :size="16" />
            <span class="close-label">关闭</span>
          </button>
        </div>

        <MediaVideo
          v-if="playing.kind === 'video'"
          :key="playing.id"
          :url="url"
          :hls="playing.hls"
          @failed="playError"
        />
        <div v-else class="audio-stage">
          <div class="audio-art">
            <div class="audio-disc">
              <Headphones :size="30" />
            </div>
            <div class="audio-meta">
              <strong>{{ playing.name }}</strong>
              <span>AAC 音频 · {{ formatBytes(playing.size) }}<template v-if="playing.duration"> · {{ formatDuration(playing.duration) }}</template></span>
            </div>
          </div>
          <audio :key="playing.id" controls :src="url + 'stream'" @error="playError" />
        </div>

        <div class="player-meta-row">
          <span>{{ formatBytes(playing.size) }}</span>
          <span v-if="playing.duration">时长 {{ formatDuration(playing.duration) }}</span>
          <span v-if="playing.created">上传于 {{ formatDate(playing.created) }}</span>
        </div>

        <div v-if="otherReadyItems.length" class="up-next">
          <span class="up-next-label">切换播放</span>
          <div class="up-next-list">
            <button
              v-for="next in otherReadyItems.slice(0, 6)"
              :key="next.id"
              type="button"
              class="next-chip"
              @click="play(next)"
            >
              <Video v-if="next.kind === 'video'" :size="13" />
              <AudioLines v-else :size="13" />
              <span class="next-name">{{ next.name }}</span>
            </button>
          </div>
        </div>
      </section>

      <!-- Drag & Drop Zone (compact bar when items exist) -->
      <div
        v-if="items.length"
        class="drop-strip"
        :class="{ dragging, disabled: busy }"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
        @click="!busy && pick()"
      >
        <Upload :size="16" />
        <span>{{ dragging ? '松开即可开始上传' : '拖拽视频 / 音频到此处，或点击选择文件上传' }}</span>
        <small>单文件 ≤ 512 MiB · 最长 2 小时 · 4 MiB 分片校验</small>
      </div>

      <!-- Filter & View Toolbar -->
      <div v-if="items.length" class="toolbar">
        <div class="filter-pills" role="group" aria-label="按状态筛选">
          <button
            v-for="tab in statusTabs"
            :key="tab.value"
            type="button"
            class="pill"
            :class="{ active: statusFilter === tab.value }"
            :aria-pressed="statusFilter === tab.value"
            @click="statusFilter = tab.value"
          >
            <span>{{ tab.label }}</span>
            <span class="pill-count">{{ tab.count }}</span>
          </button>
        </div>

        <div class="toolbar-right">
          <label class="search-wrap">
            <Search :size="14" />
            <input v-model.trim="keyword" type="search" placeholder="搜索文件名或视频标题" aria-label="搜索文件名或视频标题" />
          </label>
          <select v-model="kindFilter" aria-label="按类型筛选" class="kind-select">
            <option value="all">全部类型</option>
            <option value="video">仅视频</option>
            <option value="audio">仅音频</option>
          </select>
          <div class="view-toggle" role="group" aria-label="视图切换">
            <button
              type="button"
              :class="{ active: viewMode === 'grid' }"
              :aria-pressed="viewMode === 'grid'"
              aria-label="网格视图"
              @click="viewMode = 'grid'"
            >
              <LayoutGrid :size="15" />
            </button>
            <button
              type="button"
              :class="{ active: viewMode === 'list' }"
              :aria-pressed="viewMode === 'list'"
              aria-label="列表视图"
              @click="viewMode = 'list'"
            >
              <List :size="15" />
            </button>
          </div>
        </div>
      </div>

      <!-- Loading Skeleton -->
      <div v-if="loading && !items.length" class="skeleton-grid" aria-label="正在读取媒体库">
        <div v-for="n in 3" :key="n" class="skeleton-card">
          <div class="skel-thumb" />
          <div class="skel-line wide" />
          <div class="skel-line short" />
        </div>
      </div>

      <!-- Empty State / Dropzone -->
      <section
        v-else-if="!items.length && !error"
        class="empty-dropzone"
        :class="{ dragging }"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
      >
        <div class="empty-icon">
          <Clapperboard :size="30" />
        </div>
        <h2>还没有媒体，上传一段视频或音频试试</h2>
        <p>支持 MP4、MOV、WebM、MKV、MP3、WAV 等格式，自动转码为自适应清晰度流，默认仅自己可见。</p>
        <div class="empty-specs">
          <span>单文件 ≤ 512 MiB</span>
          <span>时长 ≤ 2 小时</span>
          <span>总容量 2 GiB</span>
          <span>断点续传</span>
        </div>
        <button type="button" class="btn-primary" :disabled="busy" @click="pick()">
          <Upload :size="16" />
          <span>选择文件上传</span>
        </button>
      </section>

      <!-- Filtered Empty -->
      <section v-else-if="!filteredItems.length && items.length" class="empty-filtered">
        <FolderOpen :size="26" />
        <p>没有匹配的媒体文件</p>
        <button type="button" class="btn-secondary btn-sm" @click="resetFilters">清空筛选</button>
      </section>

      <!-- Media Items -->
      <ul v-else class="media-items" :class="viewMode">
        <li
          v-for="item in filteredItems"
          :key="item.id"
          class="media-card"
          :class="[item.status, { playing: playing?.id === item.id }]"
        >
          <div class="media-thumb" :class="item.kind || 'unknown'" @click="item.status === 'ready' && play(item)">
            <img
              v-if="item.status === 'ready' && item.kind === 'video' && item.publishedAt && !brokenCovers[item.id]"
              :src="`/api/media/${item.id}/content/cover?v=${item.editVersion ?? coverStamp}`"
              :alt="item.videoTitle || item.name"
              class="thumb-cover-img"
              loading="lazy"
              @error="brokenCovers[item.id] = true"
            />
            <div v-else class="thumb-art">
              <Video v-if="item.kind === 'video'" :size="28" />
              <AudioLines v-else-if="item.kind === 'audio'" :size="28" />
              <Film v-else :size="26" />
            </div>

            <span class="status-badge" :class="item.status">
              <LoaderCircle v-if="item.status === 'processing'" :size="11" class="spin" />
              {{ current === item.id && item.status === 'uploading' ? '上传中' : status[item.status] }}
            </span>

            <span v-if="item.duration" class="duration-badge">{{ formatDuration(item.duration) }}</span>
            <span v-if="item.hls && item.status === 'ready'" class="hls-badge">HLS</span>

            <div v-if="item.status === 'ready'" class="thumb-play-overlay" aria-hidden="true">
              <Play :size="22" />
            </div>
          </div>

          <div class="media-body">
            <div class="media-title-row">
              <strong :title="item.videoTitle || item.name">{{ item.videoTitle || item.name }}</strong>
              <span
                v-if="item.kind === 'video' && item.publicationStatus && item.publicationStatus !== 'private'"
                class="pub-status-chip"
                :class="item.publicationStatus"
              >
                {{ publicationStatusLabel(item.publicationStatus) }}
              </span>
            </div>

            <p class="media-meta">
              <span>{{ formatBytes(item.size) }}</span>
              <span v-if="item.duration" class="meta-dot">· {{ formatDuration(item.duration) }}</span>
              <span v-if="item.created" class="meta-dot">· {{ formatDate(item.created) }}</span>
            </p>

            <p v-if="item.reviewReason && (item.publicationStatus === 'rejected' || item.publicationStatus === 'removed')" class="media-review-reason">
              {{ reviewReasonLabel(item.publicationStatus) }}：{{ item.reviewReason }}
            </p>

            <p v-if="item.error" class="media-error">
              <span>{{ item.error }}</span>
              <span v-if="item.retryAt"> · 将于 {{ new Date(item.retryAt).toLocaleTimeString() }} 重试</span>
            </p>

            <div v-if="item.status === 'processing'" class="progress-block">
              <progress :value="item.progress" max="100" aria-label="转码进度" />
              <small>{{ item.progress }}% · 第 {{ item.attempts }} 次处理</small>
            </div>

            <div v-if="item.status === 'uploading'" class="progress-block">
              <progress :value="item.received" :max="item.size" aria-label="上传进度" />
              <small>{{ uploadPercent(item) }}% · {{ current === item.id ? '正在上传' : pending?.id === item.id ? '可继续上传' : '选择原文件续传' }}</small>
            </div>

            <div class="media-actions">
              <button
                v-if="current === item.id"
                type="button"
                class="btn-secondary btn-sm"
                @click="controller?.abort()"
              >
                <Pause :size="14" />
                <span>暂停</span>
              </button>
              <button
                v-else-if="item.status === 'uploading'"
                type="button"
                class="btn-accent btn-sm"
                :disabled="busy"
                @click="pick(item)"
              >
                <Upload :size="14" />
                <span>继续上传</span>
              </button>
              <button
                v-if="item.status === 'ready'"
                type="button"
                class="btn-primary btn-sm"
                @click="play(item)"
              >
                <Play :size="14" />
                <span>播放</span>
              </button>
              <RouterLink
                v-if="current !== item.id && (item.kind === 'video' || (!item.kind && isVideoFilename(item.name)))"
                :to="'/submit-video/' + item.id"
                class="btn-secondary btn-sm submit-link-btn"
              >
                <span>{{ item.videoTitle ? '编辑投稿' : '去投稿' }}</span>
              </RouterLink>
              <VideoPublication v-if="item.status === 'ready' && item.kind === 'video'" :item="item" @changed="onPublicationChanged" />
              <button
                v-if="item.status !== 'processing'"
                type="button"
                class="btn-danger-ghost btn-sm"
                :disabled="current === item.id"
                @click="remove(item)"
              >
                <Trash :size="14" />
                <span>删除</span>
              </button>
            </div>
          </div>
        </li>
      </ul>
    </div>
  </main>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  ArrowLeft,
  AudioLines,
  CircleCheck,
  CircleX,
  Clapperboard,
  Clock,
  Film,
  FolderOpen,
  HardDrive,
  Headphones,
  LayoutGrid,
  List,
  LoaderCircle,
  Lock,
  Pause,
  Play,
  RefreshCw,
  Search,
  Trash,
  Upload,
  Video,
  X,
} from '@lucide/vue'
import request from '@/utils/request'
import VideoPublication from '@/components/VideoPublication.vue'
import MediaVideo from '@/components/MediaVideo.vue'
import {
  isVideoFilename,
  publicationStatusLabel,
  reviewReasonLabel,
  type PublicationStatus,
} from '@/utils/videoChannel'

type StatusKey = keyof typeof status
type Item = {
  publishedAt?: number | null
  editVersion?: number
  publicationStatus?: PublicationStatus | null
  reviewStatus?: string | null
  reviewVersion?: number | null
  reviewReason?: string | null
  submittedAt?: number | null
  reviewedAt?: number | null
  videoTitle?: string | null
  videoTopic?: string | null
  videoSummary?: string | null
  hls: boolean
  attempts: number
  progress: number
  retryAt: number
  created?: number
  storedBytes?: number
  id: string
  name: string
  size: number
  received: number
  kind: 'audio' | 'video' | null
  duration: number | null
  error: string | null
  status: StatusKey
}

const status = {
  uploading: '待续传',
  queued: '等待处理',
  processing: '正在转码',
  ready: '可播放',
  failed: '处理失败',
}

const chunkSize = 4 * 1024 ** 2
const quotaLimitBytes = 2 * 1024 ** 3

const items = ref<Item[]>([])
const picker = ref<HTMLInputElement>()
const error = ref('')
const busy = ref(false)
const loading = ref(true)
const current = ref('')
const playing = ref<Item | null>(null)
const dragging = ref(false)
const coverStamp = ref(Date.now())
const brokenCovers = ref<Record<string, boolean>>({})

function onPublicationChanged() {
  coverStamp.value = Date.now()
  brokenCovers.value = {}
  void load()
}

const statusFilter = ref<'all' | StatusKey>('all')
const kindFilter = ref<'all' | 'video' | 'audio'>('all')
const keyword = ref('')
const viewMode = ref<'grid' | 'list'>('grid')

const url = computed(() => '/api/media/' + playing.value?.id + '/content/')

const totalBytes = computed(() => items.value.reduce((sum, item) => sum + (item.size || 0), 0))
const quotaPercent = computed(() => Math.round((totalBytes.value / quotaLimitBytes) * 100))
const readyCount = computed(() => items.value.filter((i) => i.status === 'ready').length)
const videoCount = computed(() => items.value.filter((i) => i.kind === 'video').length)
const audioCount = computed(() => items.value.filter((i) => i.kind === 'audio').length)
const uploadingCount = computed(() => items.value.filter((i) => i.status === 'uploading').length)
const failedCount = computed(() => items.value.filter((i) => i.status === 'failed').length)
const activeCount = computed(
  () => items.value.filter((i) => i.status === 'queued' || i.status === 'processing').length,
)

const otherReadyItems = computed(() =>
  items.value.filter((i) => i.status === 'ready' && i.id !== playing.value?.id),
)

const statusTabs = computed(() => [
  { value: 'all' as const, label: '全部', count: items.value.length },
  { value: 'ready' as const, label: '可播放', count: readyCount.value },
  { value: 'processing' as const, label: '转码中', count: items.value.filter((i) => i.status === 'processing').length },
  { value: 'queued' as const, label: '等待处理', count: items.value.filter((i) => i.status === 'queued').length },
  { value: 'uploading' as const, label: '待续传', count: uploadingCount.value },
  { value: 'failed' as const, label: '失败', count: failedCount.value },
])

const filteredItems = computed(() => {
  const q = keyword.value.toLowerCase()
  return items.value.filter((item) => {
    if (statusFilter.value !== 'all' && item.status !== statusFilter.value) return false
    if (kindFilter.value !== 'all' && item.kind !== kindFilter.value) return false
    if (
      q &&
      !item.name.toLowerCase().includes(q) &&
      !(item.videoTitle || '').toLowerCase().includes(q)
    ) {
      return false
    }
    return true
  })
})

const pending = ref<{ id: string; file: File }>()
let resume: Item | undefined
let controller: AbortController | undefined
let poll: number
let renew: number
let version = 0
const account = localStorage.getItem('userId')

function formatBytes(bytes: number) {
  if (!bytes) return '0 B'
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KiB'
  if (bytes < 1024 ** 3) return (bytes / 1024 ** 2).toFixed(2) + ' MiB'
  return (bytes / 1024 ** 3).toFixed(2) + ' GiB'
}

function formatDuration(sec: number) {
  const total = Math.max(0, Math.ceil(sec))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`
}

function formatDate(ts: number) {
  if (!ts) return ''
  const d = new Date(ts)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getMonth() + 1}月${d.getDate()}日`
}

function uploadPercent(item: Item) {
  if (!item.size) return 0
  return Math.floor((100 * item.received) / item.size)
}

function resetFilters() {
  statusFilter.value = 'all'
  kindFilter.value = 'all'
  keyword.value = ''
}

function checkAccount() {
  if (localStorage.getItem('userId') !== account) throw new Error('登录账号已变化，请重新进入媒体库')
}

function failure(e: unknown) {
  error.value = e instanceof Error ? e.message : '请求失败，请稍后重试'
}

async function load() {
  const generation = ++version
  loading.value = true
  try {
    checkAccount()
    const result = await request.get<Item[]>('/media')
    if (generation === version) {
      items.value = result.data
      error.value = ''
    }
  } catch (e) {
    failure(e)
  } finally {
    loading.value = false
  }
}

function pick(item?: Item) {
  resume = item
  if (item && pending.value?.id === item.id) {
    void uploadFile(pending.value.file)
    return
  }
  picker.value?.click()
}

function onDragOver() {
  if (!busy.value) dragging.value = true
}

function onDrop(event: DragEvent) {
  dragging.value = false
  if (busy.value) return
  const file = event.dataTransfer?.files?.[0]
  if (!file) return
  resume = undefined
  void uploadFile(file)
}

async function upload() {
  const file = picker.value?.files?.[0]
  if (!file || busy.value) return
  picker.value!.value = ''
  await uploadFile(file)
}

async function uploadFile(file: File) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  version++
  controller = new AbortController()
  const signal = controller.signal
  try {
    checkAccount()
    if (!crypto.subtle) throw new Error('请使用 HTTPS 或本机地址上传，以便校验文件')
    if (!file.size || file.size > 512 * 1024 ** 2 || file.name.length > 180)
      throw new Error('请检查文件大小和文件名长度')
    if (resume && (resume.name !== file.name || resume.size !== file.size))
      throw new Error('请选择原文件续传')
    const item = resume
      ? (await request.get<Item & { hashes: string[] }>('/media/' + resume.id)).data
      : {
          ...(await request.post<Item>('/media', { name: file.name, size: file.size })).data,
          hashes: [] as string[],
        }
    current.value = item.id
    pending.value = { id: item.id, file }
    items.value = [item, ...items.value.filter((i) => i.id !== item.id)]
    for (let offset = 0; offset < file.size; offset += chunkSize) {
      signal.throwIfAborted()
      const data = await file.slice(offset, offset + chunkSize).arrayBuffer()
      const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), (b) =>
        b.toString(16).padStart(2, '0'),
      ).join('')
      if (offset < item.received) {
        if (hash !== item.hashes[offset / chunkSize]) {
          pending.value = undefined
          throw new Error('已上传部分与所选文件不同，请重新选择')
        }
        continue
      }
      checkAccount()
      const result = await request.put<Item>('/media/' + item.id + '/chunk', data, {
        params: { offset },
        signal,
        timeout: 90000,
        headers: { 'Content-Type': 'application/octet-stream', 'X-Chunk-SHA256': hash },
      })
      const row = items.value.find((i) => i.id === item.id)
      if (row) Object.assign(row, result.data)
    }
    pending.value = undefined
  } catch (e) {
    if (!signal.aborted) failure(e)
  } finally {
    current.value = ''
    busy.value = false
    if (!error.value) await load()
  }
}

async function play(item: Item) {
  try {
    checkAccount()
    await request.post('/media/' + item.id + '/play')
    playing.value = item
    error.value = ''
  } catch (e) {
    failure(e)
  }
}

function playError() {
  error.value = '无法播放，请重新点击播放或检查浏览器格式支持'
  playing.value = null
}

async function remove(item: Item) {
  if (
    !window.confirm(
      '永久删除底层素材「' +
        item.name +
        '」？此操作会同时删除视频文件且不可恢复；若仅想丢弃或删除视频稿件，请进入投稿页操作。',
    )
  ) {
    return
  }
  try {
    checkAccount()
    if (playing.value?.id === item.id) playing.value = null
    await request.delete('/media/' + item.id)
    if (pending.value?.id === item.id) pending.value = undefined
    await load()
  } catch (e) {
    failure(e)
  }
}

onMounted(() => {
  void load()
  poll = window.setInterval(() => {
    if (!busy.value && items.value.some((i) => ['queued', 'processing'].includes(i.status)))
      void load()
  }, 3000)
  renew = window.setInterval(() => {
    if (playing.value) void play(playing.value)
  }, 20 * 60 * 1000)
})

onUnmounted(() => {
  window.clearInterval(poll)
  window.clearInterval(renew)
  controller?.abort()
})
</script>

<style scoped>
.my-media-page {
  min-height: 100vh;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-family: var(--ej-font);
  padding: calc(var(--ej-header-height, 72px) + 28px) clamp(16px, 4vw, 48px) 72px;
  isolation: isolate;
}

.my-media-page::before {
  content: '';
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  opacity: var(--ej-texture-opacity);
  background: repeating-radial-gradient(circle at 20% 30%, var(--ej-texture) 0 0.65px, transparent 0.85px 4px);
  background-size: 7px 7px;
}

.shell {
  max-width: 1120px;
  margin: 0 auto;
  display: grid;
  gap: 20px;
}

/* Top breadcrumb */
.top-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 13px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
  transition: background 180ms ease, border-color 180ms ease, transform 240ms var(--studio-spring);
}

.back-link:hover {
  background: var(--studio-lime);
  border-color: var(--ej-ink);
  color: var(--ej-on-color);
  transform: translateX(-2px);
}

.privacy-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-muted);
  font-size: 12px;
  font-weight: 600;
}

/* Hero */
.hero {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
  flex-wrap: wrap;
}

.hero-copy h1 {
  margin: 0;
  font-size: clamp(32px, 5vw, 48px);
  font-weight: 800;
  letter-spacing: -0.03em;
  line-height: 1.1;
}

.subtitle {
  margin: 8px 0 0;
  color: var(--ej-muted);
  font-size: 14px;
  line-height: 1.6;
}

.hero-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

/* Buttons */
button {
  font: inherit;
  cursor: pointer;
}

button:disabled {
  opacity: 0.52;
  cursor: not-allowed;
}

.btn-primary,
.btn-secondary,
.btn-accent,
.btn-danger-ghost,
.btn-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 10px 18px;
  border-radius: 999px;
  font-size: 14px;
  font-weight: 650;
  border: 1px solid var(--ej-ink);
  transition:
    background 180ms ease,
    color 180ms ease,
    border-color 180ms ease,
    box-shadow 260ms var(--studio-spring),
    transform 260ms var(--studio-spring);
}

.btn-sm {
  padding: 7px 14px;
  font-size: 13px;
  gap: 5px;
}

.btn-primary {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
  box-shadow: var(--ej-shadow);
}

.btn-primary:hover:not(:disabled) {
  box-shadow: 4px 4px 0 var(--ej-ink);
  transform: translateY(-2px);
}

.btn-secondary,
.btn-icon {
  background: var(--ej-surface);
  color: var(--ej-ink);
  border-color: var(--ej-line);
}

.btn-secondary:hover:not(:disabled),
.btn-icon:hover:not(:disabled) {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
  transform: translateY(-1px);
}

.btn-accent {
  background: var(--ej-ink);
  color: var(--ej-surface);
  border-color: var(--ej-ink);
}

.btn-accent:hover:not(:disabled) {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  transform: translateY(-1px);
}

.btn-danger-ghost {
  background: transparent;
  color: var(--ej-muted);
  border-color: var(--ej-line);
}

.btn-danger-ghost:hover:not(:disabled) {
  background: color-mix(in srgb, var(--studio-coral-soft) 80%, var(--ej-surface));
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}

/* Overview strip */
.overview {
  display: grid;
  grid-template-columns: 1.65fr 1fr 1fr;
  gap: 14px;
}

.stat-card {
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: 20px;
  padding: 18px 20px;
  box-shadow: var(--ej-shadow);
  display: grid;
  gap: 10px;
  align-content: space-between;
  min-width: 0;
}

.quota-card {
  background: linear-gradient(
    135deg,
    color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.55), var(--ej-surface)) 0%,
    var(--ej-surface) 92%
  );
}

.stat-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.stat-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 650;
  color: var(--ej-body);
}

.stat-value {
  font-size: 18px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  color: var(--ej-ink);
}

.stat-value small {
  font-size: 13px;
  font-weight: 600;
  color: var(--ej-muted);
}

.stat-big {
  font-size: 32px;
  font-weight: 800;
  line-height: 1;
  font-variant-numeric: tabular-nums;
}

.quota-track {
  height: 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--ej-ink) 12%, transparent);
  overflow: hidden;
}

.quota-track i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--ej-ink);
  transition: width 320ms ease;
}

.quota-track i.warn {
  background: var(--studio-coral);
}

.stat-foot {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--ej-muted);
}

/* Error Alert */
.alert-banner {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 16px;
  border-radius: 16px;
  border: 1.5px solid var(--ej-coral-text);
  background: color-mix(in srgb, var(--studio-coral) 14%, var(--ej-surface));
  color: var(--ej-ink);
  font-size: 14px;
}

.alert-banner > svg {
  color: var(--ej-coral-text);
  flex-shrink: 0;
}

.alert-text {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

/* Player Theater */
.player-card {
  background: var(--ej-surface);
  border: 1.5px solid var(--ej-ink);
  border-radius: 24px;
  padding: 20px;
  box-shadow: var(--ej-shadow-lift);
  display: grid;
  gap: 14px;
}

.player-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.player-title-wrap {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex: 1;
}

.player-title-wrap h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 750;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kind-chip {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
  border: 1px solid var(--ej-ink);
  background: color-mix(in srgb, var(--studio-violet) var(--ej-tint), var(--ej-surface));
  color: var(--ej-ink);
}

.kind-chip.audio {
  background: color-mix(in srgb, var(--studio-lime) var(--ej-tint), var(--ej-surface));
}

.close-label {
  font-size: 13px;
}

.audio-stage {
  display: grid;
  gap: 14px;
  padding: 22px;
  border-radius: 16px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
}

.audio-art {
  display: flex;
  align-items: center;
  gap: 16px;
}

.audio-disc {
  width: 60px;
  height: 60px;
  border-radius: 16px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border: 1.5px solid var(--ej-ink);
  box-shadow: var(--ej-shadow);
}

.audio-meta {
  display: grid;
  gap: 4px;
  min-width: 0;
}

.audio-meta strong {
  font-size: 16px;
  overflow-wrap: anywhere;
}

.audio-meta span {
  font-size: 13px;
  color: var(--ej-muted);
}

audio {
  width: 100%;
  display: block;
}

.player-meta-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 14px;
  font-size: 12px;
  color: var(--ej-muted);
  padding-top: 2px;
}

.up-next {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-top: 12px;
  border-top: 1px solid var(--ej-hairline);
}

.up-next-label {
  font-size: 12px;
  font-weight: 700;
  color: var(--ej-muted);
  flex-shrink: 0;
}

.up-next-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.next-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 220px;
  padding: 5px 12px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-size: 12px;
  font-weight: 600;
  transition: background 180ms ease, border-color 180ms ease;
}

.next-chip:hover {
  background: var(--studio-lime);
  border-color: var(--ej-ink);
  color: var(--ej-on-color);
}

.next-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Drop Strip */
.drop-strip {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 14px 18px;
  border-radius: 16px;
  border: 1.5px dashed var(--ej-line);
  background: color-mix(in srgb, var(--ej-surface) 70%, transparent);
  color: var(--ej-body);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 180ms ease, border-color 180ms ease;
}

.drop-strip small {
  color: var(--ej-muted);
  font-weight: 500;
  font-size: 12px;
}

.drop-strip:hover:not(.disabled),
.drop-strip.dragging {
  border-color: var(--ej-ink);
  background: color-mix(in srgb, var(--studio-lime) var(--ej-tint), var(--ej-surface));
}

.drop-strip.disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

/* Toolbar */
.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
}

.filter-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 7px 13px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-body);
  font-size: 13px;
  font-weight: 600;
  transition: background 180ms ease, border-color 180ms ease, color 180ms ease;
}

.pill:hover {
  border-color: var(--ej-ink);
  color: var(--ej-ink);
}

.pill.active {
  background: var(--ej-ink);
  color: var(--ej-surface);
  border-color: var(--ej-ink);
}

.pill-count {
  font-size: 11px;
  opacity: 0.78;
  font-variant-numeric: tabular-nums;
}

.toolbar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.search-wrap {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 0 12px;
  height: 36px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-muted);
}

.search-wrap:focus-within {
  border-color: var(--ej-ink);
}

.search-wrap input {
  border: 0;
  outline: none;
  background: transparent;
  color: var(--ej-ink);
  font-size: 13px;
  width: 140px;
}

.kind-select {
  height: 36px;
  padding: 0 12px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.view-toggle {
  display: inline-flex;
  padding: 3px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  gap: 2px;
}

.view-toggle button {
  display: grid;
  place-items: center;
  width: 30px;
  height: 28px;
  border-radius: 999px;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
}

.view-toggle button.active {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}

/* Skeleton */
.skeleton-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.skeleton-card {
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 20px;
  overflow: hidden;
  padding-bottom: 18px;
  display: grid;
  gap: 12px;
}

.skel-thumb {
  aspect-ratio: 16 / 9;
  background: color-mix(in srgb, var(--ej-ink) 8%, var(--ej-surface));
  animation: pulse 1.4s ease-in-out infinite;
}

.skel-line {
  height: 14px;
  margin: 0 16px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--ej-ink) 9%, var(--ej-surface));
  animation: pulse 1.4s ease-in-out infinite;
}

.skel-line.wide {
  width: 68%;
}

.skel-line.short {
  width: 42%;
}

@keyframes pulse {
  0%, 100% { opacity: 0.55; }
  50% { opacity: 1; }
}

/* Empty states */
.empty-dropzone {
  background: var(--ej-surface);
  border: 2px dashed var(--ej-line);
  border-radius: 26px;
  padding: clamp(44px, 7vw, 76px) 24px;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 14px;
  box-shadow: var(--ej-shadow);
  transition: border-color 180ms ease, background 180ms ease;
}

.empty-dropzone.dragging {
  border-color: var(--ej-ink);
  background: color-mix(in srgb, var(--studio-lime) var(--ej-tint), var(--ej-surface));
}

.empty-icon {
  width: 64px;
  height: 64px;
  border-radius: 20px;
  display: grid;
  place-items: center;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border: 1.5px solid var(--ej-ink);
  box-shadow: var(--ej-shadow);
}

.empty-dropzone h2 {
  margin: 4px 0 0;
  font-size: clamp(20px, 3vw, 26px);
  font-weight: 800;
}

.empty-dropzone p {
  margin: 0;
  max-width: 460px;
  color: var(--ej-muted);
  font-size: 14px;
  line-height: 1.65;
}

.empty-specs {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-bottom: 6px;
}

.empty-specs span {
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  font-size: 12px;
  font-weight: 600;
  color: var(--ej-body);
}

.empty-filtered {
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 20px;
  padding: 48px 20px;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 10px;
  color: var(--ej-muted);
}

.empty-filtered p {
  margin: 0;
  font-size: 14px;
}

/* Media Grid & List */
.media-items {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 16px;
}

.media-items.grid {
  grid-template-columns: repeat(3, minmax(0, 1fr));
}

.media-items.list {
  grid-template-columns: 1fr;
}

.media-card {
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: 20px;
  overflow: hidden;
  box-shadow: var(--ej-shadow);
  display: flex;
  flex-direction: column;
  min-width: 0;
  transition: transform 240ms var(--studio-spring), box-shadow 240ms var(--studio-spring), border-color 180ms ease;
}

.media-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--ej-shadow-lift);
}

.media-card.playing {
  border-width: 2px;
  box-shadow: 4px 4px 0 var(--ej-ink);
}

.media-items.list .media-card {
  flex-direction: row;
  align-items: stretch;
}

.media-thumb {
  position: relative;
  aspect-ratio: 16 / 9;
  display: grid;
  place-items: center;
  background:
    radial-gradient(circle at 80% 18%, color-mix(in srgb, var(--studio-violet) 26%, transparent), transparent 58%),
    linear-gradient(
      145deg,
      color-mix(in srgb, var(--studio-violet) 16%, var(--ej-canvas)),
      var(--ej-canvas)
    );
  border-bottom: 1px solid var(--ej-line);
  color: var(--ej-ink);
  overflow: hidden;
}

.media-thumb.audio {
  background:
    radial-gradient(circle at 80% 18%, color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.45), transparent), transparent 60%),
    linear-gradient(
      145deg,
      color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.35), var(--ej-canvas)),
      var(--ej-canvas)
    );
}

.media-items.list .media-thumb {
  width: 210px;
  flex-shrink: 0;
  aspect-ratio: auto;
  min-height: 120px;
  border-bottom: 0;
  border-right: 1px solid var(--ej-line);
}

.media-card.ready .media-thumb {
  cursor: pointer;
}

.thumb-cover-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.thumb-art {
  width: 58px;
  height: 58px;
  border-radius: 18px;
  display: grid;
  place-items: center;
  background: color-mix(in srgb, var(--ej-surface) 88%, transparent);
  border: 1px solid var(--ej-line);
  color: var(--ej-ink);
}

.thumb-play-overlay {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: #11110f55;
  color: #fffdf7;
  opacity: 0;
  transition: opacity 180ms ease;
}

.media-card.ready .media-thumb:hover .thumb-play-overlay {
  opacity: 1;
}

.status-badge {
  position: absolute;
  top: 10px;
  left: 10px;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  border: 1px solid var(--ej-ink);
  background: var(--ej-surface);
  color: var(--ej-ink);
}

.status-badge.ready {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}

.status-badge.processing {
  background: #ffdb8f;
  color: var(--ej-on-color);
}

.status-badge.queued {
  background: #e5dfff;
  color: var(--ej-on-color);
}

.status-badge.failed {
  background: #ffb3a3;
  color: var(--ej-on-color);
}

.duration-badge,
.hls-badge {
  position: absolute;
  bottom: 10px;
  padding: 3px 8px;
  border-radius: 8px;
  font-size: 11px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  background: #11110fcc;
  color: #f2eee5;
}

.duration-badge {
  right: 10px;
}

.hls-badge {
  left: 10px;
}

.media-body {
  padding: 16px;
  display: grid;
  gap: 8px;
  flex: 1;
  align-content: space-between;
  min-width: 0;
}

.media-title-row strong {
  display: block;
  font-size: 15px;
  font-weight: 750;
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.media-meta {
  margin: 0;
  display: flex;
  flex-wrap: wrap;
  gap: 2px 6px;
  font-size: 12px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.media-error {
  margin: 0;
  padding: 8px 11px;
  border-radius: 10px;
  background: color-mix(in srgb, var(--studio-coral) 13%, var(--ej-surface));
  border: 1px solid color-mix(in srgb, var(--ej-coral-text) 45%, transparent);
  color: var(--ej-ink);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.progress-block {
  display: grid;
  gap: 5px;
}

.progress-block small {
  font-size: 12px;
  color: var(--ej-muted);
}

progress {
  appearance: none;
  -webkit-appearance: none;
  display: block;
  width: 100%;
  height: 7px;
  border: 0;
  border-radius: 999px;
  overflow: hidden;
  background: color-mix(in srgb, var(--ej-ink) 12%, transparent);
}

progress::-webkit-progress-bar {
  background: color-mix(in srgb, var(--ej-ink) 12%, transparent);
  border-radius: 999px;
}

progress::-webkit-progress-value {
  background: var(--ej-ink);
  border-radius: 999px;
  transition: width 240ms ease;
}

progress::-moz-progress-bar {
  background: var(--ej-ink);
  border-radius: 999px;
}

.media-card.processing progress::-webkit-progress-value {
  background: #e2a21b;
}

.media-card.processing progress::-moz-progress-bar {
  background: #e2a21b;
}

.media-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: 6px;
}

.submit-link-btn {
  text-decoration: none;
}

.pub-status-chip {
  flex-shrink: 0;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 650;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-body);
}

.pub-status-chip.published {
  background: color-mix(in srgb, var(--studio-lime) 42%, var(--ej-surface));
  color: var(--ej-ink);
  border-color: color-mix(in srgb, var(--ej-ink) 28%, transparent);
}

.pub-status-chip.pending {
  background: rgba(59, 130, 246, 0.14);
  color: #1d4ed8;
  border-color: rgba(59, 130, 246, 0.28);
}

.pub-status-chip.rejected,
.pub-status-chip.removed {
  background: rgba(239, 68, 68, 0.12);
  color: #b91c1c;
  border-color: rgba(239, 68, 68, 0.28);
}

.media-review-reason {
  margin: 0;
  padding: 6px 10px;
  border-radius: 8px;
  background: rgba(239, 68, 68, 0.08);
  color: #b91c1c;
  font-size: 12px;
  line-height: 1.45;
}

.spin {
  animation: spin 1s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 960px) {
  .overview {
    grid-template-columns: 1fr 1fr;
  }
  .quota-card {
    grid-column: span 2;
  }
  .media-items.grid,
  .skeleton-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 680px) {
  .overview {
    grid-template-columns: 1fr;
  }
  .quota-card {
    grid-column: auto;
  }
  .media-items.grid,
  .skeleton-grid {
    grid-template-columns: 1fr;
  }
  .media-items.list .media-card {
    flex-direction: column;
  }
  .media-items.list .media-thumb {
    width: 100%;
    aspect-ratio: 16 / 9;
    border-right: 0;
    border-bottom: 1px solid var(--ej-line);
  }
  .search-wrap input {
    width: 110px;
  }
  .player-card {
    padding: 14px;
  }
  .close-label {
    display: none;
  }
}
</style>

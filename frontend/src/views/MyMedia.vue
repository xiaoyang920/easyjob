<template>
  <main class="library">
    <RouterLink to="/user-space">← 我的空间</RouterLink>
    <div class="heading">
      <h1>我的媒体</h1>
      <button class="primary" :disabled="busy" @click="pick()">上传文件</button>
      <input ref="picker" hidden type="file" accept="video/*,audio/*" @change="upload" />
    </div>
    <p class="hint">仅自己可见 · 每个文件不超过 512 MiB、2 小时 · 总容量 2 GiB</p>
    <p v-if="error" role="alert">{{ error }} <button @click="load">刷新列表</button></p>
    <section v-if="playing" class="player">
      <div class="heading"><strong>{{ playing.name }}</strong><button @click="playing = null">关闭</button></div>
      <MediaVideo v-if="playing.kind === 'video'" :key="playing.id" :url="url" :hls="playing.hls" @failed="playError" />
      <audio v-else :key="playing.id" controls :src="url + 'stream'" @error="playError" />
    </section>
    <p v-if="!items.length && !error" class="empty">{{ loading ? '正在读取媒体库…' : '还没有媒体，上传一段视频或音频试试。' }}</p>
    <ul>
      <li v-for="item in items" :key="item.id">
        <div class="summary">
          <strong>{{ item.name }}</strong>
          <p>{{ size(item.size) }} · {{ status[item.status] }}<span v-if="item.duration"> · {{ Math.ceil(item.duration) }} 秒</span></p>
          <p v-if="item.error">{{ item.error }}<span v-if="item.retryAt"> · 将于 {{ new Date(item.retryAt * 1000).toLocaleTimeString() }} 重试</span></p>
          <template v-if="item.status === 'processing'">
            <progress :value="item.progress" max="100" aria-label="转码进度" />
            <small>{{ item.progress }}% · 第 {{ item.attempts }} 次处理</small>
          </template>
          <template v-if="item.status === 'uploading'">
            <progress :value="item.received" :max="item.size" />
            <small>{{ Math.floor(100 * item.received / item.size) }}% · 续传时重新选择原文件</small>
          </template>
        </div>
        <div class="actions">
          <button v-if="current === item.id" @click="controller?.abort()">暂停</button>
          <button v-else-if="item.status === 'uploading'" :disabled="busy" @click="pick(item)">继续上传</button>
          <button v-if="item.status === 'ready'" class="primary" @click="play(item)">播放</button>
          <button v-if="item.status !== 'processing'" :disabled="current === item.id" @click="remove(item)">删除</button>
        </div>
      </li>
    </ul>
  </main>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import request from '@/utils/request'
import MediaVideo from '@/components/MediaVideo.vue'

type Item = {
  hls: boolean; attempts: number; progress: number; retryAt: number
  id: string; name: string; size: number; received: number; kind: 'audio' | 'video' | null
  duration: number | null; error: string | null; status: keyof typeof status
}
const status = { uploading: '待续传', queued: '等待处理', processing: '正在转码', ready: '可播放', failed: '处理失败' }
const chunkSize = 4 * 1024 ** 2
const size = (bytes: number) => (bytes / 1024 ** 2).toFixed(2) + ' MiB'
const items = ref<Item[]>([])
const picker = ref<HTMLInputElement>()
const error = ref('')
const busy = ref(false)
const loading = ref(true)
const current = ref('')
const playing = ref<Item | null>(null)
const url = computed(() => '/api/media/' + playing.value?.id + '/content/')
let resume: Item | undefined
let controller: AbortController | undefined
let poll: number
let renew: number
let version = 0
const account = localStorage.getItem('userId')
function checkAccount() {
  if (localStorage.getItem('userId') !== account) throw new Error('登录账号已变化，请重新进入媒体库')
}
function failure(e: unknown) {
  error.value = e instanceof Error ? e.message : '请求失败，请稍后重试'
}
async function load() {
  const generation = ++version
  try {
    checkAccount()
    const result = await request.get<Item[]>('/media')
    if (generation === version) {
      items.value = result.data
      error.value = ''
    }
  } catch (e) { failure(e) }
  finally { loading.value = false }
}
function pick(item?: Item) {
  resume = item
  picker.value?.click()
}
async function upload() {
  const file = picker.value?.files?.[0]
  if (!file || busy.value) return
  picker.value!.value = ''
  busy.value = true
  error.value = ''
  version++
  controller = new AbortController()
  const signal = controller.signal
  try {
    checkAccount()
    if (!crypto.subtle) throw new Error('请使用 HTTPS 或本机地址上传，以便校验文件')
    if (!file.size || file.size > 512 * 1024 ** 2 || file.name.length > 180) throw new Error('请检查文件大小和文件名长度')
    if (resume && (resume.name !== file.name || resume.size !== file.size)) throw new Error('请选择原文件续传')
    const item = resume
      ? (await request.get<Item & {hashes: string[]}>('/media/' + resume.id)).data
      : { ...(await request.post<Item>('/media', { name: file.name, size: file.size })).data, hashes: [] as string[] }
    current.value = item.id
    items.value = [item, ...items.value.filter(i => i.id !== item.id)]
    for (let offset = 0; offset < file.size; offset += chunkSize) {
      signal.throwIfAborted()
      const data = await file.slice(offset, offset + chunkSize).arrayBuffer()
      const hash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)),
        b => b.toString(16).padStart(2, '0')).join('')
      if (offset < item.received) {
        if (hash !== item.hashes[offset / chunkSize]) throw new Error('已上传部分与所选文件不同，请重新选择')
        continue
      }
      checkAccount()
      const result = await request.put<Item>('/media/' + item.id + '/chunk', data, {
        params: { offset }, signal, timeout: 90000,
        headers: { 'Content-Type': 'application/octet-stream', 'X-Chunk-SHA256': hash }
      })
      const row = items.value.find(i => i.id === item.id)
      if (row) Object.assign(row, result.data)
    }
  } catch (e) { if (!signal.aborted) failure(e) }
  finally {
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
  } catch (e) { failure(e) }
}
function playError() {
  error.value = '无法播放，请重新点击播放或检查浏览器格式支持'
  playing.value = null
}
async function remove(item: Item) {
  if (!window.confirm('永久删除「' + item.name + '」？')) return
  try {
    checkAccount()
    if (playing.value?.id === item.id) playing.value = null
    await request.delete('/media/' + item.id)
    await load()
  } catch (e) { failure(e) }
}
onMounted(() => {
  void load()
  poll = window.setInterval(() => {
    if (!busy.value && items.value.some(i => ['queued', 'processing'].includes(i.status))) void load()
  }, 3000)
  renew = window.setInterval(() => { if (playing.value) void play(playing.value) }, 20 * 60 * 1000)
})
onUnmounted(() => {
  window.clearInterval(poll)
  window.clearInterval(renew)
  controller?.abort()
})
</script>

<style scoped>
.library { max-width: 1000px; min-height: 100vh; margin: auto; padding: 116px 22px 60px; color: var(--ej-ink); }
.heading, li, .actions { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
h1 { margin: 22px 0 8px; font-size: clamp(32px, 6vw, 54px); }
.hint, a, .summary p, small { color: var(--ej-muted); font-size: 14px; }
.summary { flex: 1 1 260px; min-width: 0; }
strong { overflow-wrap: anywhere; }
ul { display: grid; gap: 14px; padding: 0; }
li, .empty, .player { background: var(--ej-surface); border: 1px solid var(--ej-ink); border-radius: 20px; padding: 22px; box-shadow: var(--ej-shadow); }
.empty { text-align: center; padding: 72px 20px; }
button { border: 1px solid var(--ej-ink); border-radius: 40px; background: var(--ej-surface); color: inherit; padding: 10px 18px; cursor: pointer; }
button:disabled { opacity: .5; cursor: wait; }
.primary { background: var(--studio-lime); color: var(--ej-on-color, #161616); }
button:hover { box-shadow: var(--ej-shadow); }
audio, progress { display: block; width: 100%; max-height: 56vh; margin-top: 14px; }

</style>

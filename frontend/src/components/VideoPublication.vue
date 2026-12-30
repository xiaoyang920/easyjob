<template>
  <button class="publish" type="button" @click="open">
    {{ isPublished ? '已公开 · 管理' : isPending ? '待审 · 管理' : '发布视频' }}
  </button>
  <Teleport to="body">
    <dialog
      ref="dialog"
      :aria-labelledby="'video-publish-' + item.id"
      @cancel="busy && $event.preventDefault()"
      @close="cleanup"
    >
      <form @submit.prevent="save(false)">
        <h2 :id="'video-publish-' + item.id">
          {{ isPublished ? '管理公开视频' : isPending ? '管理待审视频' : '发布到视频频道' }}
        </h2>
        <p class="hint">
          快捷提交将直接送审。如需保存草稿、设置标签或边传边编辑，请前往
          <RouterLink :to="'/submit-video/' + item.id" class="inline-submit-link" @click="dialog?.close()">
            视频投稿页 ↗
          </RouterLink>
        </p>

        <!-- 视频封面设置区（支持上传自定义图 + 视频截帧挑选） -->
        <div class="cover-section">
          <div class="cover-head">
            <span class="field-label">视频封面</span>
            <div class="cover-actions">
              <button
                type="button"
                class="mini-btn"
                :disabled="busy || coverSaving || coverLocked"
                @click="coverInput?.click()"
              >
                <ImagePlus :size="13" />
                <span>上传封面</span>
              </button>
              <button
                type="button"
                class="mini-btn"
                :disabled="busy || coverSaving || coverLocked"
                @click="toggleFramePicker"
              >
                <Film :size="13" />
                <span>{{ showFramePicker ? '收起截帧' : '从视频截帧' }}</span>
              </button>
              <button
                v-if="pendingBlob && !coverLocked"
                type="button"
                class="mini-btn accent"
                :disabled="busy || coverSaving"
                @click="uploadPendingCoverOnly"
              >
                {{ coverSaving ? '保存中…' : '仅保存封面' }}
              </button>
            </div>
            <input
              ref="coverInput"
              hidden
              type="file"
              accept="image/jpeg,image/png,image/webp"
              @change="onCoverFileSelected"
            />
          </div>
          <p v-if="coverLocked" class="cover-lock-hint">
            待审核或已公开视频更换封面需先撤回。
          </p>

          <div class="cover-preview-box">
            <img
              v-if="displayCoverUrl && !coverLoadFailed"
              :src="displayCoverUrl"
              alt="视频封面预览"
              class="cover-preview-img"
              @error="coverLoadFailed = true"
            />
            <div v-else class="cover-preview-placeholder">
              <Film :size="22" />
              <span>{{ coverLoadFailed ? '暂无封面预览，可上传图片或从视频截帧' : '正在加载封面…' }}</span>
            </div>
            <span v-if="pendingBlob" class="cover-pending-pill">待保存新封面</span>
          </div>

          <!-- 视频截帧选择器 -->
          <div v-if="showFramePicker" class="frame-picker">
            <div class="frame-video-wrap">
              <video
                ref="frameVideo"
                :src="frameVideoSrc"
                muted
                playsinline
                preload="auto"
                crossorigin="use-credentials"
                @loadedmetadata="onFrameVideoReady"
                @error="frameError = '暂时无法加载视频画面，可直接上传本地图片'"
              />
            </div>
            <p v-if="frameError" class="frame-err">{{ frameError }}</p>
            <template v-else-if="frameDuration > 0">
              <div class="frame-scrubber">
                <input
                  v-model.number="frameTime"
                  type="range"
                  min="0"
                  :max="frameDuration"
                  step="0.1"
                  aria-label="选择截帧时间点"
                  @input="seekFrameVideo"
                />
                <span class="frame-time">{{ runtime(frameTime) }} / {{ runtime(frameDuration) }}</span>
              </div>
              <div class="frame-foot">
                <div class="frame-presets">
                  <button
                    v-for="pct in [0.1, 0.3, 0.55, 0.8]"
                    :key="pct"
                    type="button"
                    class="preset-chip"
                    @click="jumpFrameRatio(pct)"
                  >
                    {{ Math.round(pct * 100) }}%
                  </button>
                </div>
                <button type="button" class="mini-btn accent" @click="captureCurrentFrame">
                  截取此画面
                </button>
              </div>
            </template>
            <p v-else class="frame-loading">正在加载视频帧…</p>
          </div>
        </div>

        <label>
          标题
          <input required maxlength="100" v-model="title" placeholder="填写视频标题" />
        </label>
        <label>
          分类
          <select v-model="topic">
            <option v-for="t in topics" :key="t">{{ t }}</option>
          </select>
        </label>
        <label>
          简介
          <textarea
            rows="3"
            maxlength="600"
            v-model="summary"
            placeholder="介绍一下这段视频（选填）"
          />
        </label>
        <p v-if="error" role="alert">{{ error }}</p>
        <footer>
          <button
            v-if="isPublished || isPending"
            type="button"
            class="withdraw"
            :disabled="busy || coverSaving"
            @click="save(true)"
          >
            {{ isPending ? '撤回审核' : '撤回发布' }}
          </button>
          <button type="button" :disabled="busy || coverSaving" @click="dialog?.close()">取消</button>
          <button class="confirm" :disabled="busy || coverSaving || !title.trim()">
            {{ isPublished ? '保存修改' : isPending ? '更新送审' : '确认公开' }}
          </button>
        </footer>
      </form>
    </dialog>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Film, ImagePlus } from '@lucide/vue'
import request from '@/utils/request'
import {
  contentUrl,
  createSerialQueue,
  drawCropped16x9,
  extractApiError,
  MAX_COVER_BYTES,
  runtime,
  topics,
  type VideoSubmission,
} from '@/utils/videoChannel'

const props = defineProps<{
  item: {
    id: string
    editVersion?: number
    publishedAt?: number | null
    publicationStatus?: string | null
    videoTitle?: string | null
    videoTopic?: string | null
    videoSummary?: string | null
  }
}>()

const emit = defineEmits<{ changed: [] }>()

const dialog = ref<HTMLDialogElement>()
const coverInput = ref<HTMLInputElement>()
const frameVideo = ref<HTMLVideoElement>()

const title = ref('')
const topic = ref('')
const summary = ref('')
const error = ref('')
const busy = ref(false)
const editVersion = ref(0)
const enqueueWrite = createSerialQueue()

// 封面状态
const coverSaving = ref(false)
const coverVersion = ref(Date.now())
const coverLoadFailed = ref(false)
const pendingBlob = ref<Blob | null>(null)
const pendingContentType = ref('image/jpeg')
const pendingPreviewUrl = ref('')

// 视频截帧状态
const showFramePicker = ref(false)
const frameVideoSrc = ref('')
const frameDuration = ref(0)
const frameTime = ref(0)
const frameError = ref('')
const authorizedForPreview = ref(false)

const isPublished = computed(
  () => Boolean(props.item.publishedAt) || props.item.publicationStatus === 'published',
)
const isPending = computed(() => !isPublished.value && props.item.publicationStatus === 'pending')
const coverLocked = computed(() => isPublished.value || isPending.value)

const displayCoverUrl = computed(() => {
  if (pendingPreviewUrl.value) return pendingPreviewUrl.value
  if (!isPublished.value && !authorizedForPreview.value) return ''
  return `${contentUrl(props.item.id)}cover?v=${coverVersion.value}`
})

function revokePreview() {
  if (pendingPreviewUrl.value) {
    URL.revokeObjectURL(pendingPreviewUrl.value)
    pendingPreviewUrl.value = ''
  }
  pendingBlob.value = null
}

function cleanup() {
  revokePreview()
  showFramePicker.value = false
  frameVideoSrc.value = ''
  frameDuration.value = 0
  frameTime.value = 0
  frameError.value = ''
}

async function ensureMediaTicket() {
  if (isPublished.value || authorizedForPreview.value) return
  try {
    await request.post('/media/' + props.item.id + '/play')
    authorizedForPreview.value = true
    coverLoadFailed.value = false
  } catch {
    // Ticket optional when private preview isn't available in tests.
  }
}

async function syncEditVersion() {
  try {
    const res = await request.get<VideoSubmission>('/media/submissions/' + props.item.id)
    if (typeof res.data?.editVersion === 'number') {
      editVersion.value = res.data.editVersion
      coverVersion.value = res.data.editVersion
    }
  } catch {
    // 兼容未提供 submissions 接口的测试桩
  }
}

function open() {
  title.value = props.item.videoTitle || ''
  topic.value = props.item.videoTopic || '其他'
  summary.value = props.item.videoSummary || ''
  editVersion.value = typeof props.item.editVersion === 'number' ? props.item.editVersion : 0
  error.value = ''
  coverLoadFailed.value = false
  coverVersion.value = editVersion.value || Date.now()
  revokePreview()
  showFramePicker.value = false
  frameError.value = ''
  dialog.value?.showModal()
  void ensureMediaTicket()
  void enqueueWrite(() => syncEditVersion())
}

async function onCoverFileSelected(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  error.value = ''
  if ((file.type === 'image/jpeg' || file.type === 'image/png') && file.size <= MAX_COVER_BYTES) {
    setPendingBlob(file, file.type)
    return
  }
  if (file.size > 15 * 1024 * 1024) {
    error.value = '所选图片过大，请选择 5 MiB 以内的 JPG/PNG 图片。'
    return
  }
  try {
    const objectUrl = URL.createObjectURL(file)
    try {
      const img = await new Promise<HTMLImageElement>((resolve, reject) => {
        const el = new Image()
        el.onload = () => resolve(el)
        el.onerror = () => reject(new Error('无法解析所选图片'))
        el.src = objectUrl
      })
      const blob = await drawCropped16x9(img, img.naturalWidth, img.naturalHeight)
      if (blob.size > MAX_COVER_BYTES) {
        error.value = '生成的封面超过 5 MiB 上限，请更换图片。'
        return
      }
      setPendingBlob(blob, 'image/jpeg')
    } finally {
      URL.revokeObjectURL(objectUrl)
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : '图片处理失败，请重试。'
  }
}

function setPendingBlob(blob: Blob, contentType = 'image/jpeg') {
  revokePreview()
  pendingBlob.value = blob
  pendingContentType.value = contentType
  pendingPreviewUrl.value = URL.createObjectURL(blob)
  coverLoadFailed.value = false
}

async function toggleFramePicker() {
  showFramePicker.value = !showFramePicker.value
  if (!showFramePicker.value) {
    frameVideoSrc.value = ''
    frameDuration.value = 0
    return
  }
  frameError.value = ''
  frameDuration.value = 0
  await ensureMediaTicket()
  frameVideoSrc.value = `${contentUrl(props.item.id)}stream`
}

function onFrameVideoReady() {
  const v = frameVideo.value
  if (!v || !Number.isFinite(v.duration) || v.duration <= 0) return
  frameDuration.value = v.duration
  const initial = v.duration > 2 ? Math.min(1.5, v.duration * 0.15) : 0
  frameTime.value = Number(initial.toFixed(1))
  v.currentTime = frameTime.value
}

function seekFrameVideo() {
  const v = frameVideo.value
  if (v && Number.isFinite(frameTime.value)) {
    v.currentTime = frameTime.value
  }
}

function jumpFrameRatio(ratio: number) {
  if (!frameDuration.value) return
  frameTime.value = Number((frameDuration.value * ratio).toFixed(1))
  seekFrameVideo()
}

async function captureCurrentFrame() {
  const v = frameVideo.value
  if (!v || !v.videoWidth || !v.videoHeight) {
    frameError.value = '画面尚未就绪，请稍等片刻或拖动进度条后重试'
    return
  }
  error.value = ''
  try {
    const blob = await drawCropped16x9(v, v.videoWidth, v.videoHeight)
    setPendingBlob(blob)
    showFramePicker.value = false
    frameVideoSrc.value = ''
    ElMessage.success('已截取当前画面，点击「仅保存封面」或下方确认按钮即可生效')
  } catch {
    frameError.value = '截取画面失败，请尝试上传本地图片'
  }
}

async function pushCoverToServer() {
  if (!pendingBlob.value) return
  const res = await request.put<VideoSubmission | boolean>('/media/' + props.item.id + '/cover', pendingBlob.value, {
    params: { editVersion: editVersion.value },
    headers: { 'Content-Type': pendingContentType.value },
  })
  if (res.data && typeof res.data === 'object' && typeof res.data.editVersion === 'number') {
    editVersion.value = res.data.editVersion
    coverVersion.value = res.data.editVersion
  } else {
    coverVersion.value = Date.now()
  }
  coverLoadFailed.value = false
  revokePreview()
}

async function uploadPendingCoverOnly() {
  if (!pendingBlob.value || coverSaving.value) return
  coverSaving.value = true
  error.value = ''
  try {
    await enqueueWrite(async () => {
      await pushCoverToServer()
    })
    ElMessage.success('视频封面已更新')
    emit('changed')
  } catch (e) {
    const info = extractApiError(e, '封面上传失败，待审或公开中的视频请先撤回后再更换封面。')
    if (info.status === 409) {
      await syncEditVersion()
      error.value = '稿件版本已变更，已刷新版本号，请确认后再重试更换封面。'
    } else {
      error.value = info.message
    }
  } finally {
    coverSaving.value = false
  }
}

async function save(withdraw: boolean) {
  if (busy.value) return
  const path = '/media/' + props.item.id + '/publication'
  busy.value = true
  error.value = ''
  try {
    await enqueueWrite(async () => {
      if (withdraw) {
        await request.delete(path)
      } else {
        if (pendingBlob.value) {
          await pushCoverToServer()
        }
        await request.put(path, {
          title: title.value.trim(),
          topic: topic.value,
          summary: summary.value.trim(),
        })
      }
    })
    dialog.value?.close()
    ElMessage.success(withdraw ? '已撤回，仅自己可见' : '视频已提交审核')
    emit('changed')
  } catch (e) {
    const info = extractApiError(e, '操作失败，请刷新媒体列表后重试。')
    if (info.status === 409) {
      await syncEditVersion()
      error.value = info.message || '该视频存在未提交草稿或版本已变化，请前往视频投稿页继续编辑。'
    } else {
      error.value = info.message
    }
  } finally {
    busy.value = false
  }
}

onBeforeUnmount(cleanup)
</script>

<style scoped>
dialog {
  margin: auto;
  padding: 24px;
  box-sizing: border-box;
  width: min(520px, 94vw);
  max-height: 90dvh;
  overflow-y: auto;
  color: var(--ej-ink);
  background: var(--ej-surface);
  border-radius: 18px;
  border: 1px solid var(--ej-line);
  box-shadow: 0 24px 60px rgba(0, 0, 0, 0.22);
}
dialog::backdrop {
  background: rgba(0, 0, 0, 0.48);
  backdrop-filter: blur(4px);
}
h2 {
  margin: 0;
  font-size: 19px;
  font-weight: 750;
}
.hint {
  color: var(--ej-muted);
  font-size: 13px;
  line-height: 1.65;
  margin: 10px 0 14px;
}
.inline-submit-link {
  color: var(--ej-accent);
  font-weight: 650;
  text-decoration: none;
}
.inline-submit-link:hover {
  text-decoration: underline;
}
.cover-section {
  display: grid;
  gap: 10px;
  margin-bottom: 14px;
}
.cover-lock-hint {
  margin: 0;
  font-size: 12px;
  color: var(--ej-muted);
}
.cover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.field-label {
  font-size: 13.5px;
  font-weight: 650;
}
.cover-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}
.mini-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 11px;
  border-radius: 8px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}
.mini-btn:hover:not(:disabled) {
  border-color: var(--ej-ink);
}
.mini-btn.accent {
  background: var(--studio-lime);
  border-color: var(--ej-accent);
  color: var(--ej-on-color);
}
.cover-preview-box {
  position: relative;
  aspect-ratio: 16 / 9;
  width: 100%;
  border-radius: 10px;
  overflow: hidden;
  border: 1px solid var(--ej-line);
  background: #141416;
  display: grid;
  place-items: center;
}
.cover-preview-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
.cover-preview-placeholder {
  display: grid;
  justify-items: center;
  gap: 6px;
  color: #a1a1aa;
  font-size: 12px;
  padding: 16px;
  text-align: center;
}
.cover-pending-pill {
  position: absolute;
  top: 8px;
  left: 8px;
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font-size: 11px;
  font-weight: 750;
}
.frame-picker {
  padding: 10px;
  border-radius: 10px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  display: grid;
  gap: 8px;
}
.frame-video-wrap {
  aspect-ratio: 16 / 9;
  border-radius: 8px;
  overflow: hidden;
  background: #000;
}
.frame-video-wrap video {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}
.frame-scrubber {
  display: flex;
  align-items: center;
  gap: 10px;
}
.frame-scrubber input[type='range'] {
  flex: 1;
  padding: 0;
  border: 0;
  background: transparent;
}
.frame-time {
  font-size: 11.5px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.frame-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.frame-presets {
  display: flex;
  gap: 6px;
}
.preset-chip {
  padding: 3px 8px;
  border-radius: 6px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 11px;
  cursor: pointer;
}
.frame-loading,
.frame-err {
  margin: 0;
  font-size: 12px;
  color: var(--ej-muted);
}
.frame-err {
  color: var(--ej-danger, #c33);
}
label {
  display: grid;
  gap: 6px;
  font-size: 13.5px;
  font-weight: 600;
  margin: 12px 0;
}
button,
input,
textarea,
select {
  font: inherit;
  color: var(--ej-ink);
  background: var(--ej-surface);
  border-radius: 8px;
  padding: 8px 11px;
  border: 1px solid var(--ej-line);
  min-width: 0;
}
button {
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
}
button:disabled {
  opacity: 0.55;
  cursor: default;
}
footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 16px;
}
.confirm,
.publish:hover {
  background: var(--studio-lime);
  border-color: var(--ej-accent);
  color: var(--ej-on-color);
}
.withdraw,
[role='alert'] {
  color: var(--ej-danger, #c33);
  margin-right: auto;
  font-size: 13px;
}
</style>

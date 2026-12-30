<template>
  <section class="creation-review-panel">
    <div class="review-toolbar">
      <p>统一审核文章版本与视频投稿。视频审核仅读取送审快照，按实际预览的 reviewVersion 提交决定。</p>
      <div class="toolbar-controls">
        <div class="type-pills" role="group" aria-label="按内容类型筛选">
          <button
            v-for="tab in typeTabs"
            :key="tab.value"
            type="button"
            :class="{ active: typeFilter === tab.value }"
            :aria-pressed="typeFilter === tab.value"
            @click="changeType(tab.value)"
          >
            {{ tab.label }}
          </button>
        </div>

        <AppSelect v-model.number="stateFilter" aria-label="审核状态" @change="changeState">
          <AppSelectOption :value="1">待审核</AppSelectOption>
          <AppSelectOption :value="2">已通过</AppSelectOption>
          <AppSelectOption :value="3">已驳回 / 已下架</AppSelectOption>
          <AppSelectOption :value="4">已撤回</AppSelectOption>
        </AppSelect>

        <button type="button" @click="load">刷新</button>
      </div>
    </div>

    <ContentState v-if="loading" kind="loading" title="正在加载审核队列" />
    <ContentState v-else-if="error" kind="error" title="审核队列加载失败" :description="error" @retry="load" />
    <ContentState v-else-if="!rows.length" kind="empty" title="暂无审核记录" />

    <div v-else class="review-table-wrap">
      <table>
        <thead>
          <tr>
            <th>类型</th>
            <th>标题 / 审核意见</th>
            <th>作者</th>
            <th>状态与版本</th>
            <th>送审时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="creationRecordKey(row)">
            <td>
              <span class="type-tag" :class="row.type">{{ row.type === 'video' ? '视频' : '文章' }}</span>
            </td>
            <td class="title-col">
              <strong>{{ row.title || (row.type === 'video' ? '未命名视频' : '无标题文章') }}</strong>
              <small v-if="row.reviewReason" class="reason-line">
                {{ row.type === 'video' ? reviewReasonLabel(row.publicationStatus) : '审核意见' }}：{{ row.reviewReason }}
              </small>
            </td>
            <td>
              <span>{{ row.authorName || row.authorId }}</span>
              <small class="id-sub">{{ row.authorId }}</small>
            </td>
            <td>
              <div class="status-stack">
                <span class="status-pill" :class="`state-${row.state}`">{{ creationStateLabel(row.state) }}</span>
                <span v-if="row.type === 'video' && row.publicationStatus" class="pub-pill" :class="row.publicationStatus">
                  {{ publicationStatusLabel(row.publicationStatus) }}
                </span>
                <span v-if="row.type === 'video' && row.reviewVersion" class="ver-sub">
                  审核版 v{{ row.reviewVersion }}
                </span>
                <span v-else-if="row.type === 'article' && row.version" class="ver-sub">
                  V{{ row.version }}
                </span>
              </div>
            </td>
            <td class="time-col">{{ dateTimeLabel(row.submittedAt) || '—' }}</td>
            <td>
              <button type="button" :disabled="detailLoading" @click="openRow(row)">
                {{ rowActionLabel(row) }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="review-pagination">
      <span>共 {{ total }} 条</span>
      <button type="button" :disabled="loading || page <= 1" @click="turnPage(-1)">上一页</button>
      <span>{{ page }} / {{ Math.max(1, pages) }}</span>
      <button type="button" :disabled="loading || page >= pages" @click="turnPage(1)">下一页</button>
    </div>

    <!-- Article Review Modal -->
    <el-dialog
      v-model="articleDialogVisible"
      title="文章版本审核"
      width="min(1200px, 94vw)"
      :close-on-click-modal="false"
      destroy-on-close
      append-to-body
      class="ej-dialog"
    >
      <ContentState v-if="detailLoading" kind="loading" title="正在加载文章完整版本" />
      <template v-else-if="articleDetail">
        <div class="review-version-note">
          V{{ articleDetail.version }} · {{ articleStateLabel(articleDetail.state) }} · 内容校验
          {{ articleDetail.contentHash?.slice(0, 12) }}
          <p v-if="!articleDetail.hasPublishedVersion">首次发布，审核通过前社区无法阅读。</p>
          <p v-else>左侧为提交时的公开基准版本，右侧为本次提交。审核通过后替换正文，保留文章 ID、发布时间和互动数据。</p>
        </div>
        <div class="review-comparison">
          <section v-if="articleDetail.publicPayload">
            <h3>公开基准版</h3>
            <ReviewContent :payload="articleDetail.publicPayload" />
          </section>
          <section>
            <h3>提交版 V{{ articleDetail.version }}</h3>
            <ReviewContent :payload="articleDetail.payload" />
          </section>
        </div>
        <p v-if="articleDetail.reason" class="review-reason">审核意见：{{ articleDetail.reason }}</p>
        <div v-if="articleDetail.state === 1" class="review-decision">
          <label>
            审核意见（驳回时必填）
            <textarea
              v-model="articleReason"
              maxlength="1000"
              rows="3"
              placeholder="说明需要修改的地方，作者可以看到这条意见"
            />
          </label>
          <div class="decision-buttons">
            <button type="button" :disabled="busy" @click="decideArticle('reject')">驳回</button>
            <button type="button" class="approve" :disabled="busy" @click="decideArticle('approve')">通过审核</button>
          </div>
        </div>
        <details v-if="articleDetail.logs?.length" class="review-audit">
          <summary>审核轨迹</summary>
          <p v-for="log in articleDetail.logs" :key="log.id">
            {{ formatIsoTime(log.createdAt) }} · {{ articleActionLabel(log.action) }} · {{ log.reason || '—' }}
          </p>
        </details>
      </template>
    </el-dialog>

    <!-- Video Review Modal -->
    <el-dialog
      v-model="videoDialogVisible"
      :title="videoDialogTitle"
      width="min(980px, 94vw)"
      :close-on-click-modal="false"
      destroy-on-close
      append-to-body
      class="ej-dialog"
      @closed="resetVideoModal"
    >
      <ContentState v-if="detailLoading" kind="loading" title="正在加载视频审核详情" />

      <!-- Withdrawn summary-only record -->
      <div v-else-if="withdrawnRow" class="video-review-body">
        <div class="video-notice info">
          该视频稿件已被作者撤回，统一列表仅提供摘要查看，无法继续审核。
        </div>
        <div class="video-meta-grid">
          <div><span>标题</span><strong>{{ withdrawnRow.title || '未命名视频' }}</strong></div>
          <div><span>作者</span><strong>{{ withdrawnRow.authorName || withdrawnRow.authorId }} ({{ withdrawnRow.authorId }})</strong></div>
          <div><span>发布状态</span><strong>{{ publicationStatusLabel(withdrawnRow.publicationStatus) }}</strong></div>
          <div><span>最后更新</span><strong>{{ dateTimeLabel(withdrawnRow.updatedAt) || '—' }}</strong></div>
          <div v-if="withdrawnRow.submittedAt"><span>曾送审于</span><strong>{{ dateTimeLabel(withdrawnRow.submittedAt) }}</strong></div>
        </div>
        <div v-if="withdrawnRow.summary" class="video-summary-box">
          <h4>简介</h4>
          <p>{{ withdrawnRow.summary }}</p>
        </div>
      </div>

      <!-- Active / Historical Video Review Snapshot -->
      <div v-else-if="videoDetail" class="video-review-body">
        <div v-if="videoConflictNotice" class="video-notice warn" role="alert">
          {{ videoConflictNotice }}
        </div>

        <div class="video-head-meta">
          <span class="pub-pill" :class="videoDetail.publicationStatus">
            {{ publicationStatusLabel(videoDetail.publicationStatus) }}
          </span>
          <span class="meta-chip">审核版本 v{{ previewedVersion }}</span>
          <span class="meta-chip">分类：{{ videoDetail.topic || '未选择' }}</span>
          <span class="meta-chip">时长：{{ runtime(videoDetail.duration) }}</span>
          <span v-if="videoDetail.hls" class="meta-chip">HLS 多码率</span>
          <span v-if="videoDetail.submittedAt" class="meta-chip">送审：{{ dateTimeLabel(videoDetail.submittedAt) }}</span>
          <span v-if="videoDetail.reviewedAt" class="meta-chip">审核：{{ dateTimeLabel(videoDetail.reviewedAt) }}</span>
        </div>

        <!-- Video Preview Stage (for pending or approved) -->
        <div v-if="videoDetail.reviewStatus === 'pending' || videoDetail.reviewStatus === 'approved'" class="video-preview-stage">
          <div v-if="videoDetail.reviewStatus === 'pending' && videoPreviewLoading" class="preview-state">
            正在申请待审视频预览授权（version={{ previewedVersion }}）…
          </div>
          <div v-else-if="videoPreviewError" class="preview-state error" role="alert">
            <p>{{ videoPreviewError }}</p>
            <button type="button" @click="authorizeVideoPreview(videoDetail.id, previewedVersion)">
              重新获取预览授权
            </button>
          </div>
          <template v-else-if="videoDetail.reviewStatus === 'approved' || videoPreviewReady">
            <MediaVideo
              :key="`${videoDetail.id}-v${previewedVersion}-${previewSeq}`"
              :url="contentUrl(videoDetail.id)"
              :hls="Boolean(videoDetail.hls)"
              @failed="onVideoPlayFailed"
            />
            <div class="cover-preview-strip">
              <span>当前封面：</span>
              <img
                :src="coverContentUrl(videoDetail.id, 'r' + previewedVersion)"
                alt="视频审核封面"
                class="review-cover-thumb"
              />
            </div>
          </template>
        </div>

        <!-- Metadata snapshot -->
        <div class="video-meta-card">
          <h3>{{ videoDetail.title }}</h3>
          <p class="video-author-line">
            作者：{{ videoAuthorDisplay }}（ID: {{ videoDetail.authorId }}）
            <template v-if="videoDetail.reviewerId"> · 审核人 ID：{{ videoDetail.reviewerId }}</template>
          </p>
          <div v-if="videoDetail.tags?.length" class="video-tags-row">
            <span v-for="tag in videoDetail.tags" :key="tag" class="tag-pill">#{{ tag }}</span>
          </div>
          <p class="video-desc">{{ videoDetail.summary || '作者未填写视频简介。' }}</p>
        </div>

        <!-- Existing review / removal reason -->
        <div v-if="videoDetail.reviewReason" class="video-reason-box">
          <strong>{{ reviewReasonLabel(videoDetail.publicationStatus) }}：</strong>
          <span>{{ videoDetail.reviewReason }}</span>
        </div>

        <!-- Decision Controls -->
        <div
          v-if="videoDetail.reviewStatus === 'pending' || videoDetail.reviewStatus === 'approved'"
          class="review-decision"
        >
          <label>
            {{
              videoDetail.reviewStatus === 'pending'
                ? '审核意见（驳回时必填，最多 300 字）'
                : '下架原因（下架时必填，最多 300 字）'
            }}
            <textarea
              v-model="videoReason"
              maxlength="300"
              rows="3"
              :disabled="busy"
              :placeholder="
                videoDetail.reviewStatus === 'pending'
                  ? '驳回时请明确说明原因，作者修改后可重新送审'
                  : '请说明下架原因，作者将在稿件列表与编辑页看到此说明'
              "
            />
            <small class="char-counter">{{ videoReason.length }} / 300</small>
          </label>
          <div class="decision-buttons">
            <template v-if="videoDetail.reviewStatus === 'pending'">
              <button type="button" class="reject-btn" :disabled="busy" @click="decideVideo('reject')">
                驳回投稿
              </button>
              <button type="button" class="approve" :disabled="busy" @click="decideVideo('approve')">
                通过审核
              </button>
            </template>
            <template v-else-if="videoDetail.reviewStatus === 'approved'">
              <button type="button" class="reject-btn" :disabled="busy" @click="decideVideo('remove')">
                下架公开视频
              </button>
            </template>
          </div>
        </div>
      </div>
    </el-dialog>
  </section>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, onMounted, onUnmounted, ref } from 'vue'
import ContentState from '@/components/ContentState.vue'
import MediaVideo from '@/components/MediaVideo.vue'
import request from '@/utils/request'
import { safeHtml } from '@/utils/safeHtml'
import { latestRequest } from '@/utils/latestRequest'
import { confirmAction, errorMessage, notify } from '@/utils/feedback'
import {
  contentUrl,
  coverContentUrl,
  creationRecordKey,
  creationStateLabel,
  dateTimeLabel,
  extractApiError,
  publicationStatusLabel,
  reviewReasonLabel,
  runtime,
  type CreationPage,
  type CreationRecord,
  type VideoReviewDetail,
} from '@/utils/videoChannel'

const emit = defineEmits<{ changed: [] }>()

const ReviewContent = defineComponent({
  props: ['payload'],
  setup(p) {
    return () =>
      h('div', { class: 'review-content' }, [
        h('h2', p.payload.title),
        h('p', p.payload.summary || ''),
        h(
          'p',
          { class: 'review-content-meta' },
          `分类 ${p.payload.categoryName || '未选择'} · ${p.payload.isOriginal ? '原创' : '转载'} · ${(p.payload.tagNames || []).join(' / ')}`,
        ),
        p.payload.coverImage ? h('img', { src: p.payload.coverImage, alt: '版本封面' }) : null,
        p.payload.contentType === 2
          ? h('pre', p.payload.content)
          : h('div', { innerHTML: safeHtml(p.payload.content) }),
      ])
  },
})

const typeTabs = [
  { value: 'all' as const, label: '全部' },
  { value: 'article' as const, label: '文章' },
  { value: 'video' as const, label: '视频' },
]

const typeFilter = ref<'all' | 'article' | 'video'>('all')
const stateFilter = ref<1 | 2 | 3 | 4>(1)
const page = ref(1)
const pages = ref(0)
const total = ref(0)
const rows = ref<CreationRecord[]>([])
const loading = ref(false)
const error = ref('')

const detailLoading = ref(false)
const busy = ref(false)

// Article modal state
const articleDialogVisible = ref(false)
const articleDetail = ref<any>()
const articleReason = ref('')

// Video modal state
const videoDialogVisible = ref(false)
const videoDetail = ref<VideoReviewDetail | null>(null)
const withdrawnRow = ref<CreationRecord | null>(null)
const activeVideoAuthorName = ref('')
const previewedVersion = ref(0)
const videoPreviewLoading = ref(false)
const videoPreviewReady = ref(false)
const videoPreviewError = ref('')
const previewSeq = ref(0)
const videoReason = ref('')
const videoConflictNotice = ref('')

const listGate = latestRequest()
const detailGate = latestRequest()

const videoAuthorDisplay = computed(
  () => activeVideoAuthorName.value || videoDetail.value?.authorId || '',
)

const videoDialogTitle = computed(() => {
  if (withdrawnRow.value) return '视频稿件摘要（已撤回）'
  if (videoDetail.value?.reviewStatus === 'pending') return '视频投稿审核'
  if (videoDetail.value?.reviewStatus === 'approved') return '已公开视频管理'
  return '视频审核记录'
})

const formatIsoTime = (value: string) => (value ? value.replace('T', ' ').slice(0, 16) : '—')
const articleStateLabel = (value: number) =>
  ({ 0: '草稿', 1: '待审核', 2: '已通过', 3: '已驳回', 4: '已撤回', 5: '已替换' }[value] || '未知')
const articleActionLabel = (value: string) =>
  ({ submit: '提交', withdraw: '撤回', approve: '通过', reject: '驳回', discard: '丢弃修改' }[value] || value)

function rowActionLabel(row: CreationRecord): string {
  if (row.state === 1) return '查看并审核'
  if (row.type === 'video' && row.state === 2) return '查看 / 下架'
  return '查看记录'
}

function changeType(next: 'all' | 'article' | 'video') {
  if (typeFilter.value === next && !error.value) return
  typeFilter.value = next
  page.value = 1
  void load()
}

function changeState() {
  page.value = 1
  void load()
}

function turnPage(delta: number) {
  page.value += delta
  void load()
}

async function load() {
  const run = listGate.begin()
  loading.value = true
  error.value = ''
  try {
    const result = await request.get<CreationPage>('/admin/creations', {
      params: {
        type: typeFilter.value,
        state: stateFilter.value,
        page: page.value,
        size: 20,
      },
      signal: run.signal,
    })
    if (!run.isCurrent()) return
    rows.value = Array.isArray(result.data?.records) ? result.data.records : []
    total.value = result.data?.total || 0
    pages.value = result.data?.pages || 0
  } catch (e) {
    if (run.isCurrent()) error.value = errorMessage(e, '审核队列加载失败')
  } finally {
    if (run.isCurrent()) loading.value = false
  }
}

function openRow(row: CreationRecord) {
  if (row.type === 'article') {
    if (!row.revisionId) {
      notify.error('文章审核记录缺少版本编号')
      return
    }
    void openArticle(row.revisionId)
  } else {
    void openVideo(row)
  }
}

async function openArticle(revisionId: string) {
  const run = detailGate.begin()
  articleDialogVisible.value = true
  articleDetail.value = undefined
  detailLoading.value = true
  articleReason.value = ''
  try {
    const result: any = await request.get(`/admin/reviews/${revisionId}`, { signal: run.signal })
    if (run.isCurrent()) articleDetail.value = result.data
  } catch (e) {
    if (run.isCurrent()) {
      notify.error(errorMessage(e, '文章版本加载失败'))
      articleDialogVisible.value = false
    }
  } finally {
    if (run.isCurrent()) detailLoading.value = false
  }
}

async function decideArticle(decision: 'approve' | 'reject') {
  if (!articleDetail.value || busy.value) return
  if (decision === 'reject' && !articleReason.value.trim()) {
    notify.warning('请填写驳回原因')
    return
  }
  const ok = await confirmAction(
    decision === 'approve'
      ? '确认通过这个版本？通过后将更新社区公开内容。'
      : '确认驳回这个版本？作者可以修改后再次提交。',
    '审核确认',
  )
  if (!ok) return
  busy.value = true
  try {
    await request.post(`/admin/reviews/${articleDetail.value.revisionId}`, {
      decision,
      reason: articleReason.value.trim(),
    })
    notify.success('审核已提交')
    articleDialogVisible.value = false
    await load()
    emit('changed')
  } catch (e) {
    notify.error(errorMessage(e, '审核失败'))
    await openArticle(articleDetail.value.revisionId)
    await load()
  } finally {
    busy.value = false
  }
}

function resetVideoModal() {
  detailGate.cancel()
  videoDetail.value = null
  withdrawnRow.value = null
  activeVideoAuthorName.value = ''
  previewedVersion.value = 0
  videoPreviewLoading.value = false
  videoPreviewReady.value = false
  videoPreviewError.value = ''
  videoReason.value = ''
  videoConflictNotice.value = ''
}

async function authorizeVideoPreview(mediaId: string, reviewVersion: number) {
  videoPreviewLoading.value = true
  videoPreviewReady.value = false
  videoPreviewError.value = ''
  try {
    await request.post(`/media/admin/reviews/${mediaId}/play`, null, {
      params: { version: reviewVersion },
    })
    videoPreviewReady.value = true
    previewSeq.value++
  } catch (e) {
    const info = extractApiError(e, '无法获取待审视频预览授权')
    videoPreviewError.value =
      info.status === 409
        ? '送审版本已更新或被作者撤回，请关闭并刷新列表。'
        : info.message
  } finally {
    videoPreviewLoading.value = false
  }
}

function onVideoPlayFailed() {
  if (videoDetail.value?.reviewStatus === 'pending') {
    videoPreviewError.value = '待审视频预览凭证已失效或版本已变更，请重新获取预览授权。'
    videoPreviewReady.value = false
  }
}

async function openVideo(row: CreationRecord, keepConflictBanner = false) {
  const run = detailGate.begin()
  videoDialogVisible.value = true
  videoDetail.value = null
  withdrawnRow.value = null
  activeVideoAuthorName.value = row.authorName || ''
  videoPreviewReady.value = false
  videoPreviewError.value = ''
  if (!keepConflictBanner) {
    videoReason.value = ''
    videoConflictNotice.value = ''
  }

  // Withdrawn records in unified list are summary-only and cannot be reviewed
  if (row.state === 4) {
    withdrawnRow.value = row
    detailLoading.value = false
    return
  }

  detailLoading.value = true
  try {
    const res = await request.get<VideoReviewDetail>(`/media/admin/reviews/${row.id}`, {
      signal: run.signal,
    })
    if (!run.isCurrent()) return
    const detail = res.data
    videoDetail.value = detail
    // Lock the exact reviewVersion seen by the moderator!
    previewedVersion.value = detail.reviewVersion
    if (!activeVideoAuthorName.value && detail.authorId) {
      void request
        .get<Record<string, string>>('/user/space/names', {
          params: { ids: detail.authorId },
          signal: run.signal,
        })
        .then((nameRes) => {
          if (run.isCurrent() && nameRes.data?.[detail.authorId]) {
            activeVideoAuthorName.value = nameRes.data[detail.authorId]
          }
        })
        .catch(() => {})
    }
    if (detail.reviewStatus === 'pending') {
      void authorizeVideoPreview(detail.id, detail.reviewVersion)
    } else if (detail.reviewStatus === 'approved') {
      videoPreviewReady.value = true
      previewSeq.value++
    }
  } catch (e) {
    if (!run.isCurrent()) return
    const info = extractApiError(e, '视频审核详情加载失败')
    notify.error(info.message)
    videoDialogVisible.value = false
    if (info.status === 404) void load()
  } finally {
    if (run.isCurrent()) detailLoading.value = false
  }
}

async function decideVideo(action: 'approve' | 'reject' | 'remove') {
  if (!videoDetail.value || busy.value) return
  const reason = videoReason.value.trim()
  if ((action === 'reject' || action === 'remove') && !reason) {
    notify.warning(action === 'remove' ? '请填写下架原因' : '请填写驳回原因')
    return
  }
  if (reason.length > 300) {
    notify.warning('原因最多 300 个字符')
    return
  }

  const confirmText =
    action === 'approve'
      ? `确认通过《${videoDetail.value.title}》的审核（version=${previewedVersion.value}）？通过后将立即在视频频道公开。`
      : action === 'reject'
        ? `确认驳回《${videoDetail.value.title}》（version=${previewedVersion.value}）？作者修改后可重新送审。`
        : `确认下架公开视频《${videoDetail.value.title}》（version=${previewedVersion.value}）？下架后访客将无法播放，作者未提交的草稿会保留并展示下架原因。`

  const ok = await confirmAction(confirmText, action === 'remove' ? '确认下架' : '审核确认', {
    type: action === 'approve' ? 'info' : 'warning',
  })
  if (!ok) return

  const targetId = videoDetail.value.id
  const targetAuthorName = activeVideoAuthorName.value
  const versionToSubmit = previewedVersion.value

  busy.value = true
  try {
    await request.post(`/media/admin/reviews/${targetId}`, {
      version: versionToSubmit,
      action,
      reason,
    })
    notify.success(action === 'approve' ? '视频审核已通过' : action === 'reject' ? '已驳回视频投稿' : '视频已下架')
    videoDialogVisible.value = false
    await load()
    emit('changed')
  } catch (e) {
    const info = extractApiError(e, '视频审核操作失败')
    if (info.status === 409) {
      // STRICT RULE: Never auto-replay decision with new reviewVersion!
      // Reload latest snapshot & re-preview so reviewer verifies the updated content manually.
      videoConflictNotice.value =
        '送审版本或视频状态已发生变化（可能被作者撤回或重新送审）。系统不会自动重放旧决定，已为您重新加载最新快照，请重新核对后再操作。'
      notify.warning('审核版本已变化，请重新核对最新视频内容')
      await load()
      await openVideo(
        {
          type: 'video',
          id: targetId,
          authorId: videoDetail.value.authorId,
          authorName: targetAuthorName,
          state: 1,
          editVersion: 0,
          hasPublishedVersion: 0,
        },
        true,
      )
    } else {
      notify.error(info.message)
    }
  } finally {
    busy.value = false
  }
}

onMounted(load)
onUnmounted(() => {
  listGate.cancel()
  detailGate.cancel()
})

defineExpose({ reload: load })
</script>

<style scoped>
.creation-review-panel {
  padding: 24px;
  border: 1px solid var(--ej-line);
  border-radius: 18px;
  background: var(--ej-surface);
}

.review-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px 16px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}

.review-toolbar p {
  flex: 1;
  min-width: 220px;
  margin: 0;
  font-size: 13px;
  color: var(--ej-muted);
  line-height: 1.7;
}

.toolbar-controls {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.type-pills {
  display: inline-flex;
  gap: 4px;
  padding: 3px;
  border: 1px solid var(--ej-line);
  border-radius: 999px;
  background: var(--ej-canvas);
}

.type-pills button {
  border: 0;
  border-radius: 999px;
  padding: 6px 12px;
  background: transparent;
  color: var(--ej-ink);
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.type-pills button.active {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}

.creation-review-panel > .review-toolbar button,
.review-table-wrap button,
.review-pagination button,
.decision-buttons button,
.preview-state button {
  border: 1px solid var(--ej-line);
  border-radius: 12px;
  background: var(--ej-surface);
  padding: 8px 14px;
  color: var(--ej-ink);
  font: inherit;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

button:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.review-table-wrap {
  overflow-x: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  text-align: left;
  font-size: 13px;
}

td,
th {
  padding: 15px 12px;
  border-bottom: 1px solid var(--ej-hairline);
  vertical-align: top;
}

th {
  color: var(--ej-muted);
  font-weight: 500;
  white-space: nowrap;
}

.type-tag {
  display: inline-flex;
  padding: 3px 9px;
  border-radius: 6px;
  border: 1px solid var(--ej-ink);
  font-size: 11px;
  font-weight: 700;
  background: var(--ej-canvas);
}

.type-tag.video {
  background: color-mix(in srgb, var(--studio-violet) calc(var(--ej-tint) * 0.42), var(--ej-surface));
}

.title-col {
  min-width: 220px;
  max-width: 380px;
}

.title-col strong {
  display: block;
  overflow-wrap: anywhere;
}

.reason-line {
  display: block;
  color: #b44a36;
  margin-top: 6px;
  font-size: 12px;
  overflow-wrap: anywhere;
}

.id-sub,
.ver-sub {
  display: block;
  color: var(--ej-muted);
  font-size: 11px;
  margin-top: 3px;
}

.status-stack {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.status-pill,
.pub-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
  white-space: nowrap;
}

.status-pill.state-1,
.pub-pill.pending {
  background: color-mix(in srgb, #fff0d1 var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #8b631a var(--ej-shade), var(--ej-ink));
}

.status-pill.state-2,
.pub-pill.published {
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.55), var(--ej-surface));
  border-color: var(--ej-ink);
  color: var(--ej-ink);
}

.status-pill.state-3,
.pub-pill.rejected,
.pub-pill.removed {
  background: color-mix(in srgb, #ffe4dc var(--ej-tint), var(--ej-surface));
  color: color-mix(in srgb, #994735 var(--ej-shade), var(--ej-ink));
}

.time-col {
  color: var(--ej-muted);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.review-pagination {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 22px;
  font-size: 12px;
}

.review-pagination > span:first-child {
  margin-right: auto;
}

/* Article dialog content */
.review-version-note {
  font-size: 12px;
  color: var(--ej-muted);
}

.review-comparison {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr));
  gap: 20px;
  margin: 20px 0;
}

.review-comparison section {
  min-width: 0;
  border: 1px solid var(--ej-hairline);
  border-radius: 12px;
  padding: 20px;
}

.review-comparison h3 {
  margin: 0 0 16px;
  color: var(--ej-muted);
  font-size: 13px;
}

.review-comparison :deep(img) {
  max-width: 100%;
  max-height: 360px;
  object-fit: contain;
}

.review-comparison :deep(pre) {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.review-comparison :deep(.review-content) {
  line-height: 1.8;
  overflow-wrap: anywhere;
}

.review-comparison :deep(.review-content-meta) {
  font-size: 12px;
  color: var(--ej-muted);
}

/* Video review dialog */
.video-review-body {
  display: grid;
  gap: 16px;
}

.video-notice {
  padding: 12px 14px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.6;
  border: 1px solid var(--ej-line);
}

.video-notice.info {
  background: var(--ej-canvas);
  color: var(--ej-body);
}

.video-notice.warn {
  background: color-mix(in srgb, #fff4d6 var(--ej-tint), var(--ej-surface));
  border-color: #d99b38;
  color: color-mix(in srgb, #7a5410 var(--ej-shade), var(--ej-ink));
}

.video-head-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.meta-chip {
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
  font-size: 12px;
  color: var(--ej-muted);
}

.video-preview-stage {
  display: grid;
  gap: 10px;
}

.preview-state {
  padding: 28px 16px;
  border-radius: 14px;
  border: 1px dashed var(--ej-line);
  background: var(--ej-canvas);
  text-align: center;
  font-size: 13px;
  color: var(--ej-muted);
  display: grid;
  justify-items: center;
  gap: 10px;
}

.preview-state.error {
  color: #b44a36;
  border-color: #d67a67;
}

.cover-preview-strip {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  color: var(--ej-muted);
}

.review-cover-thumb {
  width: 128px;
  aspect-ratio: 16 / 9;
  object-fit: cover;
  border-radius: 8px;
  border: 1px solid var(--ej-line);
}

.video-meta-card,
.video-summary-box {
  padding: 16px;
  border-radius: 14px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  display: grid;
  gap: 8px;
}

.video-meta-card h3,
.video-summary-box h4 {
  margin: 0;
  font-size: 17px;
  overflow-wrap: anywhere;
}

.video-author-line {
  margin: 0;
  font-size: 12.5px;
  color: var(--ej-muted);
}

.video-tags-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tag-pill {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  font-size: 12px;
}

.video-desc,
.video-summary-box p {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.video-meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
  padding: 14px;
  border-radius: 14px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
}

.video-meta-grid span {
  display: block;
  font-size: 11.5px;
  color: var(--ej-muted);
  margin-bottom: 4px;
}

.video-meta-grid strong {
  font-size: 13.5px;
  overflow-wrap: anywhere;
}

.video-reason-box {
  padding: 12px 14px;
  border-radius: 12px;
  background: color-mix(in srgb, #fff1e9 var(--ej-tint), var(--ej-surface));
  border-left: 3px solid var(--studio-coral);
  color: color-mix(in srgb, #8b3c2c var(--ej-shade), var(--ej-ink));
  font-size: 13px;
  line-height: 1.65;
  overflow-wrap: anywhere;
}

.review-decision label {
  display: block;
  font-size: 13px;
  font-weight: 600;
}

.review-decision textarea {
  display: block;
  box-sizing: border-box;
  width: 100%;
  margin: 10px 0 4px;
  border: 1px solid var(--ej-line);
  border-radius: 12px;
  padding: 12px;
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-weight: 400;
}

.char-counter {
  display: block;
  text-align: right;
  font-size: 11.5px;
  color: var(--ej-muted);
  margin-bottom: 10px;
}

.decision-buttons {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.decision-buttons .approve {
  background: var(--studio-lime);
  border-color: var(--ej-accent);
  color: var(--ej-on-color);
}

.decision-buttons .reject-btn {
  border-color: #c85c45;
  color: #b44a36;
}

.review-reason {
  color: #b44a36;
}

.review-audit {
  margin-top: 20px;
  font-size: 12px;
  color: var(--ej-muted);
}

@media (max-width: 600px) {
  .creation-review-panel {
    padding: 16px;
  }
}
</style>

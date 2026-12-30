<template>
  <el-dialog
    v-model="visible"
    title="推荐偏好"
    width="min(620px, 94vw)"
    align-center
    :close-on-click-modal="false"
    append-to-body
    class="ej-dialog"
  >
    <p class="preference-note">
      这些反馈仅影响推荐列表（文章与视频各最多保留 200 条），屏蔽作者会同时过滤该作者的文章与视频，随时可以恢复。
    </p>
    <ContentState v-if="loading" kind="loading" title="正在加载偏好" />
    <ContentState
      v-else-if="error"
      kind="error"
      title="加载失败"
      :description="error"
      @retry="reload"
    />
    <ContentState v-else-if="!rows.length" kind="empty" title="暂未隐藏任何推荐" />
    <div v-else class="preference-list">
      <article v-for="row in rows" :key="row.key">
        <div class="preference-copy">
          <div class="preference-heading">
            <span class="preference-kind-pill" :class="row.type">
              {{ row.type === 'video' ? '视频' : '文章' }}
            </span>
            <strong>{{ rowHeadline(row) }}</strong>
          </div>
          <p>
            {{ rowDescription(row) }}
            <span v-if="formatFeedDate(row.createdAt)" class="preference-time">
              · {{ formatFeedDate(row.createdAt) }}
            </span>
          </p>
        </div>
        <button type="button" :disabled="!!busy" @click="restore(row)">
          {{ busy === row.key ? '恢复中…' : '恢复推荐' }}
        </button>
      </article>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import request from '@/utils/request'
import { latestRequest } from '@/utils/latestRequest'
import {
  formatFeedDate,
  mergeFeedbackPreferences,
  type ArticleFeedbackRecord,
  type UnifiedFeedbackPreference,
  type VideoFeedbackRecord,
} from '@/utils/unifiedFeed'
import ContentState from './ContentState.vue'

const visible = defineModel<boolean>({ default: false })
const emit = defineEmits<{ changed: [] }>()
const rows = ref<UnifiedFeedbackPreference[]>([])
const loading = ref(false)
const error = ref('')
const busy = ref('')
const gate = latestRequest()
let disposed = false

function rowHeadline(row: UnifiedFeedbackPreference): string {
  if (row.kind === 'hide_author') {
    if (row.type === 'article') {
      return `减少来自 ${row.authorName || '该作者'} 的推荐`
    }
    return row.title ? `减少来自该作者的推荐（${row.title}）` : '减少来自该作者的推荐'
  }
  if (row.type === 'video') {
    return row.title || '原视频已下架或删除'
  }
  return row.title || '原文章已删除'
}

function rowDescription(row: UnifiedFeedbackPreference): string {
  if (row.kind === 'hide_author') {
    return '不再推荐该作者的文章和视频'
  }
  return row.type === 'video' ? '对这个视频不感兴趣' : '对这篇文章不感兴趣'
}

async function reload() {
  const run = gate.begin()
  loading.value = true
  error.value = ''
  try {
    const [articleRes, videoRes] = await Promise.allSettled([
      request.get<ArticleFeedbackRecord[]>('/recommendation/feedback', { signal: run.signal }),
      request.get<VideoFeedbackRecord[]>('/recommendation/feedback/videos', { signal: run.signal }),
    ])
    if (!run.isCurrent() || disposed) return
    if (articleRes.status === 'rejected' && videoRes.status === 'rejected') {
      const reason = articleRes.reason ?? videoRes.reason
      throw reason instanceof Error ? reason : new Error('请求失败')
    }
    const articleRows =
      articleRes.status === 'fulfilled' && Array.isArray(articleRes.value?.data)
        ? articleRes.value.data
        : []
    const videoRows =
      videoRes.status === 'fulfilled' && Array.isArray(videoRes.value?.data)
        ? videoRes.value.data
        : []
    rows.value = mergeFeedbackPreferences(articleRows, videoRows)
  } catch (e) {
    if (run.isCurrent() && !disposed) {
      error.value = e instanceof Error ? e.message : '请求失败'
    }
  } finally {
    if (run.isCurrent() && !disposed) loading.value = false
  }
}

async function restore(row: UnifiedFeedbackPreference) {
  if (busy.value) return
  busy.value = row.key
  try {
    const path =
      row.type === 'video'
        ? `/recommendation/feedback/videos/${row.id}`
        : `/recommendation/feedback/${row.id}`
    await request.delete(path)
    if (disposed) return
    rows.value = rows.value.filter((item) => item.key !== row.key)
    emit('changed')
    ElMessage.success('已恢复推荐')
  } catch (e) {
    if (!disposed) ElMessage.error(e instanceof Error ? e.message : '恢复失败')
  } finally {
    if (!disposed) busy.value = ''
  }
}

watch(visible, (open) => {
  if (open) void reload()
  else gate.cancel()
})

onUnmounted(() => {
  disposed = true
  gate.cancel()
})
</script>

<style scoped>
.preference-note,
.preference-list p {
  font-size: 12px;
  color: var(--ej-muted);
  line-height: 1.8;
  margin: 4px 0 0;
}

.preference-note {
  margin-top: 0;
}

.preference-list {
  max-height: 55vh;
  overflow: auto;
}

.preference-list article {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 18px;
  padding: 16px 0;
  border-bottom: 1px solid var(--ej-hairline);
}

.preference-copy {
  min-width: 0;
  flex: 1;
}

.preference-heading {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.preference-kind-pill {
  flex-shrink: 0;
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: var(--ej-soft);
  color: var(--ej-body);
}

.preference-kind-pill.video {
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
}

.preference-list strong {
  font-size: 14px;
  overflow-wrap: anywhere;
}

.preference-time {
  opacity: 0.8;
  font-variant-numeric: tabular-nums;
}

.preference-list button {
  flex-shrink: 0;
  font: inherit;
  font-size: 12px;
  background: var(--ej-surface);
  color: var(--ej-ink);
  border: 1px solid var(--ej-line);
  border-radius: 99px;
  padding: 9px 14px;
  cursor: pointer;
}

.preference-list button:disabled {
  opacity: 0.5;
  cursor: wait;
}
</style>

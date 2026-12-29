<template>
  <section class="admin-panel admin-list-panel" aria-label="视频互动举报管理">
    <ContentState v-if="loading" kind="loading" title="正在加载视频举报列表" />
    <ContentState v-else-if="error" kind="error" title="举报列表暂时无法加载" :description="error" @retry="reload" />
    <ContentState v-else-if="items.length === 0" kind="empty" title="暂无待处理的视频评论或弹幕举报" />
    <template v-else>
      <div class="admin-table-wrap">
        <table class="admin-table">
          <thead>
            <tr>
              <th>类型 / ID</th>
              <th>所属视频</th>
              <th>被举报内容</th>
              <th>举报原因</th>
              <th>举报时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in items" :key="row.id">
              <td>
                <span class="admin-pill" :class="{ removed: row.kind === 'danmaku' }">
                  {{ row.kind === 'danmaku' ? '弹幕' : '评论' }}
                </span>
                <small class="meta-sub">举报 #{{ row.id }} · 内容 #{{ row.postId }}</small>
              </td>
              <td>
                <RouterLink :to="videoLink(row)" target="_blank">
                  {{ row.videoId.slice(0, 10) }}… ↗
                </RouterLink>
                <small v-if="row.kind === 'danmaku' && row.atMs != null" class="meta-sub">
                  位置 {{ runtime(row.atMs / 1000) }}
                </small>
              </td>
              <td class="content-cell">
                <p class="report-text">{{ row.text }}</p>
                <small class="meta-sub">发布者：{{ row.userId }}</small>
              </td>
              <td class="reason-cell">
                <p class="report-text">{{ row.reason }}</p>
                <small class="meta-sub">举报人：{{ row.reporterId }}</small>
              </td>
              <td class="admin-time">{{ dateTimeLabel(row.createdAt) || '—' }}</td>
              <td>
                <div class="admin-row-actions">
                  <button
                    type="button"
                    class="admin-text-button danger"
                    :disabled="busyId === row.id"
                    @click="resolveReport(row, 'remove')"
                  >
                    {{ busyId === row.id ? '处理中…' : '删除内容' }}
                  </button>
                  <button
                    type="button"
                    class="admin-text-button"
                    :disabled="busyId === row.id"
                    @click="resolveReport(row, 'dismiss')"
                  >
                    驳回举报
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <div class="admin-pagination">
        <span>共 {{ total }} 条待处理</span>
        <div>
          <button type="button" class="admin-button" :disabled="loading || page <= 1" @click="turnPage(-1)">
            上一页
          </button>
          <span>{{ page }} / {{ Math.max(1, totalPages) }}</span>
          <button
            type="button"
            class="admin-button"
            :disabled="loading || page >= totalPages"
            @click="turnPage(1)"
          >
            下一页
          </button>
        </div>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import ContentState from '@/components/ContentState.vue'
import { latestRequest } from '@/utils/latestRequest'
import request from '@/utils/request'
import { dateTimeLabel, extractApiError, runtime } from '@/utils/videoChannel'
import type { VideoReportItem, VideoReportPage } from '@/utils/videoInteractions'

const pageSize = 20
const page = ref(1)
const total = ref(0)
const items = ref<VideoReportItem[]>([])
const loading = ref(false)
const error = ref('')
const busyId = ref('')
const gate = latestRequest()
let disposed = false

const totalPages = computed(() => Math.ceil(total.value / pageSize))

function videoLink(row: VideoReportItem) {
  if (row.kind === 'danmaku' && row.atMs != null) {
    return { name: 'VideoDetail', params: { id: row.videoId }, query: { t: String(row.atMs / 1000) } }
  }
  return { name: 'VideoDetail', params: { id: row.videoId }, query: { comment: row.postId } }
}

async function reload() {
  const run = gate.begin()
  loading.value = true
  error.value = ''
  try {
    const res = await request.get<VideoReportPage>('/admin/video-reports', {
      params: { page: page.value, size: pageSize },
      signal: run.signal,
    })
    if (!run.isCurrent() || disposed) return
    items.value = Array.isArray(res.data?.items) ? res.data.items : []
    total.value = Number(res.data?.total) || 0
  } catch (err) {
    if (run.isCurrent() && !disposed) {
      error.value = extractApiError(err, '无法加载举报列表').message
    }
  } finally {
    if (run.isCurrent() && !disposed) loading.value = false
  }
}

function turnPage(delta: number) {
  page.value = Math.max(1, page.value + delta)
  void reload()
}

async function resolveReport(row: VideoReportItem, action: 'remove' | 'dismiss') {
  if (action === 'remove') {
    try {
      await ElMessageBox.confirm(
        `确定删除这条被举报的${row.kind === 'danmaku' ? '弹幕' : '评论'}并结束关联举报吗？`,
        '删除被举报内容',
        { confirmButtonText: '确认删除', cancelButtonText: '取消', type: 'warning' },
      )
    } catch {
      return
    }
  }
  busyId.value = row.id
  try {
    await request.post(`/admin/video-reports/${row.id}/${action}`)
    ElMessage.success(action === 'remove' ? '已删除内容并结束相关举报' : '已驳回该举报')
    await reload()
  } catch (err) {
    const info = extractApiError(err, '处理举报失败')
    ElMessage.error(info.status === 409 ? '该举报已被处理，已刷新列表' : info.message)
    await reload()
  } finally {
    busyId.value = ''
  }
}

onMounted(() => {
  void reload()
})
onUnmounted(() => {
  disposed = true
  gate.cancel()
})

defineExpose({ reload })
</script>

<style scoped>
.meta-sub {
  display: block;
  margin-top: 5px;
  font-size: 11px;
  color: var(--ej-muted);
}

.content-cell,
.reason-cell {
  max-width: 300px;
}

.report-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ej-ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>

<template>
  <div class="notify-page">
    <!-- 导航栏 -->


    <div class="main">
      <header class="page-header">
        <div>
          <h1>消息通知</h1>
          <p class="page-description">评论、点赞、关注和审核结果都会汇总在这里。</p>
        </div>
        <span v-if="notifyUnreadCount > 0" class="page-count">{{ notifyUnreadCount > 99 ? '99+' : notifyUnreadCount }} 条未读</span>
      </header>

      <!-- 顶部分类 Tab + 操作 -->
      <div class="toolbar">
        <div class="tabs">
          <button
            v-for="tab in tabs"
            :key="tab.value ?? 'all'"
            :class="['tab', { active: activeTab === tab.value }]"
            @click="switchTab(tab.value)"
          >
            {{ tab.label }}
            <span v-if="tab.value === null && notifyUnreadCount > 0" class="tab-badge">
              {{ notifyUnreadCount > 99 ? '99+' : notifyUnreadCount }}
            </span>
          </button>
        </div>
        <button
          class="btn-mark-all"
          :disabled="notifyUnreadCount === 0"
          @click="markAllRead"
        >
          全部已读
        </button>
      </div>

      <!-- 列表 -->
      <ContentState v-if="loading" kind="loading" title="正在读取通知" />
      <ContentState v-else-if="loadError" kind="error" title="通知暂时无法加载" :description="loadError" @retry="loadList" />
      <div v-else-if="items.length === 0" class="state-block empty">
        <div class="empty-icon">
          <SpaceIcon site name="bell" fallback-name="notice">
            <svg viewBox="0 0 24 24" fill="currentColor">
              <path d="M12 22c1.1 0 2-.9 2-2h-4c0 1.1.9 2 2 2zm6-6v-5c0-3.07-1.63-5.64-4.5-6.32V4c0-.83-.67-1.5-1.5-1.5s-1.5.67-1.5 1.5v.68C7.64 5.36 6 7.92 6 11v5l-2 2v1h16v-1l-2-2z"/>
            </svg>
          </SpaceIcon>
        </div>
        <p>{{ emptyText }}</p>
      </div>
      <div v-else class="list">
        <div
          v-for="n in items"
          :key="n.notificationId"
          :class="['notify-card', { unread: n.isRead === 0 }]"
          @click="openNotify(n)"
          role="button" tabindex="0" @keydown.enter="openNotify(n)" @keydown.space.prevent="openNotify(n)"
        >
          <SpaceAvatar
            :src="n.senderAvatar" :name="n.senderNickname" :user-id="n.senderId"
            :alt="n.senderNickname || '用户'"
            class="avatar"
            @click.stop="goToUserSpace(n.senderId)" />
          <div class="body">
            <div class="line-1">
              <span class="sender" @click.stop="goToUserSpace(n.senderId)">
                {{ n.senderNickname || '有人' }}
              </span>
              <span class="verb">{{ n.content }}</span>
              <span class="time">{{ formatTime(n.createTime) }}</span>
            </div>
            <div v-if="n.articleTitle" class="line-2 article-title">
              《{{ n.articleTitle }}》
            </div>
            <div v-if="n.targetPreview" class="line-2 target-preview">
              {{ isReviewNotification(n.type) ? '审核意见：' : '“' }}{{ n.targetPreview }}{{ isReviewNotification(n.type) ? '' : '”' }}
            </div>
            <div v-if="isReviewNotification(n.type)" class="review-action" :class="{ rejected:n.type===7 }">{{ n.type===6 ? '查看已发布文章' : '查看完整意见与审核版本' }} <SpaceIcon site name="link">↗</SpaceIcon></div>
          </div>
          <span v-if="n.isRead === 0" class="unread-dot"></span>
        </div>

        <!-- 分页 -->
        <div v-if="totalPages > 1" class="pagination">
          <button class="page-btn" :disabled="page === 1" @click="changePage(page - 1)">上一页</button>
          <span class="page-info">{{ page }} / {{ totalPages }}</span>
          <button class="page-btn" :disabled="page >= totalPages" @click="changePage(page + 1)">下一页</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { notificationPath,isReviewNotification } from '@/utils/notificationTarget'
import { latestRequest } from '@/utils/latestRequest'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import { ElMessage } from 'element-plus'
import request from '@/utils/request'
import ContentState from '@/components/ContentState.vue'
import { errorMessage } from '@/utils/feedback'
import {
  notifyUnreadCount,
  latestNotify,
  fetchNotifyUnreadCount,
  type NotifyMessage
} from '@/utils/notification'

const router = useRouter()

// Tab：null = 全部；0 = 未读；或按 type 分类
const tabs = [
  { label: '全部', value: null as number | null },
  { label: '未读', value: 0 },
  { label: '评论/回复', value: 1 },
  { label: '点赞', value: 2 },
  { label: '收藏', value: 3 },
  { label: '投币', value: 8 },
  { label: '关注', value: 4 },
  { label: '审核', value: 6 }
]
const activeTab = ref<number | null>(null)

const items = ref<NotifyMessage[]>([])
const loading = ref(false)
const loadError = ref('')
const page = ref(1)
const size = 20
const total = ref(0)
const totalPages = computed(() => Math.ceil(total.value / size) || 1)
const listRequests=latestRequest()

const emptyText = computed(() => {
  if (activeTab.value === 0) return '暂无未读通知'
  if (activeTab.value === null) return '暂无通知'
  return '该分类下暂无通知'
})

function switchTab(v: number | null) {
  if (activeTab.value === v) return
  activeTab.value = v
  page.value = 1
  loadList()
}

function changePage(p: number) {
  if (p < 1 || p > totalPages.value) return
  page.value = p
  loadList()
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

async function loadList() {
  const ticket=listRequests.begin()
  const selected=activeTab.value
  loading.value = true
  loadError.value = ''
  try {
      const res: any = await request.get('/notification/list', {
        params: { page: page.value, size, ...(selected===0?{unreadOnly:true}:selected!==null?{type:selected}:{}) },
        signal:ticket.signal
      })
      if(!ticket.isCurrent())return
      const pageData = res.data || {}
      items.value = pageData.records || []
      total.value = Number(pageData.total) || 0
  } catch (e: any) {
    if(!ticket.isCurrent())return
    console.error('加载通知失败', e)
    loadError.value = errorMessage(e, '加载通知失败，请稍后重试')
  } finally {
    if(ticket.isCurrent())loading.value = false
  }
}

async function openNotify(n: NotifyMessage) {
  // 先标记已读（不阻塞跳转）
  if (n.isRead === 0 && n.notificationId) {
    try {
      await request.post(`/notification/${n.notificationId}/read`)
      n.isRead = 1
      notifyUnreadCount.value = Math.max(0, notifyUnreadCount.value - 1)
    } catch (e) {
      // 标记失败不影响跳转
    }
  }
  const path=notificationPath(n)
  if(path)void router.push(path)
}

async function markAllRead() {
  try {
    await request.post('/notification/read-all')
    items.value.forEach(n => { n.isRead = 1 })
    notifyUnreadCount.value = 0
    ElMessage.success('已全部标记为已读')
  } catch (e: any) {
    ElMessage.error(e?.message || '操作失败')
  }
}

function goToUserSpace(userId: number | string) {
  if (!userId) return
  router.push(`/user-space/${userId}`)
}

function formatTime(t?: string) {
  if (!t) return ''
  const d = new Date(t.replace(' ', 'T'))
  if (isNaN(d.getTime())) return t
  const diff = Date.now() - d.getTime()
  const min = Math.floor(diff / 60000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min} 分钟前`
  const hr = Math.floor(min / 60)
  if (hr < 24) return `${hr} 小时前`
  const day = Math.floor(hr / 24)
  if (day < 7) return `${day} 天前`
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${m}-${dd}`
}

// 实时推送：进入本页时若有新通知到来，追加到列表顶部（仅"全部"和匹配 type 时）
watch(latestNotify, (msg) => {
  if (!msg) return
  const matchTab =
    activeTab.value === null ||
    activeTab.value === 0 ||  // 未读分类，新消息一定未读
    (activeTab.value === 6 && isReviewNotification(msg.type)) ||
    activeTab.value === msg.type
  if (matchTab && page.value === 1) {
    if(items.value.some(n=>String(n.notificationId)===String(msg.notificationId)))return
    items.value = [{ ...msg, isRead: 0 }, ...items.value]
    total.value += 1
  }
})

onMounted(() => {
  fetchNotifyUnreadCount()
  loadList()
})

onUnmounted(() => {
  listRequests.cancel()
  // 离开本页时把本页未读也同步一下（避免其它地方读到过期数据）
  fetchNotifyUnreadCount()
})
</script>

<style scoped>
.review-action { margin-top:10px;font-size:12px;color:color-mix(in srgb, #52744e var(--ej-shade), var(--ej-ink)); }
.review-action.rejected { color:#9b503f; }
.notify-card:focus-visible { outline:2px solid var(--ej-ink);outline-offset:3px; }
.notify-page {
  min-height: 100vh;
  font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
  position: relative;
}

.notify-page::before {
  content: '';
  position: fixed;
  inset: 0;
  background: var(--ej-canvas);
  z-index: -2;
}

/* 导航栏 */
.navbar {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  height: 70px;
  background: color-mix(in srgb, var(--ej-surface) 10%, transparent);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
  border-bottom: 1px solid color-mix(in srgb, var(--ej-hairline) 20%, transparent);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 50px;
  z-index: 1000;
}

.logo {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 28px;
  font-weight: bold;
  color: var(--ej-accent);
  cursor: pointer;
}

.logo-icon {
  width: 32px;
  height: 32px;
}

.page-title {
  font-size: 20px;
  font-weight: 600;
  color: var(--ej-ink);
}

.nav-btn {
  background: transparent;
  color: var(--ej-body);
  border: none;
  padding: 10px 20px;
  border-radius: 20px;
  cursor: pointer;
  font-size: 15px;
  transition: all 0.3s;
}

.nav-btn:hover {
  background: var(--ej-canvas);
  color: var(--ej-accent);
}

/* 主容器 */
.main {
  max-width: 800px;
  margin: 0 auto;
  padding: 104px 20px 60px;
}

.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.page-header h1 {
  font-size: 28px;
}

.page-description {
  margin-top: 8px;
  color: var(--ej-muted);
  font-size: 13px;
  line-height: 1.8;
}

.page-count {
  flex-shrink: 0;
  color: var(--ej-muted);
  font-size: 13px;
  white-space: nowrap;
}

.toolbar {
  background: var(--ej-surface);
  border-radius: 16px;
  padding: 14px 20px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.05);
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
  flex-wrap: wrap;
  gap: 10px;
}

.tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.tab {
  position: relative;
  background: transparent;
  border: none;
  padding: 8px 16px;
  border-radius: 20px;
  font-size: 14px;
  color: var(--ej-body);
  cursor: pointer;
  transition: all 0.25s;
}

.tab:hover {
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
}

.tab.active {
  background: var(--ej-accent);
  color: var(--ej-surface);
  font-weight: 600;
}

.tab-badge {
  margin-left: 5px;
  background: #ff4d4f;
  color: white;
  border-radius: 10px;
  padding: 0 6px;
  font-size: 12px;
  min-width: 18px;
  display: inline-block;
  text-align: center;
}

.tab.active .tab-badge {
  background: var(--ej-surface);
  color: var(--ej-accent);
}

.btn-mark-all {
  background: var(--ej-surface);
  color: var(--ej-accent);
  border: 1px solid var(--ej-accent);
  padding: 6px 14px;
  border-radius: 18px;
  font-size: 13px;
  cursor: pointer;
  transition: all 0.25s;
}

.btn-mark-all:hover:not(:disabled) {
  background: var(--ej-accent);
  color: var(--ej-surface);
}

.btn-mark-all:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* 列表 */
.list {
  display: grid;
  gap: 12px;
  background: transparent;
  box-shadow: none;
}

/* 卡片底色、边框与悬停效果见 styles/theme.css */
.notify-card {
  position: relative;
  display: flex;
  gap: 14px;
  padding: 16px 20px;
  cursor: pointer;
}

/* 未读卡片右侧留出红点的位置，红点垂直居中，不再压住时间 */
.notify-card.unread {
  padding-right: 44px;
}

.avatar {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  object-fit: cover;
  flex-shrink: 0;
  transition: transform 0.2s;
}

.avatar:hover {
  transform: scale(1.05);
}

.body {
  flex: 1;
  min-width: 0;
}

.line-1 {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 14px;
  color: var(--ej-ink);
}

.sender {
  font-weight: 700;
  color: var(--ej-ink);
  cursor: pointer;
}

.sender:hover {
  color: var(--ej-accent);
}

.verb {
  color: var(--ej-ink);
}

.time {
  margin-left: auto;
  font-size: 12px;
  color: var(--ej-muted);
  white-space: nowrap;
}

.line-2 {
  margin-top: 6px;
  font-size: 13px;
  color: var(--ej-ink);
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.article-title {
  color: var(--ej-accent);
}

.target-preview {
  color: var(--ej-muted);
}

.unread-dot {
  position: absolute;
  top: 50%;
  right: 18px;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  transform: translateY(-50%);
}

/* 空/Loading */
.state-block {
  background: var(--ej-surface);
  border-radius: 16px;
  padding: 60px 20px;
  text-align: center;
  color: var(--ej-muted);
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.05);
}

.empty .empty-icon { --space-icon-size: 64px; }
.empty .empty-icon :is(svg, img) {
  width: 64px;
  height: 64px;
  color: var(--ej-surface);
  margin-bottom: 12px;
}

/* 分页 */
.pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 20px;
}

.page-btn {
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  padding: 6px 16px;
  border-radius: 16px;
  cursor: pointer;
  color: var(--ej-body);
  transition: all 0.25s;
}

.page-btn:hover:not(:disabled) {
  border-color: var(--ej-accent);
  color: var(--ej-accent);
}

.page-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.page-info {
  font-size: 14px;
  color: var(--ej-body);
}

/* 响应式 */
@media (max-width: 768px) {
  .navbar { padding: 0 15px; }
  .page-title { font-size: 16px; }
  .main { padding: 82px 14px 40px; }
  .page-header h1 { font-size: 24px; }
  .toolbar { padding: 10px 12px; }
  .notify-card { padding: 12px 14px; }
  .notify-card.unread { padding-right: 36px; }
  .avatar { width: 40px; height: 40px; }
  .unread-dot { right: 14px; }
}
</style>

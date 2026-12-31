<template>
  <main class="search-page">
    <div class="container">
      <nav class="search-types" aria-label="搜索类型">
        <button
          v-for="tab in tabs"
          :key="tab.value"
          type="button"
          :aria-label="tab.label"
          :aria-pressed="currentTab === tab.value"
          @click="changeTab(tab.value)"
        >
          {{ tab.label }}
          <span v-if="tab.value !== 'all' && countLabel(tab.value)" class="type-count">
            {{ countLabel(tab.value) }}
          </span>
        </button>
      </nav>
      <div class="search-tools">
        <h1 class="search-info" aria-live="polite">
          <strong v-if="submittedKeyword">“{{ submittedKeyword }}”</strong>
          <span>{{ resultSummary }}</span>
        </h1>
        <div v-if="currentTab === 'article'" class="sort-options">
          <AppSelect aria-label="排序方式" v-model="sortBy" @change="load('article')">
            <AppSelectOption value="">相关度</AppSelectOption>
            <AppSelectOption value="1">最新发布</AppSelectOption>
            <AppSelectOption value="0">最多点赞</AppSelectOption>
            <AppSelectOption value="3">最多收藏</AppSelectOption>
            <AppSelectOption value="2">最多评论</AppSelectOption>
          </AppSelect>
        </div>
        <div v-else-if="currentTab === 'video'" class="sort-options">
          <AppSelect aria-label="视频排序" v-model="videoSort" @change="load('video')">
            <AppSelectOption value="relevance">相关度</AppSelectOption>
            <AppSelectOption value="latest">最新发布</AppSelectOption>
            <AppSelectOption value="popular">最多播放</AppSelectOption>
          </AppSelect>
        </div>
      </div>

      <ContentState v-if="!submittedKeyword" kind="empty" title="输入关键词开始搜索" />
      <ContentState v-else-if="!visibleGroups.length" kind="empty" :title="emptyTitle" description="换个关键词试试吧" />

      <section
        v-for="group in visibleGroups"
        :key="group.value"
        :aria-label="group.label + '搜索结果'"
        class="result-section"
        :class="{ preview: currentTab === 'all' }"
      >
        <header v-if="currentTab === 'all'" class="section-heading">
          <h2>{{ group.label }}</h2>
          <button
            v-if="group.items.length > group.limit || group.more"
            type="button"
            @click="changeTab(group.value)"
          >
            查看全部{{ group.label }} <ChevronRight :size="15" />
          </button>
        </header>
        <ContentState v-if="group.loading" kind="loading" :title="'正在搜索' + group.label" />
        <ContentState
          v-else-if="group.error"
          kind="error"
          :title="group.label + '搜索暂时未完成'"
          :description="group.error"
          @retry="load(group.value, group.page)"
        />
        <div v-else-if="group.value === 'video'" class="video-search-grid">
          <VideoFeedCard
            v-for="item in shownItems(group)"
            :key="item.id"
            :video="item"
            :author-name="videoAuthorNames[item.authorId]"
            :to="videoResultRoute(item)"
          />
        </div>
        <div v-else-if="group.value === 'article'" class="result-list article-results">
          <div
            v-for="item in shownItems(group)"
            :key="item.articleId"
            class="result-card article-card"
            @click="viewArticle(item.articleId)"
          >
            <div class="article-cover">
              <div class="cover-wrapper">
                <img
                  v-if="item.coverImage"
                  v-lazyload="{
                    src: getThumbUrl(articleCoverUrl(item.coverImage)) || articleCoverUrl(item.coverImage),
                    fallback: articleCoverUrl(item.coverImage)
                  }"
                  alt="封面"
                  @error="handleCoverError($event, item.coverImage)"
                >
                <CoverPlaceholder v-else :title="stripHtmlTags(item.title)" />
              </div>
            </div>
            <div class="article-content">
              <h3 class="article-title"><SearchHighlight :text="item.title" :keyword="submittedKeyword" es-markers /></h3>
              <p class="article-summary"><SearchHighlight :text="item.summary || ''" :keyword="submittedKeyword" /></p>
              <div class="article-tags" v-if="item.tags">
                <span
                  v-for="(tag, index) in parseTags(item.tags)"
                  :key="index"
                  class="tag"
                ><SearchHighlight :text="tag" :keyword="submittedKeyword" /></span>
              </div>
              <div class="article-meta">
                <span v-if="item.requiredLevel > 0" class="reading-level-badge">L{{ item.requiredLevel }} 阅读</span>
                <div v-if="item.authorName || item.authorAvatar" class="author-info" @click.stop="viewUser(item.userId)">
                  <SpaceAvatar :src="item.authorAvatar" :name="item.authorName" :user-id="item.userId" alt="" class="author-avatar" />
                  <span v-if="item.authorName" class="author-name">{{ item.authorName }}</span>
                </div>
                <div class="stats">
                  <span>{{ item.viewCount || 0 }} 浏览</span>
                  <span>{{ item.likeCount || 0 }} 点赞</span>
                  <span>{{ formatDate(item.createTime) }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
        <div v-else class="result-list user-results">
          <div
            v-for="item in shownItems(group)"
            :key="item.userId"
            class="result-card user-card"
            @click="viewUser(item.userId)"
          >
            <SpaceAvatar :src="item.avatar" :name="item.nickName" :user-id="item.userId" :alt="`${item.nickName || '用户'}的头像`" class="user-avatar" />
            <div class="user-info">
              <h3 class="user-name"><SearchHighlight :text="item.nickName" :keyword="submittedKeyword" /></h3>
              <p v-if="item.personIntroduction" class="user-intro">{{ item.personIntroduction }}</p>
              <div class="user-stats">
                <span>{{ item.followerCount || 0 }} 粉丝</span>
                <span>{{ item.articleCount || 0 }} 文章</span>
              </div>
            </div>
            <FollowButton :user-id="String(item.userId)" @changed="Object.assign(item,$event)" />
          </div>
        </div>
        <div
          v-if="currentTab !== 'all' && !group.loading && !group.error && (group.page > 1 || group.more)"
          class="pagination"
        >
          <button class="page-btn" :disabled="group.page === 1" @click="changePage(group.value, group.page - 1)">
            上一页
          </button>
          <span class="page-info">
            {{ group.value === 'video' ? `第 ${group.page} 页` : `${group.page} / ${Math.ceil((group.total || 0) / pageSize)}` }}
          </span>
          <button class="page-btn" :disabled="!group.more" @click="changePage(group.value, group.page + 1)">
            下一页
          </button>
        </div>
      </section>
    </div>
  </main>
</template>

<script setup lang="ts">
import FollowButton from '@/components/FollowButton.vue'
import ContentState from '@/components/ContentState.vue'
import { ChevronRight } from '@lucide/vue'
import { ref, computed, reactive, watch, onUnmounted } from 'vue'
import { latestRequest } from '@/utils/latestRequest'
import { errorMessage } from '@/utils/feedback'
import SearchHighlight from '@/components/SearchHighlight.vue'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from '@/utils/eventBus'
import { useRoute, useRouter } from 'vue-router'
import request from '../utils/request'
import { localCalendarDate } from '@/utils/displayDate'
import { articleCoverUrl, getThumbUrl } from '../utils/image'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import VideoFeedCard from '@/components/VideoFeedCard.vue'
import type { ChannelVideo, VideoPage } from '@/utils/videoChannel'

const route = useRoute()
const router = useRouter()

type ArticleHit = {
  articleId: string
  title: string
  summary?: string
  tags?: string
  coverImage?: string
  requiredLevel: number
  authorName?: string
  authorAvatar?: string
  userId: string
  viewCount?: number
  likeCount?: number
  createTime: string
}
type UserHit = {
  userId: string
  nickName: string
  avatar?: string
  personIntroduction?: string
  followerCount?: number
  articleCount?: number
}

type SearchHits = { article: ArticleHit; video: ChannelVideo; user: UserHit }
type Kind = keyof SearchHits
type Tab = 'all' | Kind

function groupState<K extends Kind>(value: K, label: string, limit: number) {
  return {
    value, label, limit, items: [] as SearchHits[K][], page: 1, total: null as number | null,
    more: false, loading: false, error: '', requests: latestRequest(),
  }
}
const groups = reactive({
  video: groupState('video', '视频', 4),
  article: groupState('article', '文章', 2),
  user: groupState('user', '用户', 3),
})
const categories = Object.values(groups)
const tabs = [{ label: '全部', value: 'all' } as const, ...categories]
const pageSize = 10
const sortBy = ref('')
const videoSort = ref<'relevance' | 'latest' | 'popular'>('relevance')
const videoAuthorNames = ref<Record<string, string>>({})
const submittedKeyword = computed(() => String(route.query.keyword || '').trim())
const currentTab = computed<Tab>(() => {
  const type = route.query.type
  return type === 'video' || type === 'article' || type === 'user' ? type : 'all'
})
const visibleGroups = computed(() => categories.filter(group =>
  (currentTab.value === 'all' || group.value === currentTab.value) &&
  (group.loading || group.error || group.items.length || group.page > 1),
))
const emptyTitle = computed(() => currentTab.value === 'all'
  ? '未找到相关结果' : '未找到相关' + groups[currentTab.value].label)

function shownItems<T>(group: { items: T[]; limit: number }) {
  return currentTab.value === 'all' ? group.items.slice(0, group.limit) : group.items
}

function countLabel(kind: Kind) {
  const { total, items, more, page } = groups[kind]
  if (total !== null) return total > 99 ? '99+' : String(total)
  if (page !== 1 || !items.length) return ''
  return String(items.length) + (more ? '+' : '')
}

const resultSummary = computed(() => {
  if (!submittedKeyword.value) return '搜索结果'
  const tab = currentTab.value
  if (tab === 'all') {
    if (categories.some(g => g.loading || g.error || g.total === null)) return '搜索结果'
    return `共找到 ${categories.reduce((sum, g) => sum + (g.total ?? 0), 0)} 条结果`
  }
  const group = groups[tab]
  if (group.loading || group.error) return '搜索结果'
  const unit = { video: '个视频', article: '篇文章', user: '位用户' }[tab]
  return group.total === null ? `当前页找到 ${group.items.length} ${unit}` : `共找到 ${group.total} ${unit}`
})

function videoResultRoute(item: ChannelVideo) {
  const query =
    item.matchStartSec != null && Number.isFinite(item.matchStartSec) && item.matchStartSec >= 0
      ? { t: String(item.matchStartSec) }
      : undefined
  return { name: 'VideoDetail', params: { id: item.id }, query }
}

async function loadVideoAuthors(videos: ChannelVideo[], ticket: ReturnType<typeof groups.video.requests.begin>) {
  const ids = [...new Set(videos.map((v) => v.authorId).filter(Boolean))].join(',')
  if (!ids) return
  try {
    const res = await request.get<Record<string, string>>('/user/space/names', {
      params: { ids },
      signal: ticket.signal
    })
    if (ticket.isCurrent()) videoAuthorNames.value = res.data || {}
  } catch {
    // Author names are optional.
  }
}

async function load(kind: Kind, page = 1) {
  const group = groups[kind]
  const ticket = group.requests.begin()
  const keyword = submittedKeyword.value
  group.page = page
  group.error = ''
  group.items = []
  group.more = false
  group.loading = true
  try {
    if (group.value === 'video') {
      videoAuthorNames.value = {}
      const res = await request.get<VideoPage>('/media/videos', {
        params: { q: keyword, page, sort: videoSort.value },
        signal: ticket.signal,
      })
      if (!ticket.isCurrent()) return
      if (!res.data) throw new Error('搜索结果暂时不可用，请重新加载')
      group.items = res.data.items || []
      group.more = Boolean(res.data.more)
      // MySQL fallback may only provide a next-page flag.
      group.total = res.data.total != null ? Number(res.data.total)
        : page === 1 && !group.more ? group.items.length : null
      void loadVideoAuthors(group.items, ticket)
    } else {
      const res = await request.get(kind === 'user' ? '/search/users' : '/search', {
        params: {
          keyword, pageNo: page, pageSize, highlight: true,
          orderType: kind === 'article' && sortBy.value !== '' ? Number(sortBy.value) : undefined,
        },
        signal: ticket.signal,
      })
      if (!ticket.isCurrent()) return
      if (!res.data) throw new Error('搜索结果暂时不可用，请重新加载')
      group.items = res.data.records || res.data.list || []
      group.total = Number(res.data.total ?? group.items.length)
      group.more = group.total > page * pageSize
    }
  } catch (error) {
    if (ticket.isCurrent()) group.error = errorMessage(error, '网络连接失败，请稍后重试')
  } finally {
    if (ticket.isCurrent()) group.loading = false
  }
}

function changeTab(tab: Tab) {
  if (currentTab.value !== tab) void router.replace({ query: { ...route.query, type: tab } })
}

function changePage(kind: Kind, page: number) {
  void load(kind, page)
  window.scrollTo(0, 0)
}

// 解析标签
function parseTags(tags: string): string[] {
  if (!tags) return []
  return tags.split(',').filter(t => t.trim())
}

// 查看文章
function viewArticle(articleId: string) {
  window.open(`/article/${articleId}`, '_blank')
}
function viewUser(userId: string | number | undefined) {
  if (!userId || userId === 'undefined' || userId === 'null') {
    console.warn('用户ID无效:', userId)
    return
  }
  router.push(`/user-space/${userId}`)
}

// 去除HTML标签
function stripHtmlTags(str: string): string {
  if (!str) return ''
  return str.replace(/<[^>]*>/g, '')
}

function handleCoverError(e: Event, originalCover?: string) {
  const target = e.target as HTMLImageElement
  const currentSrc = target.src

  // 缩略图加载失败，回退到原图
  if (currentSrc.includes('/thumbnails/') && originalCover) {
    target.src = articleCoverUrl(originalCover)
    return
  }

  // 原图也加载失败，隐藏图片
  target.style.display = 'none'
}

// 格式化日期
function formatDate(dateStr: string): string {
  if (!dateStr) return ''
  const date = new Date(dateStr)
  const now = new Date()
  const diff = now.getTime() - date.getTime()

  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return Math.floor(diff / 60000) + '分钟前'
  if (diff < 86400000) return Math.floor(diff / 3600000) + '小时前'
  if (diff < 2592000000) return Math.floor(diff / 86400000) + '天前'

  return localCalendarDate(date)
}

// Keep first-page results when switching filters. Only refresh a paged or reordered section.
watch([submittedKeyword, currentTab], ([keyword], [previous]) => {
  const changed = keyword !== previous
  for (const group of categories) {
    const reordered = (group.value === 'article' && sortBy.value !== '') ||
      (group.value === 'video' && videoSort.value !== 'relevance')
    if (!changed && !reordered && group.page === 1) continue
    if (group.value === 'article') sortBy.value = ''
    if (group.value === 'video') videoSort.value = 'relevance'
    if (changed) group.total = null
    if (keyword) void load(group.value)
    else {
      group.requests.cancel()
      group.items = []
      group.error = ''
      group.loading = false
      group.page = 1
    }
  }
}, { immediate: true })

function authChanged() {
  if (submittedKeyword.value) void load('user', groups.user.page)
}
eventBus.on(EVENT_AUTH_CHANGED, authChanged)
eventBus.on(EVENT_AUTH_EXPIRED, authChanged)
onUnmounted(() => {
  categories.forEach(group => group.requests.cancel())
  eventBus.off(EVENT_AUTH_CHANGED, authChanged)
  eventBus.off(EVENT_AUTH_EXPIRED, authChanged)
})

</script>

<style scoped>
.search-page {
  font-family: var(--ej-font);
  min-height: 100vh;
  position: relative;
}

.search-page::before {
  content: '';
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: var(--ej-canvas);
  z-index: -2;
}

.container {
  margin: 0 auto;
  padding: calc(var(--ej-header-height) + 12px) 24px 56px;
}

.search-types {
  display: flex;
  align-items: center;
  gap: clamp(32px, 4vw, 64px);
  border-bottom: 1px solid var(--ej-line);
}

.search-types button {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 16px 0;
  border: 0;
  color: var(--ej-body);
  background: transparent;
  font: 600 18px/1.4 var(--ej-font);
  white-space: nowrap;
  cursor: pointer;
  transition: color 160ms;
}

.search-types button:is(:hover, [aria-pressed="true"]),
.section-heading button:hover {
  color: var(--ej-accent);
}

.search-types button[aria-pressed="true"]::after {
  content: '';
  position: absolute;
  bottom: -1px;
  left: 0;
  width: 2em;
  height: 4px;
  border-radius: 4px;
  background: currentColor;
}

.type-count {
  padding: 1px 6px;
  border-radius: 12px;
  font: 500 12px/1.4 var(--ej-font);
  font-variant-numeric: tabular-nums;
  background: var(--ej-soft);
}

[aria-pressed="true"] .type-count {
  background: var(--ej-accent-soft);
}

.search-tools,
.section-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.search-tools {
  flex-wrap: wrap;
  padding: 18px 0 22px;
}

.search-info {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 10px;
  margin: 0;
  font-size: 14px;
  font-weight: 400;
  color: var(--ej-body);
}

.search-info strong {
  color: var(--ej-ink);
  font-weight: 600;
  font-size: 16px;
  overflow-wrap: anywhere;
}

.section-heading {
  margin-bottom: 14px;
}

.section-heading h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--ej-ink);
}

.section-heading button {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  color: var(--ej-body);
  padding: 6px 0;
  border: 0;
  background: transparent;
  font-size: 13px;
  cursor: pointer;
}

.result-section + .result-section {
  margin-top: 28px;
  padding-top: 22px;
  border-top: 1px solid var(--ej-hairline);
}

.preview .article-results,
.preview .user-results {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 460px), 1fr));
}

.preview .user-results {
  grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr));
}

.preview .article-cover {
  width: 148px;
  padding: 14px 0 14px 14px;
}

.preview .article-content {
  padding: 14px 16px;
}

.preview .article-tags,
.preview .stats span:last-child {
  display: none;
}

.preview .article-title {
  font-size: 16px;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

.preview .user-card {
  padding: 16px;
}

.preview .user-intro {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.result-list {
  display: flex;
  flex-direction: column;
  gap: 15px;
}

/* 卡片底色、边框、悬停与高亮配色见 styles/theme.css */
.result-card {
  overflow: hidden;
  cursor: pointer;
}

/* 文章卡片：左侧封面是嵌在卡片内的小画框，没有封面时显示与首页一致的描边大字占位 */
.article-card {
  --card-paper: #f3a093;
  display: flex;
}

.article-card:nth-child(3n+2) {
  --card-paper: #b4a7ff;
}

.article-card:nth-child(3n+3) {
  --card-paper: #d3f795;
}

.article-cover {
  --cover-glyph-size: 84px;
  width: 184px;
  flex-shrink: 0;
  padding: 14px 0 14px 14px;
}

.cover-wrapper {
  width: 100%;
  height: 100%;
  min-height: 128px;
  position: relative;
  overflow: hidden;
  background: var(--card-paper);
}

.article-cover img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  filter: saturate(.85);
  transition: opacity 0.3s ease-in-out;
}

/* 懒加载状态样式 */
.article-cover img.lazy-loading {
  opacity: 0;
}

.article-cover img.lazy-loaded {
  opacity: 1;
}

.article-cover img.lazy-error {
  opacity: 0.5;
}

.article-content {
  flex: 1;
  min-width: 0;
  padding: 18px 22px;
  display: flex;
  flex-direction: column;
}

.article-title {
  overflow-wrap: anywhere;
  font-size: 18px;
  font-weight: 800;
  line-height: 1.5;
  letter-spacing: -.02em;
  color: var(--ej-ink);
  margin-bottom: 8px;
}

.article-summary {
  font-size: 13px;
  color: var(--ej-ink);
  line-height: 1.75;
  flex: 1;
  overflow: hidden;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
}

/* 文章标签 */
.article-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

.article-tags .tag {
  display: inline-block;
  padding: 3px 11px;
  font-size: 12px;
}

.article-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-top: 14px;
  padding-top: 12px;
  border-top: 1px solid var(--ej-hairline);
}

.author-info {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  cursor: pointer;
  padding: 4px 10px 4px 4px;
  margin: -4px -10px -4px -4px;
  border-radius: 999px;
  transition: background 0.2s;
}

.author-info:hover {
  background: var(--studio-lime-soft); color: var(--ej-on-color);
}

.author-avatar {
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  border-radius: 50%;
  object-fit: cover;
  border: 1px solid var(--ej-ink);
}

.author-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--ej-ink);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.stats {
  display: flex;
  gap: 14px;
  flex-shrink: 0;
  font-size: 12px;
  color: var(--ej-muted);
}

/* 用户卡片 */
.user-card {
  display: flex;
  align-items: center;
  padding: 20px;
}

.user-avatar {
  width: 60px;
  height: 60px;
  border-radius: 50%;
  object-fit: cover;
  flex-shrink: 0;
}

.user-info {
  flex: 1;
  min-width: 0;
  margin: 0 14px;
  overflow-wrap: anywhere;
}

.user-name {
  font-size: 18px;
  font-weight: 600;
  color: var(--ej-ink);
  margin-bottom: 6px;
}

.user-name :deep(mark) {
  background: rgba(79, 172, 254, 0.3);
  color: #4facfe;
}

.user-intro {
  font-size: 14px;
  color: var(--ej-body);
  margin-bottom: 8px;
}

.user-stats {
  display: flex;
  gap: 15px;
  font-size: 13px;
  color: var(--ej-muted);
}

/* 配色与已关注状态见 styles/theme.css */
.follow-btn {
  min-width: 88px;
  padding: 8px 20px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 600;
  flex-shrink: 0;
}

/* 分页 */
.pagination {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 20px;
  margin-top: 30px;
}

.page-btn {
  padding: 10px 24px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 20px;
  color: var(--ej-body);
  cursor: pointer;
  font-size: 14px;
  transition: all 0.3s;
}

.page-btn:hover:not(:disabled) {
  border-color: #4facfe;
  color: #4facfe;
}

.page-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.page-info {
  color: var(--ej-body);
  font-size: 14px;
}

@media (max-width: 768px) {
  .container {
    padding: calc(var(--ej-header-height) + 4px) 16px 36px;
  }

  .search-types {
    justify-content: space-between;
    gap: 8px;
  }

  .search-types button {
    font-size: 16px;
    padding-block: 13px;
    gap: 4px;
  }

  .type-count {
    font-size: 11px;
    padding-inline: 4px;
  }

  .search-tools {
    padding-block: 14px;
  }

  .result-section + .result-section {
    margin-top: 20px;
    padding-top: 16px;
  }

  .section-heading {
    margin-bottom: 10px;
  }

  .section-heading h2 {
    font-size: 16px;
  }

  .user-avatar {
    width: 44px;
    height: 44px;
  }

  .user-info {
    margin: 0 10px;
  }

  .user-name {
    font-size: 16px;
  }

  .user-stats,
  .stats {
    flex-wrap: wrap;
    gap: 4px 8px;
    font-size: 12px;
  }

  .article-meta {
    flex-wrap: wrap;
  }

  .article-card {
    flex-direction: column;
  }

  .preview .article-cover {
    width: 100%;
    padding: 12px 12px 0;
  }

  .article-cover {
    --cover-glyph-size: 104px;
    width: 100%;
    height: 172px;
    padding: 12px 12px 0;
  }

  .article-content {
    padding: 14px 16px 16px;
  }

  .article-info h3 {
    font-size: 16px;
  }

  .article-summary {
    font-size: 13px;
  }
}

@media (max-width: 480px) {
  .article-summary {
    font-size: 12px;
  }

  .article-cover {
    height: 156px;
  }

  .stats span:last-child {
    display: none;
  }

  .article-meta {
    font-size: 11px;
  }
}

.video-search-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 24px 16px;
}

@media (max-width: 1080px) {
  .video-search-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 720px) {
  .video-search-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 16px 10px;
  }
}
</style>

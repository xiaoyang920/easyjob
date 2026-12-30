<template>
  <div class="home-page">
    <!-- B 站式多图层鼠标视差互动插画头图（支持日/夜模式平滑切换） -->
    <HomeBanner />

    <div class="container">
      <div class="main-content">
        <div class="articles-section">
          <!-- 单行 B 站风频道导航条（左圆形快捷图标 + 频道切换 + 分类块 + 右侧排序与媒体库） -->
          <div class="bili-nav-bar">
            <div class="bili-nav-left">
              <div class="bili-quick-icons" aria-label="快捷视图">
                <button
                  type="button"
                  class="bili-quick-btn"
                  :class="{ active: (activeChannel === 'videos' && videoSort === 'recommend') || (activeChannel !== 'videos' && currentSort === 'recommend') }"
                  @click="jumpQuickFeed('recommend')"
                >
                  <span class="bili-quick-circle is-discover">
                    <Sparkles :size="17" />
                  </span>
                  <span>精选</span>
                </button>
                <button
                  type="button"
                  class="bili-quick-btn"
                  :class="{ active: (activeChannel === 'videos' && videoSort === 'popular') || (activeChannel !== 'videos' && currentSort === 'hottest') }"
                  @click="jumpQuickFeed('hot')"
                >
                  <span class="bili-quick-circle is-hot">
                    <Flame :size="17" />
                  </span>
                  <span>热门</span>
                </button>
              </div>

              <div class="channel-tabs" role="tablist" aria-label="首页内容筛选">
                <button
                  type="button"
                  role="tab"
                  class="channel-tab"
                  :class="{ active: activeChannel === 'all' }"
                  :aria-selected="activeChannel === 'all'"
                  @click="switchChannel('all')"
                >
                  全部
                </button>
                <button
                  type="button"
                  role="tab"
                  class="channel-tab"
                  :class="{ active: activeChannel === 'articles' }"
                  :aria-selected="activeChannel === 'articles'"
                  @click="switchChannel('articles')"
                >
                  文章
                </button>
                <button
                  type="button"
                  role="tab"
                  class="channel-tab"
                  :class="{ active: activeChannel === 'videos' }"
                  :aria-selected="activeChannel === 'videos'"
                  @click="switchChannel('videos')"
                >
                  视频
                </button>
              </div>

              <span v-if="activeChannel === 'videos' || categories.length > 0" class="bili-nav-divider" aria-hidden="true" />

              <!-- 唯一分类导航栏（严格无重复） -->
              <div v-if="activeChannel !== 'videos' && categories.length > 0" class="category-nav">
                <button
                  type="button"
                  class="category-item"
                  :class="{ active: selectedCategoryId === null }"
                  @click="filterByCategory(null)"
                >
                  全部
                </button>
                <button
                  v-for="category in categories"
                  :key="category.categoryId"
                  type="button"
                  class="category-item"
                  :class="{ active: selectedCategoryId === category.categoryId }"
                  @click="filterByCategory(category.categoryId)"
                >
                  {{ category.categoryName }}
                </button>
              </div>
              <div v-else-if="activeChannel === 'videos'" class="category-nav" role="group" aria-label="按视频主题筛选">
                <button
                  type="button"
                  class="category-item"
                  :class="{ active: videoTopic === '' }"
                  :aria-pressed="videoTopic === ''"
                  @click="setVideoTopic('')"
                >
                  全部
                </button>
                <button
                  v-for="name in videoTopics"
                  :key="name"
                  type="button"
                  class="category-item"
                  :class="{ active: videoTopic === name }"
                  :aria-pressed="videoTopic === name"
                  @click="setVideoTopic(name)"
                >
                  {{ name }}
                </button>
              </div>
            </div>

            <div class="bili-nav-right">
              <div v-if="activeChannel !== 'videos'" class="sort-tabs" role="group" aria-label="内容排序">
                <button
                  v-for="tab in sortTabs"
                  :key="tab.value"
                  type="button"
                  class="sort-tab"
                  :class="{ active: currentSort === tab.value }"
                  :aria-pressed="currentSort === tab.value"
                  @click="changeSortType(tab.value)"
                >
                  {{ tab.label }}
                </button>
              </div>
              <div v-else class="sort-tabs" role="group" aria-label="视频排序">
                <button
                  v-for="tab in videoSortTabs"
                  :key="tab.value"
                  type="button"
                  class="sort-tab"
                  :class="{ active: videoSort === tab.value }"
                  :aria-pressed="videoSort === tab.value"
                  @click="setVideoSort(tab.value)"
                >
                  {{ tab.label }}
                </button>
              </div>

              <label v-if="activeChannel !== 'videos' && !useUnifiedFeed" class="quiet-readable-toggle">
                <input v-model="readableOnly" type="checkbox" @change="changeReadableFilter">
                <span>只看可读</span>
              </label>

              <RouterLink
                v-if="isLogin && isRecommendMode"
                to="/ai-memory"
                class="quiet-link-btn"
              >
                关注领域
              </RouterLink>

              <button
                v-if="isLogin && isRecommendMode"
                type="button"
                class="recommend-preferences quiet-link-btn"
                @click="showRecommendationPreferences = true"
              >
                推荐偏好
              </button>

              <RouterLink to="/my-media" class="home-media-link">
                <Upload :size="13" />
                <span>我的媒体库</span>
              </RouterLink>
            </div>
          </div>

          <!-- 仅在有活跃视频搜索词或推荐降级提示时按需出现 -->
          <div v-if="activeChannel === 'videos' && videoQuery" class="active-filter-row">
            <span class="active-query-chip">
              搜索：{{ videoQuery }}
              <button type="button" aria-label="清除视频搜索" @click="clearVideoQuery">×</button>
            </span>
          </div>
          <p v-if="recommendationUnavailable && !isFeedError" class="feed-notice" role="status">
            推荐暂时不可用，当前显示最新发布的内容。
          </p>

          <!-- 统一内容舞台（主内容流 + 右侧贴边 B 站式「换一换」按钮） -->
          <div class="bili-feed-stage" :class="{ 'has-refresh-rail': showRefreshRail }">
            <div class="article-feed">
              <div
                v-if="isFeedLoading"
                class="unified-feed-grid bili-skeleton-grid"
                :class="{ 'bili-video-grid': activeChannel === 'videos' }"
                role="status"
                aria-label="加载中..."
              >
                <div v-if="showSpotlightSkeleton" class="bili-skeleton-spotlight" aria-hidden="true">
                  <div class="skel-block skel-spotlight-media" />
                  <div class="skel-spotlight-foot">
                    <span class="skel-line skel-title" />
                    <span class="skel-line skel-meta" />
                  </div>
                </div>
                <div
                  v-for="n in showSpotlightSkeleton ? 6 : 8"
                  :key="n"
                  class="bili-skeleton-card"
                  aria-hidden="true"
                >
                  <div class="skel-block skel-cover" />
                  <div class="skel-info">
                    <span class="skel-line skel-title" />
                    <span class="skel-line skel-meta" />
                  </div>
                </div>
              </div>

              <div v-else-if="isFeedError" class="empty-state" role="alert">
                <p>{{ activeChannel === 'videos' ? '视频暂时无法加载' : '内容加载失败，请重试' }}</p>
                <button type="button" class="empty-cta-btn" @click="retryActiveFeed">重新加载</button>
              </div>

              <div v-else-if="displayItems.length === 0" class="empty-state" role="status">
                <Film v-if="activeChannel === 'videos'" :size="28" />
                <p>{{ emptyStateMessage }}</p>
                <button
                  v-if="activeChannel !== 'videos' && readableOnly"
                  type="button"
                  class="empty-cta-btn"
                  @click="readableOnly = false; changeReadableFilter()"
                >
                  查看全部文章
                </button>
                <button
                  v-else-if="activeChannel === 'videos' && (videoQuery || videoTopic || videoPage > 1)"
                  type="button"
                  class="empty-cta-btn"
                  @click="resetVideoFilters"
                >
                  查看全部视频
                </button>
                <RouterLink v-else-if="activeChannel === 'videos'" to="/my-media" class="empty-cta-btn">
                  前往我的媒体库发布 ↗
                </RouterLink>
              </div>

              <div
                v-else
                class="unified-feed-grid"
                :class="[
                  { 'bili-video-grid': activeChannel === 'videos' },
                  { 'has-spotlight': showSpotlight },
                  { 'is-compact-spotlight': showSpotlight && displayItems.length < 6 },
                  { 'is-loading': isActiveLoading }
                ]"
              >
                <!-- B 站式左侧 2×2 焦点轮播主视觉（仅在默认「全部」首屏展示） -->
                <section
                  v-if="showSpotlight && activeSpotlight"
                  class="bili-spotlight-card"
                  aria-label="精选焦点推荐"
                  @mouseenter="pauseCarousel = true"
                  @mouseleave="pauseCarousel = false"
                >
                  <div
                    class="spotlight-media"
                    role="link"
                    tabindex="0"
                    :aria-label="'查看精选：' + spotlightTitle(activeSpotlight)"
                    @click="openSpotlight(activeSpotlight)"
                    @keydown.enter="openSpotlight(activeSpotlight)"
                  >
                    <img
                      v-if="activeSpotlight.kind === 'video'"
                      :src="activeSpotlight.video.coverUrl"
                      :alt="activeSpotlight.video.title"
                      class="spotlight-img"
                      draggable="false"
                    />
                    <img
                      v-else-if="hasArticleCover(activeSpotlight.article)"
                      :src="getImageUrl(activeSpotlight.article.coverImage || activeSpotlight.article.cover)"
                      :alt="activeSpotlight.article.title"
                      class="spotlight-img"
                      draggable="false"
                      @error="handleCoverError($event, activeSpotlight.article.coverImage || activeSpotlight.article.cover)"
                    />
                    <CoverPlaceholder
                      v-else
                      class="spotlight-poster"
                      :title="stripHtmlTags(activeSpotlight.article.title)"
                      :label="categoryLabel(activeSpotlight.article)"
                      visual-only
                    />
                    <span class="spotlight-pill">
                      {{ activeSpotlight.kind === 'video' ? `精选视频 · ${runtime(activeSpotlight.video.duration)}` : '精选文章' }}
                    </span>
                    <span class="spotlight-fade" aria-hidden="true" />
                  </div>

                  <div class="spotlight-footer" :class="`tone-${spotlightIndex % 4}`">
                    <button
                      type="button"
                      class="spotlight-title-btn"
                      @click="openSpotlight(activeSpotlight)"
                    >
                      {{ spotlightTitle(activeSpotlight) }}
                    </button>
                    <div class="spotlight-bottom-row">
                      <div class="spotlight-dots" role="tablist" aria-label="轮播切换">
                        <button
                          v-for="(slide, idx) in spotlightSlides"
                          :key="slide.key"
                          type="button"
                          class="spotlight-dot"
                          :class="{ active: idx === spotlightIndex }"
                          :aria-label="`切换到第 ${idx + 1} 条精选`"
                          :aria-selected="idx === spotlightIndex"
                          @click="spotlightIndex = idx"
                        />
                      </div>
                      <div class="spotlight-controls">
                        <button type="button" class="spotlight-arrow" aria-label="上一条精选" @click="stepSpotlight(-1)">
                          <ChevronLeft :size="15" />
                        </button>
                        <button type="button" class="spotlight-arrow" aria-label="下一条精选" @click="stepSpotlight(1)">
                          <ChevronRight :size="15" />
                        </button>
                      </div>
                    </div>
                  </div>
                </section>

                <!-- 统一多列内容流（文章与视频同高对齐） -->
                <template v-for="entry in displayItems" :key="entry.key">
                  <VideoFeedCard
                    v-if="entry.kind === 'video'"
                    :video="entry.video"
                    :author-name="entry.video.authorName || videoNames[entry.video.authorId]"
                    :to="videoDetailRoute(entry.video)"
                    disable-hover-preview
                    :show-type-badge="activeChannel === 'all'"
                    :recommendation-reason="entry.recommendationReason"
                    :allow-feedback="isLogin && isRecommendMode"
                    :feedback-busy="!!feedbackBusy"
                    @select="rememberVideoReturn"
                    @feedback="(kind) => videoRecommendationFeedback(entry.video.id, kind)"
                  />

                  <article
                    v-else
                    class="article-card"
                    :class="[
                      `tone-${entry.tone}`,
                      { 'is-menu-open': feedbackMenuId === articleIdOf(entry.article) }
                    ]"
                    tabindex="0"
                    role="link"
                    @keydown.enter="viewArticle(articleIdOf(entry.article))"
                    @click="viewArticle(articleIdOf(entry.article))"
                  >
                    <div class="cover-wrapper">
                      <img
                        v-if="hasArticleCover(entry.article)"
                        v-lazyload="{
                          src: getThumbUrl(getImageUrl(entry.article.coverImage || entry.article.cover)) || getImageUrl(entry.article.coverImage || entry.article.cover),
                          fallback: getImageUrl(entry.article.coverImage || entry.article.cover)
                        }"
                        :alt="entry.article.title"
                        class="article-cover"
                        draggable="false"
                        @error="handleCoverError($event, entry.article.coverImage || entry.article.cover)"
                      >
                      <CoverPlaceholder
                        v-else
                        class="no-cover-placeholder"
                        :title="stripHtmlTags(entry.article.title)"
                        :label="categoryLabel(entry.article)"
                      />

                      <div class="card-top-right" @click.stop @keydown.stop>
                        <span v-if="(entry.article.requiredLevel || 0) > 0" class="reading-level-badge">
                          {{ entry.article.readableNow === false ? `需 L${entry.article.requiredLevel}` : `L${entry.article.requiredLevel}` }}
                        </span>
                        <span v-if="isLogin && currentSort === 'recommend'" class="card-menu">
                          <el-dropdown
                            trigger="click"
                            @command="(kind: string) => recommendationFeedback(articleIdOf(entry.article), kind)"
                            @visible-change="(open: boolean) => { feedbackMenuId = open ? articleIdOf(entry.article) : '' }"
                          >
                            <button
                              type="button"
                              class="card-more"
                              :disabled="!!feedbackBusy"
                              :aria-label="`调整《${entry.article.title}》的推荐`"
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
                        </span>
                      </div>

                      <div class="feed-cover-mask">
                        <span class="feed-metric">
                          <svg viewBox="0 0 18 18" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
                            <path d="M2 9s2.7-4.5 7-4.5S16 9 16 9s-2.7 4.5-7 4.5S2 9 2 9Z" />
                            <circle cx="9" cy="9" r="2" />
                          </svg>
                          <span>{{ formatNumber(entry.article.viewCount || 0) }}</span>
                        </span>
                        <span class="feed-kind-label">{{ cardKicker(entry.article) }}</span>
                      </div>
                    </div>

                    <div class="article-info">
                      <h3 class="article-title" :title="entry.article.title">{{ entry.article.title }}</h3>
                      <div class="article-byline">
                        <span v-if="(entry.article.likeCount || 0) >= 10" class="bili-warm-tag">高赞</span>
                        <span v-if="cardAuthor(entry.article)" class="byline-author">
                          <SpaceAvatar
                            :src="entry.article.authorAvatar"
                            :name="cardAuthor(entry.article)"
                            :user-id="entry.article.userId ?? entry.article.authorId"
                            class="byline-avatar"
                          />
                          <span class="byline-name">{{ cardAuthor(entry.article) }}</span>
                        </span>
                        <span v-if="cardAuthor(entry.article) && cardBylineTail(entry.article)" class="byline-sep">·</span>
                        <span v-if="cardBylineTail(entry.article)" class="byline-cat">{{ cardBylineTail(entry.article) }}</span>
                        <span class="card-arrow" aria-hidden="true" style="--space-icon-size: 20px"><SpaceIcon site name="link">↗</SpaceIcon></span>
                      </div>
                    </div>
                  </article>
                </template>
              </div>
            </div>

            <!-- B 站式右侧贴边竖排「换一换」按钮 -->
            <button
              v-if="showRefreshRail"
              type="button"
              class="bili-side-refresh"
              :disabled="isActiveLoading"
              :aria-busy="refreshingRecommendation"
              @click="refreshRecommendation"
            >
              <RefreshCw :size="14" :class="{ spin: refreshingRecommendation }" />
              <span>换一换</span>
            </button>
          </div>

          <!-- 分页 -->
          <div v-if="activeChannel !== 'videos' && !useUnifiedFeed && currentSort !== 'recommend' && totalPages > 1" class="pagination">
            <button
              type="button"
              class="page-btn"
              :disabled="currentPage === 1"
              @click="changePage(currentPage - 1)"
            >
              上一页
            </button>
            <span class="page-info">{{ currentPage }} / {{ totalPages || 1 }}</span>
            <button
              type="button"
              class="page-btn"
              :disabled="currentPage >= totalPages"
              @click="changePage(currentPage + 1)"
            >
              下一页
            </button>
          </div>
          <nav
            v-else-if="activeChannel === 'videos' && !isActiveLoading && !isFeedError && (videoPage > 1 || activeVideoMore)"
            class="pagination"
            aria-label="视频分页"
          >
            <button
              type="button"
              class="page-btn"
              :disabled="videoPage <= 1"
              @click="changeVideoPage(videoPage - 1)"
            >
              上一页
            </button>
            <span class="page-info">第 {{ videoPage }} 页</span>
            <button
              type="button"
              class="page-btn"
              :disabled="!activeVideoMore"
              @click="changeVideoPage(videoPage + 1)"
            >
              下一页
            </button>
          </nav>
        </div>
      </div>
    </div>
  </div>
  <RecommendationPreferences v-model="showRecommendationPreferences" @changed="onPreferencesChanged" />
</template>

<script setup lang="ts">
import { useAuthDialog } from '@/composables/useAuthDialog'
import RecommendationPreferences from '@/components/RecommendationPreferences.vue'
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useRouter, useRoute, type LocationQueryRaw } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ChevronLeft, ChevronRight, Film, Flame, RefreshCw, Sparkles, Upload } from '@lucide/vue'
import HomeBanner from '@/components/HomeBanner.vue'
import VideoFeedCard from '@/components/VideoFeedCard.vue'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import request from '@/utils/request'
import { latestRequest } from '@/utils/latestRequest'
import { articleCoverUrl, DEFAULT_ARTICLE_COVER, getThumbUrl } from '@/utils/image'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import { eventBus, EVENT_AUTH_EXPIRED, EVENT_AUTH_CHANGED } from '@/utils/eventBus'
import { notificationRefresh } from '@/utils/notification'
import { runtime, topics as videoTopics, type ChannelVideo, type VideoPage } from '@/utils/videoChannel'
import {
  formatFeedDate,
  mapUnifiedFeedItems,
  UNIFIED_FEED_PAGE_SIZE,
  type RecommendationFeedbackKind,
  type UnifiedFeedEntry,
  type UnifiedFeedPage,
  type UnifiedFeedType,
} from '@/utils/unifiedFeed'
import '@/styles/home-studio.css'

type FeedChannel = 'all' | 'articles' | 'videos'
type FeedEntry = UnifiedFeedEntry

const router = useRouter()
const route = useRoute()

const showAuthDialog = useAuthDialog(mode => handleLoginSuccess(mode === 'register' ? '注册成功，已自动登录' : '登录成功'))
let redirectPath = ''
function openAuthDialog(mode: 'login' | 'register' = 'login', redirect = '') {
  redirectPath = redirect
  showAuthDialog(mode)
}

function parseChannel(tab: unknown): FeedChannel {
  if (tab === 'videos') return 'videos'
  if (tab === 'articles') return 'articles'
  return 'all'
}

const activeChannel = ref<FeedChannel>(parseChannel(route.query.tab))

// 文章状态
const loading = ref(false)
const articlesLoaded = ref(false)
const refreshingRecommendation = ref(false)
const articleLoadFailed = ref(false)
const recommendationUnavailable = ref(false)
const articleRequests = latestRequest()
const articles = ref<any[]>([])
const currentSort = ref('recommend')
const showRecommendationPreferences = ref(false)
const feedbackBusy = ref('')
const feedbackMenuId = ref('')
const readableOnly = ref(false)
const currentPage = ref(1)
const totalPages = ref(0)
const isLogin = ref(false)
const nickName = ref('')
const avatar = ref('')
const userStats = ref({
  followingCount: 0,
  followerCount: 0,
  articleCount: 0
})

// 统一推荐流状态（仅在无搜索词、无分类/主题筛选的推荐模式启用）
const unifiedRequests = latestRequest()
const unifiedItems = ref<UnifiedFeedEntry[]>([])
const unifiedPage = ref(1)
const unifiedMore = ref(false)
const unifiedLoading = ref(false)
const unifiedLoaded = ref(false)
const unifiedError = ref(false)

// 视频状态（用于非统一推荐的筛选/搜索/最新/最热列表）
const videoRequests = latestRequest()
const videoItems = ref<ChannelVideo[]>([])
const videoNames = ref<Record<string, string>>({})
const videoMore = ref(false)
const videoLoading = ref(false)
const videosLoaded = ref(false)
const videoError = ref(false)

// 焦点轮播状态
const spotlightIndex = ref(0)
const pauseCarousel = ref(false)
let carouselTimer: number | undefined

// 分类与筛选
const categories = ref<any[]>([])
const selectedCategoryId = ref<number | null>(null)

const videoQuery = computed(() =>
  String(route.query.vq || '')
    .trim()
    .slice(0, 100),
)
const videoTopic = computed(() => videoTopics.find((name) => name === route.query.vtopic) || '')
const videoSort = computed<'recommend' | 'latest' | 'popular'>(() =>
  route.query.vsort === 'latest'
    ? 'latest'
    : route.query.vsort === 'popular'
      ? 'popular'
      : 'recommend',
)
const videoPage = computed(() =>
  Math.max(1, Math.min(Math.floor(Number(route.query.vpage) || 1), 10000)),
)
const videoFilterKey = computed(() =>
  JSON.stringify([videoQuery.value, videoTopic.value, videoSort.value, videoPage.value]),
)

const sortTabs = [
  { label: '推荐', value: 'recommend' },
  { label: '最新发布', value: 'latest' },
  { label: '最热门', value: 'hottest' },
  { label: '点赞最多', value: 'liked' }
]
const videoSortTabs = [
  { label: '推荐', value: 'recommend' as const },
  { label: '最新发布', value: 'latest' as const },
  { label: '最多播放', value: 'popular' as const }
]

function updateVideoQuery(patch: Record<string, string | undefined>, pageNum = 1) {
  const query: LocationQueryRaw = {
    ...route.query,
    tab: 'videos',
    ...patch,
    vpage: pageNum === 1 ? undefined : String(pageNum),
  }
  for (const key of ['vq', 'vtopic', 'vsort', 'vpage'] as const) {
    if (!query[key]) delete query[key]
  }
  void router.replace({ query })
}

function setVideoTopic(name: string) {
  const next = videoTopic.value === name ? '' : name
  updateVideoQuery({ vtopic: next || undefined }, 1)
}

function setVideoSort(next: 'recommend' | 'latest' | 'popular') {
  updateVideoQuery({ vsort: next === 'recommend' ? undefined : next }, 1)
}

function changeVideoPage(pageNum: number) {
  updateVideoQuery({}, pageNum)
}

function clearVideoQuery() {
  updateVideoQuery({ vq: undefined }, 1)
}

function resetVideoFilters() {
  updateVideoQuery({ vq: undefined, vtopic: undefined }, 1)
}

function jumpQuickFeed(mode: 'recommend' | 'hot') {
  if (mode === 'recommend') {
    if (activeChannel.value === 'videos') {
      setVideoSort('recommend')
    } else if (currentSort.value !== 'recommend') {
      changeSortType('recommend')
    }
    return
  }
  if (activeChannel.value === 'videos') {
    setVideoSort('popular')
  } else {
    changeSortType('hottest')
  }
}

const isRecommendMode = computed(() =>
  activeChannel.value === 'videos'
    ? videoSort.value === 'recommend'
    : currentSort.value === 'recommend',
)

const useUnifiedFeed = computed(() => {
  if (activeChannel.value === 'videos') {
    return videoSort.value === 'recommend' && !videoQuery.value && !videoTopic.value
  }
  return currentSort.value === 'recommend' && selectedCategoryId.value === null
})

const unifiedFeedType = computed<UnifiedFeedType>(() => {
  if (activeChannel.value === 'articles') return 'article'
  if (activeChannel.value === 'videos') return 'video'
  return 'all'
})

const isActiveLoading = computed(() => {
  if (useUnifiedFeed.value) return unifiedLoading.value
  return activeChannel.value === 'videos' ? videoLoading.value : loading.value
})

const activeVideoMore = computed(() => (useUnifiedFeed.value ? unifiedMore.value : videoMore.value))

function clearUnifiedFeed() {
  unifiedRequests.cancel()
  unifiedItems.value = []
  unifiedLoaded.value = false
  unifiedPage.value = 1
  unifiedMore.value = false
  unifiedError.value = false
}

function reloadActiveFeed(resetPage = true) {
  if (useUnifiedFeed.value) {
    if (resetPage) {
      clearUnifiedFeed()
      if (activeChannel.value === 'videos' && videoPage.value !== 1) {
        updateVideoQuery({}, 1)
        return
      }
    }
    const targetPage = resetPage ? 1 : activeChannel.value === 'videos' ? videoPage.value : unifiedPage.value
    void loadUnifiedFeed(targetPage, false)
    return
  }
  if (activeChannel.value === 'videos') {
    void loadVideos()
    return
  }
  if (resetPage) currentPage.value = 1
  void loadArticles(resetPage ? 1 : currentPage.value, false)
  if (activeChannel.value === 'all') void loadVideos()
}

function switchChannel(channel: FeedChannel) {
  if (activeChannel.value === channel) return
  activeChannel.value = channel
  recommendationUnavailable.value = false
  clearUnifiedFeed()
  currentPage.value = 1
  const query: LocationQueryRaw = { ...route.query }
  if (channel === 'all') {
    delete query.tab
    for (const key of ['vq', 'vtopic', 'vsort', 'vpage'] as const) delete query[key]
  } else if (channel === 'articles') {
    query.tab = 'articles'
    for (const key of ['vq', 'vtopic', 'vsort', 'vpage'] as const) delete query[key]
  } else {
    query.tab = 'videos'
    delete query.vpage
  }
  void router.replace({ query })
  if (channel !== 'videos' && !categories.value.length) void loadCategories()
  reloadActiveFeed(true)
}

watch(() => route.query.tab, (tab) => {
  if (route.path !== '/') return
  const next = parseChannel(tab)
  if (next === activeChannel.value) return
  activeChannel.value = next
  recommendationUnavailable.value = false
  clearUnifiedFeed()
  currentPage.value = 1
  if (next !== 'videos' && !categories.value.length) void loadCategories()
  reloadActiveFeed(true)
})

watch(videoFilterKey, () => {
  if (route.path !== '/') return
  if (activeChannel.value !== 'videos') return
  if (useUnifiedFeed.value) {
    void loadUnifiedFeed(videoPage.value, false)
  } else {
    void loadVideos()
  }
})

const categoryNames = computed(() => {
  const names = new Map<string, string>()
  for (const category of categories.value) {
    names.set(String(category.categoryId), category.categoryName)
    for (const child of category.children || []) names.set(String(child.categoryId), child.categoryName)
  }
  return names
})

function categoryLabel(article: any): string {
  return article.categoryId ? categoryNames.value.get(String(article.categoryId)) || '' : ''
}

function cardKicker(article: any): string {
  if (currentSort.value === 'recommend' && article.recommendationReason) return article.recommendationReason
  if (activeChannel.value === 'all') return '文章'
  return categoryLabel(article) || '文章'
}

function cardBylineTail(article: any): string {
  const date = formatFeedDate(article.publishedAt)
  const cat = categoryLabel(article)
  if (cat && date) return `${cat} · ${date}`
  return cat || date || '文章'
}

function cardAuthor(article: any): string {
  return String(article.authorName || article.nickName || '').trim()
}

function articleIdOf(article: { articleId?: string; id?: string }): string {
  return String(article.articleId || article.id || '')
}

const getImageUrl = (url?: string | null) => articleCoverUrl(url || undefined, DEFAULT_ARTICLE_COVER)

function hasArticleCover(article: any): boolean {
  const url = getImageUrl(article.coverImage || article.cover)
  return Boolean(url && url !== DEFAULT_ARTICLE_COVER)
}

const visibleMixedVideos = computed(() => {
  if (currentPage.value > 1) return []
  if (selectedCategoryId.value === null) return videoItems.value
  const selectedName = categoryNames.value.get(String(selectedCategoryId.value)) || ''
  if (!selectedName) return []
  const target = selectedName.toLowerCase()
  return videoItems.value.filter((v) => {
    const topic = v.topic.toLowerCase()
    return target.includes(topic) || topic.includes(target)
  })
})

const displayItems = computed<FeedEntry[]>(() => {
  if (useUnifiedFeed.value) {
    return unifiedItems.value
  }

  if (activeChannel.value === 'videos') {
    return videoItems.value.map((video) => ({
      kind: 'video',
      key: 'v:' + video.id,
      video,
    }))
  }

  const articleEntries: FeedEntry[] = articles.value.map((article, idx) => ({
    kind: 'article',
    key: 'a:' + String(article.articleId || article.id),
    article,
    tone: idx % 3,
  }))

  if (activeChannel.value === 'articles') return articleEntries

  const vids = visibleMixedVideos.value
  if (!vids.length) return articleEntries
  if (!articleEntries.length) {
    return vids.map((video) => ({ kind: 'video', key: 'v:' + video.id, video }))
  }

  const merged: FeedEntry[] = []
  let vIdx = 0
  for (let i = 0; i < articleEntries.length; i++) {
    merged.push(articleEntries[i])
    if (vIdx < vids.length && (i === 0 || (i + 1) % 3 === 0)) {
      const video = vids[vIdx++]
      merged.push({ kind: 'video', key: 'v:' + video.id, video })
    }
  }
  while (vIdx < vids.length) {
    const video = vids[vIdx++]
    merged.push({ kind: 'video', key: 'v:' + video.id, video })
  }
  return merged
})

const showSpotlight = computed(
  () =>
    activeChannel.value === 'all' &&
    (useUnifiedFeed.value ? unifiedPage.value === 1 : currentPage.value === 1) &&
    selectedCategoryId.value === null &&
    !readableOnly.value &&
    displayItems.value.length >= 2,
)

const spotlightSlides = computed<FeedEntry[]>(() => {
  if (!showSpotlight.value) return []
  if (useUnifiedFeed.value) {
    return displayItems.value.slice(0, 5)
  }
  // 非统一推荐时错开右侧首卡
  const videos = displayItems.value.filter((e) => e.kind === 'video')
  const arts = displayItems.value.filter((e) => e.kind === 'article')
  const combined: FeedEntry[] = []
  if (arts.length > 1) combined.push(arts[1])
  if (videos.length) combined.push(videos[0])
  if (arts.length) combined.push(arts[0])
  for (const a of arts.slice(2)) combined.push(a)
  for (const v of videos.slice(1)) combined.push(v)
  return combined.slice(0, 5)
})

const activeSpotlight = computed(() => {
  const list = spotlightSlides.value
  if (!list.length) return null
  return list[spotlightIndex.value % list.length]
})

watch(spotlightSlides, (list) => {
  if (spotlightIndex.value >= list.length) spotlightIndex.value = 0
})

function stepSpotlight(delta: number) {
  const len = spotlightSlides.value.length
  if (!len) return
  spotlightIndex.value = (spotlightIndex.value + delta + len) % len
}

function spotlightTitle(entry: FeedEntry): string {
  return entry.kind === 'video' ? entry.video.title : entry.article.title
}

function openSpotlight(entry: FeedEntry) {
  if (entry.kind === 'video') {
    rememberVideoReturn()
    void router.push(videoDetailRoute(entry.video))
  } else {
    viewArticle(articleIdOf(entry.article))
  }
}

const showRefreshRail = computed(
  () =>
    !isFeedLoading.value &&
    displayItems.value.length > 0 &&
    (useUnifiedFeed.value || (activeChannel.value !== 'videos' && currentSort.value === 'recommend')),
)

const showSpotlightSkeleton = computed(
  () =>
    activeChannel.value === 'all' &&
    (useUnifiedFeed.value ? unifiedPage.value === 1 : currentPage.value === 1) &&
    selectedCategoryId.value === null &&
    !readableOnly.value,
)

const isFeedLoading = computed(() => {
  if (useUnifiedFeed.value) return !unifiedLoaded.value && unifiedLoading.value
  if (activeChannel.value === 'videos') return !videosLoaded.value && videoLoading.value
  if (activeChannel.value === 'articles') return !articlesLoaded.value && loading.value
  return (!articlesLoaded.value && loading.value) || (!videosLoaded.value && videoLoading.value)
})

const isFeedError = computed(() => {
  if (useUnifiedFeed.value) return unifiedError.value && displayItems.value.length === 0
  if (activeChannel.value === 'videos') return videoError.value && videoItems.value.length === 0
  if (activeChannel.value === 'articles') return articleLoadFailed.value && articles.value.length === 0
  return articleLoadFailed.value && displayItems.value.length === 0
})

const emptyStateMessage = computed(() => {
  if (activeChannel.value === 'videos') {
    return videoQuery.value || videoTopic.value || videoPage.value > 1
      ? '没有找到匹配的视频'
      : '暂时还没有公开视频'
  }
  return readableOnly.value ? '当前筛选下暂无可读文章' : '暂无内容'
})

function retryActiveFeed() {
  if (useUnifiedFeed.value) {
    const page = activeChannel.value === 'videos' ? videoPage.value : unifiedPage.value
    void loadUnifiedFeed(page, false)
    return
  }
  if (activeChannel.value === 'videos') void loadVideos()
  else {
    void loadArticles()
    if (activeChannel.value === 'all' && videoError.value) void loadVideos()
  }
}

function videoDetailRoute(video: ChannelVideo) {
  const matchSec =
    video.matchStartSec != null && Number.isFinite(video.matchStartSec) && video.matchStartSec >= 0
      ? String(video.matchStartSec)
      : undefined
  if (activeChannel.value !== 'videos' && matchSec === undefined) {
    return `/video/${encodeURIComponent(video.id)}`
  }
  const query: Record<string, string | undefined> =
    activeChannel.value === 'videos'
      ? {
          tab: 'videos',
          vq: videoQuery.value || undefined,
          vtopic: videoTopic.value || undefined,
          vsort: videoSort.value,
          vpage: String(videoPage.value),
          t: matchSec,
        }
      : { t: matchSec }
  return {
    name: 'VideoDetail',
    params: { id: video.id },
    query: Object.values(query).some((v) => v !== undefined) ? query : undefined,
  }
}

function rememberVideoReturn() {
  try {
    sessionStorage.setItem(
      'video-return',
      JSON.stringify({ query: videoFilterKey.value, y: window.scrollY }),
    )
  } catch {
    /* optional */
  }
}

async function loadVideoAuthors(list: ChannelVideo[], run: ReturnType<typeof videoRequests.begin>) {
  const ids = [...new Set(list.map((v) => v.authorId).filter(Boolean))].join(',')
  if (!ids) return
  try {
    const result = await request.get<Record<string, string>>('/user/space/names', {
      params: { ids },
      signal: run.signal,
    })
    if (run.isCurrent()) videoNames.value = result.data || {}
  } catch {
    // Metadata is optional.
  }
}

async function loadVideos() {
  const run = videoRequests.begin()
  videoLoading.value = true
  videoError.value = false
  try {
    const effectiveSort =
      activeChannel.value === 'videos'
        ? videoSort.value
        : currentSort.value === 'recommend'
          ? 'recommend'
          : currentSort.value === 'hottest' || currentSort.value === 'liked'
            ? 'popular'
            : 'latest'
    const { data } = await request.get<VideoPage>('/media/videos', {
      params: {
        q: activeChannel.value === 'videos' ? videoQuery.value : '',
        topic: activeChannel.value === 'videos' ? videoTopic.value : '',
        sort: effectiveSort,
        page: activeChannel.value === 'videos' ? videoPage.value : 1,
      },
      signal: run.signal,
    })
    if (!run.isCurrent()) return
    const items = Array.isArray(data?.items) ? data.items : []
    await Promise.race([
      loadVideoAuthors(items, run),
      new Promise<void>((resolve) => window.setTimeout(resolve, 600)),
    ])
    if (!run.isCurrent()) return
    videoItems.value = items
    videoMore.value = Boolean(data?.more)
    videosLoaded.value = true
  } catch {
    if (run.isCurrent()) videoError.value = true
  } finally {
    if (run.isCurrent()) videoLoading.value = false
  }
  await nextTick()
  if (!run.isCurrent() || activeChannel.value !== 'videos') return
  try {
    const saved = JSON.parse(sessionStorage.getItem('video-return') || 'null')
    sessionStorage.removeItem('video-return')
    if (saved?.query === videoFilterKey.value) window.scrollTo(0, saved.y)
  } catch {
    /* optional */
  }
}

async function loadUnifiedFeed(page = 1, refresh = false) {
  articleRequests.cancel()
  videoRequests.cancel()
  const run = unifiedRequests.begin()
  const feedType = unifiedFeedType.value
  const channel = activeChannel.value
  unifiedLoading.value = true
  refreshingRecommendation.value = refresh
  if (!refresh) unifiedError.value = false

  async function fetchFeedPage(pageNumber: number) {
    const { data } = await request.get<UnifiedFeedPage>('/recommendation/feed', {
      params: { type: feedType, page: pageNumber, size: UNIFIED_FEED_PAGE_SIZE },
      signal: run.signal,
    })
    if (!Array.isArray(data?.items)) throw new Error('统一推荐响应格式不正确')
    return data
  }

  try {
    let targetPage = Math.max(1, Math.min(page, 1000))
    let data = await fetchFeedPage(targetPage)
    if (!run.isCurrent()) return
    if (targetPage > 1 && data.items.length === 0) {
      targetPage = 1
      data = await fetchFeedPage(1)
      if (!run.isCurrent()) return
    }
    unifiedItems.value = mapUnifiedFeedItems(data.items)
    unifiedPage.value = targetPage
    unifiedMore.value = Boolean(data.more)
    unifiedLoaded.value = true
    unifiedError.value = false
    recommendationUnavailable.value = false
  } catch {
    if (!run.isCurrent()) return
    if (refresh && unifiedItems.value.length) {
      ElMessage.warning('换一批失败，请重试')
    } else if (!refresh) {
      // 统一推荐不可用时自动降级到最新发布列表
      recommendationUnavailable.value = true
      unifiedLoading.value = false
      refreshingRecommendation.value = false
      if (channel === 'videos') {
        updateVideoQuery({ vsort: 'latest' }, 1)
      } else {
        currentSort.value = 'latest'
        currentPage.value = 1
        void loadArticles(1, false)
        if (channel === 'all') void loadVideos()
      }
      return
    } else {
      unifiedError.value = true
    }
  } finally {
    if (run.isCurrent()) {
      unifiedLoading.value = false
      refreshingRecommendation.value = false
    }
  }
  if (!run.isCurrent() || channel !== 'videos') return
  await nextTick()
  if (!run.isCurrent() || activeChannel.value !== 'videos') return
  try {
    const saved = JSON.parse(sessionStorage.getItem('video-return') || 'null')
    sessionStorage.removeItem('video-return')
    if (saved?.query === videoFilterKey.value) window.scrollTo(0, saved.y)
  } catch {
    /* optional */
  }
}

async function recommendationFeedback(id: string, kind: string) {
  if (feedbackBusy.value) return
  feedbackBusy.value = 'a:' + id
  try {
    await request.put(`/recommendation/feedback/${id}`, { kind })
    ElMessage.success('推荐偏好已更新')
    reloadActiveFeed(true)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反馈失败，请重试')
  } finally {
    feedbackBusy.value = ''
  }
}

async function videoRecommendationFeedback(id: string, kind: RecommendationFeedbackKind) {
  if (feedbackBusy.value) return
  feedbackBusy.value = 'v:' + id
  try {
    await request.put(`/recommendation/feedback/videos/${id}`, { kind })
    ElMessage.success('推荐偏好已更新')
    reloadActiveFeed(true)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '反馈失败，请重试')
  } finally {
    feedbackBusy.value = ''
  }
}

function onPreferencesChanged() {
  reloadActiveFeed(true)
}

let articleAccount: string | null = null
function init() {
  const token = localStorage.getItem('token')
  const storedNickName = localStorage.getItem('nickName')
  const storedAvatar = localStorage.getItem('avatar')

  isLogin.value = !!token
  articleAccount = token ? localStorage.getItem('userId') : null

  if (isLogin.value) {
    nickName.value = storedNickName || ''
    avatar.value = storedAvatar || ''
  } else {
    nickName.value = ''
    avatar.value = ''
  }
}

function handleAuthChanged() {
  const previousAccount = articleAccount
  const wasLoggedIn = isLogin.value
  init()
  if (articleAccount === previousAccount && isLogin.value === wasLoggedIn) return
  if (recommendationUnavailable.value) {
    currentSort.value = 'recommend'
    if (activeChannel.value === 'videos' && videoSort.value !== 'recommend') {
      updateVideoQuery({ vsort: undefined }, 1)
    }
  }
  recommendationUnavailable.value = false
  clearUnifiedFeed()
  articles.value = []
  articlesLoaded.value = false
  videoItems.value = []
  videosLoaded.value = false
  totalPages.value = 0
  currentPage.value = 1
  reloadActiveFeed(true)
}

function handleAuthExpired() {
  handleAuthChanged()
  openAuthDialog()
}

watch(() => route.query, query => {
  if (route.path !== '/') return
  const register = query.register === 'true'
  if (!register && query.login !== 'true') return
  openAuthDialog(register ? 'register' : 'login', typeof query.redirect === 'string' ? query.redirect : '')
  const remainingQuery = { ...query }
  delete remainingQuery.login
  delete remainingQuery.register
  delete remainingQuery.redirect
  void router.replace({ path: '/', query: remainingQuery, hash: route.hash })
}, { immediate: true })

onMounted(() => {
  init()
  eventBus.on(EVENT_AUTH_EXPIRED, handleAuthExpired)
  eventBus.on(EVENT_AUTH_CHANGED, handleAuthChanged)
  if (activeChannel.value !== 'videos') {
    void loadCategories()
  }
  reloadActiveFeed(false)
  if (isLogin.value) void loadUserInfo()

  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    carouselTimer = window.setInterval(() => {
      if (!pauseCarousel.value && spotlightSlides.value.length > 1) {
        stepSpotlight(1)
      }
    }, 5500)
  }
})

onUnmounted(() => {
  window.clearInterval(carouselTimer)
  eventBus.off(EVENT_AUTH_EXPIRED, handleAuthExpired)
  eventBus.off(EVENT_AUTH_CHANGED, handleAuthChanged)
  unifiedRequests.cancel()
  articleRequests.cancel()
  videoRequests.cancel()
})

async function loadArticles(page = currentPage.value, refresh = false) {
  const run = articleRequests.begin()
  loading.value = true
  refreshingRecommendation.value = refresh
  if (!refresh) articleLoadFailed.value = false
  const recommend = currentSort.value === 'recommend'
  const filters = { size: 12, readableOnly: readableOnly.value, categoryId: selectedCategoryId.value ?? undefined }
  async function fetchPage(sort: string, pageNumber: number) {
    const endpoint = sort === 'recommend' ? '/article/recommend' : '/article/list'
    const { data } = await request.get(endpoint, { params: { ...filters, page: pageNumber, sort }, signal: run.signal })
    if (!Array.isArray(data?.records)) throw new Error('文章列表响应格式不正确')
    return data
  }
  try {
    let data
    try {
      data = await fetchPage(currentSort.value, page)
      if (!run.isCurrent()) return
      if (recommend && page > 1 && data.records.length === 0) {
        page = 1
        data = await fetchPage('recommend', page)
      }
    } catch (error) {
      if (!run.isCurrent()) return
      if (!recommend || (refresh && articles.value.length)) throw error
      page = 1
      data = await fetchPage('latest', page)
      if (!run.isCurrent()) return
      currentSort.value = 'latest'
      recommendationUnavailable.value = true
    }
    if (!run.isCurrent()) return
    articles.value = data.records
    articlesLoaded.value = true
    currentPage.value = page
    totalPages.value = data.pages || 1
    articleLoadFailed.value = false
  } catch {
    if (run.isCurrent()) {
      if (refresh && articles.value.length) {
        ElMessage.warning('换一批失败，请重试')
      } else {
        articleLoadFailed.value = true
        totalPages.value = 0
      }
    }
  } finally {
    if (run.isCurrent()) {
      loading.value = false
      refreshingRecommendation.value = false
    }
  }
}

function refreshRecommendation() {
  if (isActiveLoading.value) return
  if (useUnifiedFeed.value) {
    if (activeChannel.value === 'videos') {
      const nextPage = unifiedMore.value ? videoPage.value + 1 : 1
      if (nextPage === videoPage.value) {
        void loadUnifiedFeed(1, true)
      } else {
        updateVideoQuery({}, nextPage)
      }
      return
    }
    const nextPage = unifiedMore.value ? unifiedPage.value + 1 : 1
    void loadUnifiedFeed(nextPage, true)
    return
  }
  const nextPage = currentPage.value < totalPages.value ? currentPage.value + 1 : 1
  void loadArticles(nextPage, true)
}

function changeReadableFilter() {
  currentPage.value = 1
  if (!useUnifiedFeed.value) {
    void loadArticles()
  }
}

async function loadUserInfo() {
  try {
    const userId = localStorage.getItem('userId')
    if (!userId) return
    const response = await request.get(`/user/space/${userId}`)
    if (response.code === 200 && response.data) {
      if (response.data.nickName) {
        nickName.value = response.data.nickName
        localStorage.setItem('nickName', response.data.nickName)
      }
      if (response.data.avatar) {
        avatar.value = response.data.avatar
        localStorage.setItem('avatar', response.data.avatar)
      }
      userStats.value = {
        followingCount: response.data.followingCount || 0,
        followerCount: response.data.followerCount || 0,
        articleCount: response.data.articleCount || 0
      }
    }
  } catch (error) {
    console.error('加载用户信息失败:', error)
  }
}

async function loadCategories() {
  try {
    const response = await request.get('/category/list')
    if (response.code === 200) {
      categories.value = response.data || []
    }
  } catch (error) {
    console.error('获取分类失败:', error)
  }
}

function filterByCategory(categoryId: number | null) {
  if (selectedCategoryId.value === categoryId && !isFeedError.value) return
  selectedCategoryId.value = categoryId
  currentPage.value = 1
  if (useUnifiedFeed.value) {
    reloadActiveFeed(true)
  } else {
    void loadArticles(1, false)
    if (activeChannel.value === 'all' && !videosLoaded.value) void loadVideos()
  }
}

function changeSortType(sort: string) {
  if (currentSort.value === sort && !isFeedError.value) return
  recommendationUnavailable.value = false
  currentSort.value = sort
  currentPage.value = 1
  if (useUnifiedFeed.value) {
    reloadActiveFeed(true)
  } else {
    void loadArticles(1, false)
    if (activeChannel.value === 'all') void loadVideos()
  }
}

function changePage(page: number) {
  currentPage.value = page
  void loadArticles()
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function viewArticle(articleId: string) {
  if (window.innerWidth <= 768) {
    void router.push(`/article/${articleId}`)
  } else {
    window.open(`/article/${articleId}`, '_blank')
  }
}

function formatNumber(num: number) {
  if (num >= 10000) {
    return (num / 10000).toFixed(1) + '万'
  }
  return num
}

watch(notificationRefresh, ({ received }) => {
  if (!received || route.path === '/notifications') return
  ElMessage({
    message: '你有新的通知',
    type: 'info',
    duration: 3000,
    showClose: true
  })
})

function handleLoginSuccess(message = '登录成功') {
  if (isLogin.value) void loadUserInfo()
  ElMessage.success(message)
  if (redirectPath) {
    const path = redirectPath
    redirectPath = ''
    void router.push(path)
  }
}

function handleCoverError(e: Event, originalCover?: string | null) {
  const target = e.target as HTMLImageElement
  const currentSrc = target.src
  if (currentSrc.includes('/thumbnails/') && originalCover) {
    target.src = getImageUrl(originalCover)
    return
  }
  target.src = 'data:image/svg+xml,%3Csvg width="300" height="180" xmlns="http://www.w3.org/2000/svg"%3E%3Crect width="300" height="180" fill="%23f0f2f5"/%3E%3Ctext x="150" y="90" font-family="Arial" font-size="24" fill="%23999" text-anchor="middle" dominant-baseline="middle"%3EEasyJob%3C/text%3E%3C/svg%3E'
}

function stripHtmlTags(str: string): string {
  if (!str) return ''
  return str.replace(/<[^>]*>/g, '')
}
</script>

<style scoped src="./Home.scoped.css"></style>

<style>
.modern-dialog .el-dialog {
  border-radius: 15px;
  overflow: hidden;
  box-shadow: 0 10px 40px rgba(0, 0, 0, 0.15);
}

.modern-dialog .el-dialog__header {
  padding: 0;
  margin: 0;
  height: 0;
}

.modern-dialog .el-dialog__body {
  padding: 0;
}

.modern-dialog .el-dialog__headerbtn {
  top: 12px;
  right: 12px;
  width: 32px;
  height: 32px;
  font-size: 18px;
  z-index: 10;
  background: rgba(0, 0, 0, 0.05);
  border-radius: 50%;
  transition: all 0.2s;
}

.modern-dialog .el-dialog__headerbtn:hover {
  background: rgba(0, 0, 0, 0.1);
}

.modern-dialog .el-dialog__headerbtn .el-dialog__close {
  color: var(--ej-body);
}

.modern-dialog .el-dialog__headerbtn:hover .el-dialog__close {
  color: var(--ej-ink);
}

@media (max-width: 480px) {
  .modern-dialog .el-dialog {
    width: calc(100vw - 30px) !important;
    max-width: calc(100vw - 30px) !important;
    margin: 15px auto !important;
    border-radius: 12px;
  }

  .modern-dialog .el-dialog__headerbtn {
    top: 8px;
    right: 8px;
    width: 28px;
    height: 28px;
    font-size: 16px;
  }
}
</style>

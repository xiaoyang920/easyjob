<template>
  <main
    class="watch-page"
    :class="{ 'ai-drawer-open': aiPanelOpen && aiDocked, 'ai-drawer-resizing': aiResizing }"
    :style="watchPageStyle"
  >
    <div class="watch-shell">
      <section v-if="loading" class="status-card" role="status">
        正在加载视频…
      </section>

      <div v-else-if="video" class="bili-watch-layout">
        <!-- Left Main Column -->
        <div class="bili-watch-left">
          <header class="bili-video-head">
            <h1 class="bili-video-title">{{ video.title }}</h1>

            <div class="bili-video-stats">
              <span class="stat-item">
                <PlaySquare :size="15" />
                <span>{{ formatCompactCount(video.views) }}</span>
              </span>
              <span v-if="publishedDisplay" class="stat-item">
                <Clock :size="14" />
                <span>{{ publishedDisplay }}</span>
              </span>
              <span class="stat-item">时长 {{ runtime(video.duration) }}</span>
              <span v-if="video.hls" class="stat-subtle-tag">多码率</span>
            </div>
          </header>

          <!-- Player + Attached Danmaku Bar -->
          <section class="bili-player-wrap" aria-label="视频播放器">
            <ChannelPlayer
              :key="video.id"
              ref="playerRef"
              v-model:danmaku-text="danmakuDraft"
              :video="video"
              :initial-time="initialSeekSec"
              :danmaku-list="danmakuList"
              :danmaku-busy="danmakuSending"
              :danmaku-placeholder="isLoggedIn ? '发个友善的弹幕见证当下' : '登录后发送弹幕'"
              @viewed="video.views++"
              @send-danmaku="handleSendDanmaku"
              @timeupdate="onPlayerTimeUpdate"
            />
          </section>

          <!-- Bilibili-style Horizontal Action Bar -->
          <section class="bili-toolbar" aria-label="视频操作">
            <div class="toolbar-left">
              <button type="button" class="toolbar-btn" :class="{ active: copied }" @click="handleCopy">
                <Check v-if="copied" :size="20" />
                <Share2 v-else :size="20" />
                <span>{{ copied ? '已复制链接' : '分享' }}</span>
              </button>
              <RouterLink :to="'/user-space/' + video.authorId" class="toolbar-btn">
                <UserRound :size="20" />
                <span>作者主页</span>
              </RouterLink>
              <RouterLink :to="back" class="toolbar-btn">
                <Tv :size="20" />
                <span>视频频道</span>
              </RouterLink>
            </div>
            <div class="toolbar-right">
              <button type="button" class="toolbar-quiet-btn" @click="openNotesPanel">
                <NotebookPen :size="15" />
                <span>记笔记</span>
              </button>
              <RouterLink to="/my-media" class="toolbar-quiet-link">我的媒体库</RouterLink>
            </div>
          </section>

          <!-- Open Description & Soft Pill Tags -->
          <section class="bili-desc-section" aria-label="视频简介与标签">
            <div v-if="video.summary" class="desc-text-wrap">
              <p class="desc-text" :class="{ clamped: !descExpanded && isLongSummary }">
                {{ video.summary }}
              </p>
              <button
                v-if="isLongSummary"
                type="button"
                class="desc-toggle"
                @click="descExpanded = !descExpanded"
              >
                {{ descExpanded ? '收起' : '展开更多' }}
              </button>
            </div>

            <div class="bili-tags-bar">
              <RouterLink
                :to="{ path: '/', query: { tab: 'videos', vtopic: video.topic } }"
                class="tag-chip is-topic"
              >
                <Hash :size="12" />
                <span>{{ video.topic }}</span>
              </RouterLink>
              <RouterLink
                v-for="tag in video.tags || []"
                :key="tag"
                :to="{ path: '/search', query: { keyword: tag, type: 'video' } }"
                class="tag-chip"
              >
                #{{ tag }}
              </RouterLink>
            </div>
          </section>

          <!-- Video AI Summary / Extract, Chapters & Extracted Keywords -->
          <section v-if="showAnalysisOverview" class="bili-analysis-overview" aria-label="内容摘录与章节">
            <div class="overview-head">
              <h2>{{ analysisSummaryTitle(analysis?.summaryMode) }}</h2>
              <div v-if="analysis?.modes?.length" class="overview-modes">
                <span v-for="m in analysis.modes" :key="m" class="mode-pill">
                  {{ analysisModeLabel(m) }}
                </span>
              </div>
            </div>

            <p v-if="analysis?.summary" class="overview-summary">{{ analysis.summary }}</p>

            <div v-if="analysis?.chapters?.length" class="overview-chapters" aria-label="章节跳转">
              <button
                v-for="(ch, idx) in analysis.chapters"
                :key="idx + '-' + ch.startSec"
                type="button"
                class="chapter-chip"
                @click="seekToTime(ch.startSec)"
              >
                <span class="chapter-time">{{ runtime(ch.startSec) }}</span>
                <span class="chapter-title">{{ ch.title }}</span>
              </button>
            </div>

            <div v-if="analysis?.tags?.length" class="overview-keywords">
              <span class="kw-label">识别关键词</span>
              <span v-for="kw in analysis.tags" :key="kw" class="kw-chip">{{ kw }}</span>
            </div>
          </section>

          <!-- Video Comments Section (below description & AI overview) -->
          <VideoComments
            ref="commentsRef"
            :video-id="video.id"
            :video-author-id="video.authorId"
            :is-logged-in="isLoggedIn"
            :current-user-id="currentUserId"
            :is-admin="isAdmin"
            :viewer-avatar="viewerProfile?.avatar"
            :viewer-name="viewerProfile?.nickName"
            :target-comment-id="targetCommentId"
            @request-login="openAuthDialog()"
            @video-unavailable="handleVideoRemoved"
            @report="openReportDialog"
          />
        </div>

        <!-- Right Sidebar Rail (350px, aligned with top title) -->
        <aside class="bili-watch-right">
          <!-- UP主信息区 -->
          <section class="up-card" aria-label="作者信息">
            <RouterLink :to="'/user-space/' + video.authorId" class="up-avatar-link">
              <SpaceAvatar
                class="up-avatar"
                :src="authorProfile?.avatar"
                :name="authorDisplayName"
                :user-id="video.authorId"
              />
            </RouterLink>

            <div class="up-info">
              <div class="up-name-row">
                <RouterLink
                  v-if="authorDisplayName"
                  :to="'/user-space/' + video.authorId"
                  class="up-name"
                >
                  {{ authorDisplayName }}
                </RouterLink>
                <span v-else-if="authorLoading" class="up-name-skel" aria-hidden="true" />
                <RouterLink
                  :to="'/user-space/' + video.authorId"
                  class="up-msg-link"
                >
                  <Mail :size="13" />
                  <span>{{ isOwnVideo ? '我的空间' : '发消息' }}</span>
                </RouterLink>
              </div>
              <p v-if="authorBio" class="up-bio" :title="authorBio">{{ authorBio }}</p>
              <div class="up-actions">
                <template v-if="!isOwnVideo">
                  <FollowButton
                    class="up-follow"
                    :user-id="video.authorId"
                    @changed="onFollowChanged"
                  />
                  <span v-if="authorFollowerCount !== null" class="up-fans-pill">
                    {{ formatCompactCount(authorFollowerCount) }} 粉丝
                  </span>
                </template>
                <template v-else>
                  <RouterLink :to="'/submit-video/' + video.id" class="up-btn-secondary">
                    编辑稿件
                  </RouterLink>
                  <RouterLink to="/submit-video" class="up-btn-primary">
                    投稿视频
                  </RouterLink>
                </template>
              </div>
            </div>
          </section>

          <!-- Collapsible Danmaku List Bar (Bilibili top right drawer) -->
          <section class="ai-drawer" :class="{ open: danmakuPanelOpen }" aria-label="弹幕列表">
            <button
              type="button"
              class="ai-drawer-head"
              :aria-expanded="danmakuPanelOpen"
              @click="danmakuPanelOpen = !danmakuPanelOpen"
            >
              <span class="ai-drawer-title">
                <span>弹幕列表</span>
                <span class="analysis-status-pill">{{ danmakuList.length }}</span>
              </span>
              <ChevronDown :size="16" class="drawer-chevron" />
            </button>
            <div v-if="danmakuPanelOpen" class="ai-drawer-body danmaku-drawer-body">
              <p v-if="danmakuList.length === 0" class="seg-empty">还没有弹幕，在播放器下方发一条吧</p>
              <div v-else class="dm-table">
                <div class="dm-table-head">
                  <span>时间</span>
                  <span>弹幕内容</span>
                  <span>操作</span>
                </div>
                <div class="dm-table-list">
                  <div v-for="dm in danmakuList" :key="dm.id" class="dm-row">
                    <button
                      type="button"
                      class="dm-row-time"
                      @click="seekToTime(dm.atMs / 1000)"
                    >
                      {{ runtime(dm.atMs / 1000) }}
                    </button>
                    <span class="dm-row-text" :title="dm.text">
                      <span class="dm-dot" :style="{ background: dm.color }" aria-hidden="true" />
                      <span>{{ dm.text }}</span>
                    </span>
                    <span class="dm-row-acts">
                      <button
                        v-if="canDeleteDanmaku(dm)"
                        type="button"
                        class="dm-mini-act danger"
                        :disabled="deleteDanmakuBusyId === dm.id"
                        @click="deleteDanmaku(dm)"
                      >
                        删除
                      </button>
                      <button
                        v-else-if="isLoggedIn"
                        type="button"
                        class="dm-mini-act"
                        @click="openReportDialog({ kind: 'danmaku', id: dm.id, preview: dm.text })"
                      >
                        举报
                      </button>
                    </span>
                  </div>
                </div>
              </div>
            </div>
          </section>

          <!-- 问 AI 入口按钮（点击展开可调宽右侧侧边栏） -->
          <button
            type="button"
            class="ask-video-ai-btn"
            :class="{ active: aiPanelOpen }"
            :aria-expanded="aiPanelOpen"
            aria-controls="video-ai-panel"
            @click="toggleAiPanel"
          >
            <span class="ask-ai-icon" aria-hidden="true">
              <Sparkles :size="16" />
            </span>
            <span class="ask-ai-copy">
              <span class="ask-ai-title-row">
                <span class="ask-ai-label">问 AI</span>
                <span
                  v-if="analysisStatusBadge"
                  class="analysis-status-pill"
                  :class="analysis?.status"
                >
                  {{ analysisStatusBadge }}
                </span>
              </span>
              <span class="ask-ai-sub">
                {{ aiPanelOpen ? '侧边栏已展开 · 点击收起' : '视频问答 · 字幕 · 画面识别' }}
              </span>
            </span>
            <PanelRightClose v-if="aiPanelOpen" :size="17" class="ask-ai-arrow" aria-hidden="true" />
            <PanelRightOpen v-else :size="17" class="ask-ai-arrow" aria-hidden="true" />
          </button>

          <!-- Dense Related Videos Rail -->
          <section v-if="relatedVideos.length" class="bili-related" aria-label="相关视频推荐">
            <div class="related-head">
              <h2>接下来播放</h2>
              <RouterLink to="/?tab=videos" class="related-more">全部视频 ›</RouterLink>
            </div>

            <ul class="related-list">
              <li v-for="item in relatedVideos" :key="item.id">
                <RouterLink :to="relatedLink(item.id)" class="related-card">
                  <div class="rel-cover">
                    <img class="rel-cover-img" :src="item.coverUrl" alt="" loading="lazy" />
                    <span class="rel-dur">{{ runtime(item.duration) }}</span>
                  </div>
                  <div class="rel-meta">
                    <h3 class="rel-title" :title="item.title">{{ item.title }}</h3>
                    <div v-if="authorNames[item.authorId]" class="rel-up">
                      <span class="up-tag">UP</span>
                      <span>{{ authorNames[item.authorId] }}</span>
                    </div>
                    <div class="rel-stats">
                      <span class="rel-stat-piece">
                        <PlaySquare :size="12" />
                        {{ formatCompactCount(item.views) }}
                      </span>
                      <span v-if="dateLabel(item.publishedAt)">· {{ dateLabel(item.publishedAt) }}</span>
                    </div>
                  </div>
                </RouterLink>
              </li>
            </ul>
          </section>

          <!-- Community Articles Recommendation Rail (keeps sidebar rich & alive like Bilibili even with few videos) -->
          <section v-if="recommendedArticles.length" class="bili-related" aria-label="社区推荐内容">
            <div class="related-head">
              <h2>{{ relatedVideos.length ? '精选阅读' : '相关推荐' }}</h2>
              <RouterLink to="/" class="related-more">更多内容 ›</RouterLink>
            </div>

            <ul class="related-list">
              <li v-for="art in recommendedArticles" :key="art.articleId">
                <RouterLink :to="'/article/' + art.articleId" class="related-card">
                  <div class="rel-cover">
                    <img
                      v-if="hasArticleCover(art)"
                      class="rel-cover-img"
                      :src="getThumbUrl(articleCoverUrl(art.coverImage || art.cover)) || articleCoverUrl(art.coverImage || art.cover)"
                      :alt="art.title"
                      loading="lazy"
                    />
                    <CoverPlaceholder
                      v-else
                      class="rel-placeholder"
                      :title="stripHtml(art.title)"
                      visual-only
                    />
                    <span class="rel-kind-badge">文章</span>
                  </div>
                  <div class="rel-meta">
                    <h3 class="rel-title" :title="art.title">{{ art.title }}</h3>
                    <div v-if="art.authorName || art.nickName" class="rel-up">
                      <span class="up-tag">UP</span>
                      <span>{{ art.authorName || art.nickName }}</span>
                    </div>
                    <div class="rel-stats">
                      <span class="rel-stat-piece">
                        <Eye :size="12" />
                        {{ formatCompactCount(art.viewCount || 0) }}
                      </span>
                      <span v-if="art.likeCount">· {{ formatCompactCount(art.likeCount) }} 赞</span>
                    </div>
                  </div>
                </RouterLink>
              </li>
            </ul>
          </section>

          <!-- Minimal fallback only if both videos & articles are completely empty -->
          <section v-else-if="!relatedVideos.length" class="bili-related" aria-label="相关推荐">
            <div class="related-head">
              <h2>接下来播放</h2>
              <RouterLink to="/?tab=videos" class="related-more">浏览频道 ›</RouterLink>
            </div>
            <p class="related-quiet-empty">更多公开视频正在陆续上线中。</p>
          </section>
        </aside>
      </div>

      <section v-else class="status-card" role="alert">
        <p>视频暂时不可用，可能已撤回或删除。</p>
        <div class="status-actions">
          <RouterLink :to="back" class="btn-outline">返回视频频道</RouterLink>
          <button type="button" class="btn-primary" @click="load">重新加载</button>
        </div>
      </section>
    </div>

    <!-- Resizable Right Side Drawer for Video AI Q&A, Transcripts & OCR -->
    <VideoAiDrawer
      v-if="video"
      ref="aiDrawerRef"
      v-model:width="aiPanelWidth"
      v-model:tab="drawerTab"
      v-model:ask-input="askInput"
      v-model:attach-current-time="attachCurrentTime"
      :open="aiPanelOpen"
      :video="video"
      :analysis="analysis"
      :analysis-notice="analysisNotice"
      :analysis-status-badge="analysisStatusBadge"
      :is-logged-in="isLoggedIn"
      :is-own-video="isOwnVideo"
      :player-current-time="playerCurrentTime"
      :retry-busy="retryBusy"
      :ask-loading="askLoading"
      :ask-error="askError"
      :qa-history="qaHistory"
      :preview-loading="previewLoading"
      :min-width="aiPanelMin"
      :max-width="aiPanelMax"
      :default-width="DEFAULT_VIDEO_AI_WIDTH"
      :docked="aiDocked"
      :resizable="aiResizable"
      @close="aiPanelOpen = false"
      @resizing="aiResizing = $event"
      @login="openAuthDialog()"
      @retry="retryAnalysis"
      @ask="submitAsk"
      @seek="seekToTime"
      @article-preview="openArticlePreview"
    />

    <!-- Author-only Article Draft Preview Dialog (NEVER auto-creates before explicit confirmation!) -->
    <el-dialog
      v-model="articleDialogOpen"
      title="文章草稿预览"
      width="min(720px, 92vw)"
      append-to-body
      :close-on-click-modal="!saveDraftBusy"
    >
      <div v-if="articlePreview" class="draft-preview-dialog">
        <p class="draft-preview-notice">
          仅预览，确认后才会保存为个人文章草稿，不会自动发布。
        </p>
        <div class="draft-preview-title">
          <span class="draft-preview-label">草稿标题</span>
          <strong>{{ articlePreview.draft.title }}</strong>
        </div>
        <!-- eslint-disable-next-line vue/no-v-html -- Draft preview Markdown is rendered via renderEditorMarkdown and sanitized via DOMPurify safeHtml. -->
        <div class="draft-preview-body" v-html="renderSafeDraft(articlePreview.draft.content)" />
        <div v-if="articlePreview.citations?.length" class="draft-preview-cites">
          <div class="draft-preview-label">引用片段（点击定位播放）</div>
          <div class="qa-citations">
            <button
              v-for="(cite, idx) in articlePreview.citations"
              :key="idx + '-' + cite.startSec"
              type="button"
              class="citation-row"
              @click="seekFromPreview(cite.startSec)"
            >
              <span class="cite-time">{{ runtime(cite.startSec) }}</span>
              <span class="cite-kind" :class="cite.kind">{{ segmentKindLabel(cite.kind) }}</span>
              <span class="cite-text">{{ cite.text }}</span>
            </button>
          </div>
        </div>
        <p v-if="saveDraftError" class="drawer-inline-alert danger" role="alert">{{ saveDraftError }}</p>
      </div>
      <template #footer>
        <div class="draft-dialog-footer">
          <button type="button" class="btn-outline" :disabled="saveDraftBusy" @click="articleDialogOpen = false">
            取消
          </button>
          <button
            type="button"
            class="btn-primary"
            :disabled="saveDraftBusy || !articlePreview"
            @click="confirmSaveArticleDraft"
          >
            {{ saveDraftBusy ? '正在保存…' : '保存为文章草稿' }}
          </button>
        </div>
      </template>
    </el-dialog>

    <!-- Shared Report Dialog for Video Comments & Danmaku -->
    <el-dialog
      v-model="reportDialogOpen"
      title="举报互动内容"
      width="min(460px, 92vw)"
      append-to-body
      :close-on-click-modal="!reportSubmitting"
    >
      <div v-if="reportTarget" class="report-dialog-body">
        <p class="report-preview-quote">
          <span class="report-kind-tag">{{ reportTarget.kind === 'danmaku' ? '弹幕' : '评论' }}</span>
          <span>{{ reportTarget.preview }}</span>
        </p>
        <textarea
          v-model="reportReason"
          rows="3"
          :maxlength="MAX_REPORT_REASON_LEN"
          :disabled="reportSubmitting"
          placeholder="请填写举报原因（1–300 字），例如：重复刷屏、人身攻击、广告引流"
          aria-label="举报原因"
          class="report-textarea"
        />
        <p v-if="reportError" class="drawer-inline-alert danger" role="alert">{{ reportError }}</p>
      </div>
      <template #footer>
        <div class="draft-dialog-footer">
          <button type="button" class="btn-outline" :disabled="reportSubmitting" @click="reportDialogOpen = false">
            取消
          </button>
          <button
            type="button"
            class="btn-primary"
            :disabled="reportSubmitting || !reportReason.trim()"
            @click="submitReport"
          >
            {{ reportSubmitting ? '提交中…' : '提交举报' }}
          </button>
        </div>
      </template>
    </el-dialog>
  </main>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  Check,
  ChevronDown,
  Clock,
  Eye,
  Hash,
  Mail,
  NotebookPen,
  PanelRightClose,
  PanelRightOpen,
  PlaySquare,
  Share2,
  Sparkles,
  Tv,
  UserRound,
} from '@lucide/vue'
import ChannelPlayer from '@/components/ChannelPlayer.vue'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import FollowButton from '@/components/FollowButton.vue'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import VideoAiDrawer, { type VideoQaEntry } from '@/components/VideoAiDrawer.vue'
import VideoComments from '@/components/VideoComments.vue'
import { useAuthDialog } from '@/composables/useAuthDialog'
import { useResizablePanelWidth } from '@/composables/useResizablePanelWidth'
import { renderEditorMarkdown } from '@/utils/aiMarkdown'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from '@/utils/eventBus'
import { confirmAction, notify } from '@/utils/feedback'
import { latestRequest } from '@/utils/latestRequest'
import request from '@/utils/request'
import { safeHtml } from '@/utils/safeHtml'
import { articleCoverUrl, DEFAULT_ARTICLE_COVER, getThumbUrl } from '@/utils/image'
import {
  analysisModeLabel,
  analysisSummaryTitle,
  copyVideoLink,
  dateLabel,
  dateTimeLabel,
  extractApiError,
  parseSeekSec,
  runtime,
  segmentKindLabel,
  type ChannelVideo,
  type VideoAnalysis,
  type VideoAnalysisStatus,
  type VideoArticlePreview,
  type VideoAskResponse,
  type VideoPage,
} from '@/utils/videoChannel'
import {
  DANMAKU_WINDOW_MS,
  danmakuWindowStart,
  MAX_REPORT_REASON_LEN,
  mergeDanmakuList,
  videoWsUrl,
  type DanmakuItem,
  type DanmakuPage,
  type VideoSocketEvent,
} from '@/utils/videoInteractions'

type AuthorProfile = {
  userId?: string
  nickName?: string
  avatar?: string
  personIntroduction?: string
  followerCount?: number
  role?: number
}

const VALID_ANALYSIS_STATUSES = new Set<VideoAnalysisStatus>([
  'queued',
  'running',
  'ready',
  'failed',
  'disabled',
])

const route = useRoute()
const router = useRouter()
const openAuthDialog = useAuthDialog()
const back = computed(() => {
  const { tab, vq, vtopic, vsort, vpage } = route.query
  return { path: '/', query: { tab: tab === 'videos' ? 'videos' : undefined, vq, vtopic, vsort, vpage } }
})

const playerRef = ref<{
  seekTo: (sec: number | null | undefined) => void
  getCurrentTime: () => number
  fireDanmaku: (item: DanmakuItem) => void
  removeDanmaku: (id: string) => void
  resyncDanmaku: (atSec?: number) => void
}>()
const commentsRef = ref<{ refreshFromRealtime: () => Promise<void>; clearAll: () => void }>()
const aiDrawerRef = ref<{ focusInput: () => void }>()
const video = ref<ChannelVideo>()
const relatedVideos = ref<ChannelVideo[]>([])
const recommendedArticles = ref<any[]>([])
const authorNames = ref<Record<string, string>>({})
const authorProfile = ref<AuthorProfile | null>(null)
const authorLoading = ref(false)
const authorFollowerCount = ref<number | null>(null)
const viewerProfile = ref<AuthorProfile | null>(null)
const loading = ref(true)
const copied = ref(false)
const descExpanded = ref(false)
const danmakuPanelOpen = ref(false)
const aiPanelOpen = ref(false)
const drawerTab = ref<'ask' | 'speech' | 'frame'>('ask')

const DEFAULT_VIDEO_AI_WIDTH = 440
const {
  width: aiPanelWidth,
  minimum: aiPanelMin,
  maximum: aiPanelMax,
  viewportWidth: aiViewportWidth,
} = useResizablePanelWidth({
  storageKey: 'easyjob:video-ai-width',
  defaultWidth: DEFAULT_VIDEO_AI_WIDTH,
  reservedWidth: 520,
})
const aiDocked = computed(() => aiViewportWidth.value > 1120)
const aiResizable = computed(() => aiViewportWidth.value >= 900)
const aiResizing = ref(false)
const watchPageStyle = computed(() => ({ '--video-ai-width': `${aiPanelWidth.value}px` }))

const isLoggedIn = ref(Boolean(localStorage.getItem('token')))
const currentUserId = ref<string | null>(localStorage.getItem('userId'))
const isAdmin = computed(() => isLoggedIn.value && Number(viewerProfile.value?.role) === 2)

// Danmaku timeline & real-time socket state
const danmakuList = ref<DanmakuItem[]>([])
const danmakuDraft = ref('')
const danmakuSending = ref(false)
const deleteDanmakuBusyId = ref('')
const removedDanmakuIds = new Set<string>()
const loadedDanmakuWindows = new Set<number>()
const loadingDanmakuWindows = new Set<number>()

// Shared report modal state
const reportDialogOpen = ref(false)
const reportTarget = ref<{ kind: 'comments' | 'danmaku'; id: string; preview: string } | null>(null)
const reportReason = ref('')
const reportSubmitting = ref(false)
const reportError = ref('')

const analysis = ref<VideoAnalysis | null>(null)
const analysisNotice = ref('')
const retryBusy = ref(false)

const playerCurrentTime = ref(0)
const askInput = ref('')
const attachCurrentTime = ref(true)
const askLoading = ref(false)
const askError = ref('')
const qaHistory = ref<VideoQaEntry[]>([])
let qaSeq = 0

const articlePreview = ref<VideoArticlePreview | null>(null)
const articleDialogOpen = ref(false)
const previewLoading = ref(false)
const saveDraftBusy = ref(false)
const saveDraftError = ref('')

const requests = latestRequest()
const analysisRequests = latestRequest()
let danmakuAbort = new AbortController()
let videoSocket: WebSocket | null = null
let wsReconnectTimer: number | undefined
let wsRetryAttempt = 0
let wsGeneration = 0
let commentsRefreshTimer: number | undefined
let copyTimer: number | undefined
let analysisPollTimer: number | undefined
let disposed = false

const initialSeekSec = computed(() => parseSeekSec(route.query.t))
const targetCommentId = computed(() => {
  const q = route.query.comment
  if (typeof q === 'string' && /^\d+$/.test(q.trim())) return q.trim()
  const hashMatch = /^#comment-(\d+)$/.exec(route.hash || '')
  return hashMatch ? hashMatch[1] : null
})

const isOwnVideo = computed(
  () => Boolean(video.value && isLoggedIn.value && currentUserId.value === String(video.value.authorId)),
)

const authorDisplayName = computed(() => {
  if (!video.value) return ''
  return String(authorProfile.value?.nickName || authorNames.value[video.value.authorId] || '').trim()
})

const authorBio = computed(() => authorProfile.value?.personIntroduction?.trim() || '')

const publishedDisplay = computed(() => {
  if (!video.value?.publishedAt) return ''
  return dateTimeLabel(video.value.publishedAt) || dateLabel(video.value.publishedAt)
})

const isLongSummary = computed(() => (video.value?.summary?.length || 0) > 120)

const showAnalysisOverview = computed(() => {
  const a = analysis.value
  if (!a || a.status !== 'ready') return false
  return Boolean(a.summary || a.chapters?.length || a.tags?.length)
})

const analysisStatusBadge = computed(() => {
  const st = analysis.value?.status
  if (st === 'queued' || st === 'running') return '分析中'
  if (st === 'ready') return '已就绪'
  if (st === 'failed') return '分析失败'
  if (st === 'disabled') return '未启用'
  return ''
})

const formatCompactCount = (n: number) => (n >= 10000 ? (n / 10000).toFixed(1) + '万' : String(n))

function renderSafeDraft(markdown: string): string {
  return safeHtml(renderEditorMarkdown(markdown || ''))
}

function seekToTime(sec: number | null | undefined) {
  if (sec == null || !Number.isFinite(sec)) return
  playerRef.value?.seekTo(sec)
}

function seekFromPreview(sec: number | null | undefined) {
  articleDialogOpen.value = false
  seekToTime(sec)
}

function hasArticleCover(art: any): boolean {
  const url = articleCoverUrl(art.coverImage || art.cover, DEFAULT_ARTICLE_COVER)
  return Boolean(url && url !== DEFAULT_ARTICLE_COVER)
}

function stripHtml(str?: string): string {
  return str ? str.replace(/<[^>]*>/g, '') : ''
}

function relatedLink(id: string) {
  const { vq, vtopic, vsort, vpage } = route.query
  return {
    name: 'VideoDetail',
    params: { id },
    query: { tab: 'videos', vq, vtopic, vsort, vpage },
  }
}

function toggleAiPanel() {
  aiPanelOpen.value = !aiPanelOpen.value
  if (aiPanelOpen.value) {
    aiDrawerRef.value?.focusInput()
  }
}

function openNotesPanel() {
  aiPanelOpen.value = true
  drawerTab.value = 'ask'
  if (analysis.value?.status === 'ready' && !askInput.value.trim()) {
    askInput.value = '请帮我梳理这个视频的核心要点'
  }
  aiDrawerRef.value?.focusInput()
}

function clearAnalysisPoll() {
  window.clearTimeout(analysisPollTimer)
  analysisPollTimer = undefined
}

function clearAnalysisState() {
  clearAnalysisPoll()
  analysisRequests.cancel()
  analysis.value = null
  analysisNotice.value = ''
  qaHistory.value = []
  askError.value = ''
  articlePreview.value = null
  articleDialogOpen.value = false
  saveDraftError.value = ''
}

function isValidAnalysisPayload(data: unknown): data is VideoAnalysis {
  if (!data || typeof data !== 'object' || Array.isArray(data)) return false
  const status = (data as { status?: unknown }).status
  return typeof status === 'string' && VALID_ANALYSIS_STATUSES.has(status as VideoAnalysisStatus)
}

function scheduleAnalysisPoll(id: string) {
  clearAnalysisPoll()
  if (disposed || document.hidden || video.value?.id !== id) return
  const st = analysis.value?.status
  if (st !== 'queued' && st !== 'running') return
  analysisPollTimer = window.setTimeout(() => {
    void loadAnalysis(id, true)
  }, 5000)
}

async function loadAnalysis(id: string, silent = false) {
  clearAnalysisPoll()
  if (!/^[a-f0-9]{32}$/.test(id)) return
  const run = analysisRequests.begin()
  const path = isLoggedIn.value ? `/media/${id}/analysis` : `/media/videos/${id}/analysis`
  try {
    const res = await request.get<VideoAnalysis>(path, { signal: run.signal })
    if (!run.isCurrent() || video.value?.id !== id) return
    if (!isValidAnalysisPayload(res.data)) {
      analysis.value = null
      return
    }
    analysis.value = res.data
    analysisNotice.value = ''
    if (res.data.status === 'queued' || res.data.status === 'running') {
      scheduleAnalysisPoll(id)
    }
  } catch (err) {
    if (!run.isCurrent() || video.value?.id !== id) return
    const info = extractApiError(err)
    if (info.status === 404) {
      clearAnalysisState()
      if (!silent) {
        analysisNotice.value = '视频分析内容暂不可见或视频已下架。'
      }
      return
    }
    if (!silent) {
      analysis.value = null
    }
  }
}

async function retryAnalysis() {
  const id = video.value?.id
  if (!id || !isOwnVideo.value || retryBusy.value) return
  retryBusy.value = true
  analysisNotice.value = ''
  try {
    await request.post<boolean>(`/media/${id}/analysis/retry`)
    notify.success('已重新提交内容分析任务')
    await loadAnalysis(id)
  } catch (err) {
    const info = extractApiError(err, '重试失败，请稍后重试')
    if (info.status === 401) {
      openAuthDialog()
    } else if (info.status === 404) {
      clearAnalysisState()
      analysisNotice.value = '视频已不可见。'
    } else if (info.status === 409) {
      analysisNotice.value = info.message || '当前状态不允许重试，已刷新状态。'
      await loadAnalysis(id, true)
    } else if (info.status === 503) {
      analysisNotice.value = '视频分析服务暂时不可用，请稍后重试。'
    } else {
      analysisNotice.value = info.message
    }
  } finally {
    retryBusy.value = false
  }
}

function canDeleteDanmaku(dm: DanmakuItem): boolean {
  if (!isLoggedIn.value) return false
  return isAdmin.value || (currentUserId.value !== null && currentUserId.value === String(dm.userId))
}

function closeVideoSocket() {
  wsGeneration++
  window.clearTimeout(wsReconnectTimer)
  wsReconnectTimer = undefined
  window.clearTimeout(commentsRefreshTimer)
  commentsRefreshTimer = undefined
  if (videoSocket) {
    videoSocket.onopen = null
    videoSocket.onmessage = null
    videoSocket.onclose = null
    videoSocket.onerror = null
    videoSocket.close()
    videoSocket = null
  }
}

function clearDanmakuState() {
  danmakuAbort.abort()
  danmakuAbort = new AbortController()
  danmakuList.value = []
  danmakuDraft.value = ''
  removedDanmakuIds.clear()
  loadedDanmakuWindows.clear()
  loadingDanmakuWindows.clear()
  playerRef.value?.resyncDanmaku(0)
}

function handleVideoRemoved() {
  closeVideoSocket()
  clearDanmakuState()
  clearAnalysisState()
  aiPanelOpen.value = false
  commentsRef.value?.clearAll()
  video.value = undefined
}

async function fetchDanmakuWindow(videoId: string, windowStartMs: number, force = false) {
  if (disposed || video.value?.id !== videoId) return
  const fromMs = Math.max(0, windowStartMs)
  const toMs = fromMs + DANMAKU_WINDOW_MS
  if (!force && (loadedDanmakuWindows.has(fromMs) || loadingDanmakuWindows.has(fromMs))) return
  loadingDanmakuWindows.add(fromMs)
  const signal = danmakuAbort.signal
  try {
    let afterId = '0'
    const collected: DanmakuItem[] = []
    for (let guard = 0; guard < 40; guard++) {
      const res = await request.get<DanmakuPage>(`/videos/${videoId}/danmaku`, {
        params: { fromMs, toMs, afterId },
        signal,
      })
      if (disposed || signal.aborted || video.value?.id !== videoId) return
      const pageItems = Array.isArray(res.data?.items) ? res.data.items : []
      collected.push(...pageItems)
      if (!res.data?.hasMore || pageItems.length === 0) break
      afterId = String(pageItems[pageItems.length - 1].id)
    }
    if (disposed || signal.aborted || video.value?.id !== videoId) return
    loadedDanmakuWindows.add(fromMs)
    if (collected.length) {
      danmakuList.value = mergeDanmakuList(danmakuList.value, collected, removedDanmakuIds)
    }
  } catch (err) {
    if (signal.aborted || disposed || video.value?.id !== videoId) return
    const info = extractApiError(err)
    if (info.status === 404) {
      handleVideoRemoved()
    }
  } finally {
    loadingDanmakuWindows.delete(fromMs)
  }
}

function ensureDanmakuAround(sec: number) {
  const current = video.value
  if (!current) return
  const nowMs = Math.max(0, Math.floor((sec || 0) * 1000))
  const winStart = danmakuWindowStart(nowMs)
  void fetchDanmakuWindow(current.id, winStart)
  const nextStart = winStart + DANMAKU_WINDOW_MS
  const durationMs = Math.ceil((current.duration || 0) * 1000)
  if (nowMs >= nextStart - 15_000 && nextStart < durationMs) {
    void fetchDanmakuWindow(current.id, nextStart)
  }
}

function onPlayerTimeUpdate(sec: number) {
  playerCurrentTime.value = sec
  ensureDanmakuAround(sec)
}

function scheduleRealtimeCommentsRefresh() {
  window.clearTimeout(commentsRefreshTimer)
  commentsRefreshTimer = window.setTimeout(() => {
    commentsRefreshTimer = undefined
    void commentsRef.value?.refreshFromRealtime()
  }, 400)
}

async function recheckVideoAvailability(videoId: string, gen: number) {
  try {
    await request.get<ChannelVideo>('/media/videos/' + videoId)
    if (disposed || gen !== wsGeneration || video.value?.id !== videoId) return
    scheduleVideoWsReconnect(videoId, gen)
  } catch (err) {
    if (disposed || gen !== wsGeneration || video.value?.id !== videoId) return
    const info = extractApiError(err)
    if (info.status === 404) {
      handleVideoRemoved()
      return
    }
    scheduleVideoWsReconnect(videoId, gen)
  }
}

function scheduleVideoWsReconnect(videoId: string, gen: number) {
  if (disposed || gen !== wsGeneration || video.value?.id !== videoId) return
  const delay = Math.min(30_000, 1500 * 2 ** Math.min(wsRetryAttempt++, 5))
  window.clearTimeout(wsReconnectTimer)
  wsReconnectTimer = window.setTimeout(() => {
    wsReconnectTimer = undefined
    connectVideoSocket(videoId)
  }, delay)
}

function connectVideoSocket(videoId: string) {
  closeVideoSocket()
  if (disposed || video.value?.id !== videoId || typeof WebSocket === 'undefined') return
  const gen = wsGeneration
  let ws: WebSocket
  try {
    ws = new WebSocket(videoWsUrl(videoId))
  } catch {
    return
  }
  videoSocket = ws
  ws.onopen = () => {
    if (gen !== wsGeneration) return
    wsRetryAttempt = 0
  }
  ws.onmessage = (event) => {
    if (gen !== wsGeneration || video.value?.id !== videoId) return
    try {
      const msg = JSON.parse(String(event.data)) as VideoSocketEvent
      if (!msg || msg.videoId !== videoId) return
      if (msg.type === 'ready') {
        const winStart = danmakuWindowStart(playerCurrentTime.value * 1000)
        void fetchDanmakuWindow(videoId, winStart, true)
      } else if (msg.type === 'danmaku.add') {
        const id = String(msg.id)
        if (removedDanmakuIds.has(id)) return
        const incoming: DanmakuItem = {
          id,
          userId: String(msg.userId),
          text: msg.text,
          atMs: Number(msg.atMs) || 0,
          color: msg.color,
          mine: Boolean(currentUserId.value && String(msg.userId) === currentUserId.value),
        }
        const alreadyExisted = danmakuList.value.some((d) => d.id === id)
        danmakuList.value = mergeDanmakuList(danmakuList.value, [incoming], removedDanmakuIds)
        if (!alreadyExisted && Math.abs(incoming.atMs - playerCurrentTime.value * 1000) <= 2500) {
          playerRef.value?.fireDanmaku(incoming)
        }
      } else if (msg.type === 'danmaku.remove') {
        const id = String(msg.id)
        removedDanmakuIds.add(id)
        danmakuList.value = danmakuList.value.filter((d) => d.id !== id)
        playerRef.value?.removeDanmaku(id)
      } else if (msg.type === 'comments.changed') {
        scheduleRealtimeCommentsRefresh()
      }
    } catch {
      // Ignore malformed socket frames; HTTP state remains authoritative.
    }
  }
  ws.onclose = (ev) => {
    if (videoSocket === ws) videoSocket = null
    if (disposed || gen !== wsGeneration || video.value?.id !== videoId) return
    if (ev.code === 1008) {
      void recheckVideoAvailability(videoId, gen)
    } else {
      scheduleVideoWsReconnect(videoId, gen)
    }
  }
}

async function handleSendDanmaku(payload: { text: string; atMs: number; color: string }) {
  const current = video.value
  if (!current || danmakuSending.value) return
  if (!isLoggedIn.value) {
    openAuthDialog()
    return
  }
  danmakuSending.value = true
  try {
    const res = await request.post<DanmakuItem>(`/videos/${current.id}/danmaku`, payload)
    if (video.value?.id !== current.id) return
    const created: DanmakuItem = {
      id: String(res.data.id),
      userId: String(res.data.userId),
      text: res.data.text,
      atMs: Number(res.data.atMs),
      color: res.data.color,
      mine: true,
    }
    danmakuDraft.value = ''
    danmakuList.value = mergeDanmakuList(danmakuList.value, [created], removedDanmakuIds)
    playerRef.value?.fireDanmaku(created)
  } catch (err) {
    const info = extractApiError(err, '弹幕发送失败，请稍后重试')
    if (info.status === 401) {
      openAuthDialog()
    } else if (info.status === 404) {
      handleVideoRemoved()
    } else if (info.status === 429) {
      notify.error('弹幕发送过于频繁（每分钟最多 30 条），请稍候再试')
    } else {
      notify.error(info.message)
    }
  } finally {
    danmakuSending.value = false
  }
}

async function deleteDanmaku(dm: DanmakuItem) {
  const current = video.value
  if (!current || !canDeleteDanmaku(dm) || deleteDanmakuBusyId.value) return
  const ok = await confirmAction('确定删除这条弹幕吗？', '删除弹幕', {
    confirmText: '确认删除',
    type: 'warning',
  })
  if (!ok) return
  deleteDanmakuBusyId.value = dm.id
  try {
    await request.delete(`/videos/${current.id}/danmaku/${dm.id}`)
    removedDanmakuIds.add(dm.id)
    danmakuList.value = danmakuList.value.filter((item) => item.id !== dm.id)
    playerRef.value?.removeDanmaku(dm.id)
    notify.success('弹幕已删除')
  } catch (err) {
    const info = extractApiError(err, '删除弹幕失败')
    if (info.status === 401) openAuthDialog()
    else notify.error(info.message)
  } finally {
    deleteDanmakuBusyId.value = ''
  }
}

function openReportDialog(target: { kind: 'comments' | 'danmaku'; id: string; preview: string }) {
  if (!isLoggedIn.value) {
    openAuthDialog()
    return
  }
  reportTarget.value = target
  reportReason.value = ''
  reportError.value = ''
  reportDialogOpen.value = true
}

async function submitReport() {
  const current = video.value
  const target = reportTarget.value
  const reason = reportReason.value.trim()
  if (!current || !target || !reason || reportSubmitting.value) return
  reportSubmitting.value = true
  reportError.value = ''
  try {
    await request.post(`/videos/${current.id}/${target.kind}/${target.id}/reports`, { reason })
    reportDialogOpen.value = false
    notify.success('举报已提交，感谢你的反馈')
  } catch (err) {
    const info = extractApiError(err, '提交举报失败，请稍后重试')
    if (info.status === 401) {
      openAuthDialog()
    } else if (info.status === 429) {
      reportError.value = '举报过于频繁（每分钟最多 10 次），请稍后再试。'
    } else {
      reportError.value = info.message
    }
  } finally {
    reportSubmitting.value = false
  }
}

async function loadViewerProfile() {
  if (!isLoggedIn.value || !currentUserId.value) {
    viewerProfile.value = null
    return
  }
  const uid = currentUserId.value
  try {
    const res = await request.get<AuthorProfile>('/user/space/' + uid)
    if (!disposed && currentUserId.value === uid && res.data && typeof res.data === 'object') {
      viewerProfile.value = res.data
    }
  } catch {
    // Optional viewer metadata.
  }
}

async function submitAsk(rawQuestion: string, explicitAtSec?: number | null) {
  const id = video.value?.id
  const question = (rawQuestion || '').trim()
  if (!id || askLoading.value) return
  if (!question) {
    askError.value = '请输入问题后再发送'
    return
  }
  if (question.length > 500) {
    askError.value = '问题最多支持 500 个字符'
    return
  }
  if (!isLoggedIn.value) {
    askError.value = '请先登录后再提问'
    openAuthDialog()
    return
  }

  aiPanelOpen.value = true
  drawerTab.value = 'ask'
  askError.value = ''

  const maxDur = Number(analysis.value?.duration ?? video.value?.duration ?? 0)
  let rawAt = explicitAtSec
  if (rawAt === undefined) {
    rawAt = attachCurrentTime.value ? (playerRef.value?.getCurrentTime() ?? playerCurrentTime.value) : null
  }
  const body: { question: string; atSec?: number } = { question }
  let sentAtSec: number | null = null
  if (rawAt != null && Number.isFinite(rawAt) && maxDur > 0) {
    sentAtSec = Math.max(0, Math.min(rawAt, maxDur))
    body.atSec = sentAtSec
  }

  askLoading.value = true
  try {
    const res = await request.post<VideoAskResponse>(`/media/${id}/ask`, body, { timeout: 30000 })
    if (video.value?.id !== id) return
    const data = res.data
    qaHistory.value.unshift({
      id: ++qaSeq,
      question,
      answer: data?.answer || '',
      mode: data?.mode || 'empty',
      frameUsed: Boolean(data?.frameUsed),
      atSec: sentAtSec,
      citations: Array.isArray(data?.citations) ? data.citations : [],
    })
    askInput.value = ''
  } catch (err) {
    if (video.value?.id !== id) return
    const info = extractApiError(err, '提问失败，请稍后重试')
    if (info.status === 400) {
      askError.value = '请检查问题内容（最多 500 字）和播放时间。'
    } else if (info.status === 401) {
      askError.value = '登录已过期，请重新登录后再提问。'
      openAuthDialog()
    } else if (info.status === 403) {
      askError.value = '无权访问该视频的问答内容。'
    } else if (info.status === 404) {
      clearAnalysisState()
      analysisNotice.value = '视频已不可见或分析结果尚未就绪。'
    } else if (info.status === 409) {
      // Preserve user input and reload analysis status
      askError.value = info.message || '视频分析状态已更新，请确认后再重试。'
      await loadAnalysis(id, true)
    } else if (info.status === 429) {
      askError.value = '提问过于频繁（每分钟最多 12 次），请稍后再试。'
    } else if (info.status === 503) {
      askError.value = '视频问答服务暂时不可用，请稍后重试。'
    } else {
      askError.value = info.message
    }
  } finally {
    askLoading.value = false
  }
}

async function openArticlePreview() {
  const id = video.value?.id
  if (!id || !isOwnVideo.value || previewLoading.value) return
  previewLoading.value = true
  saveDraftError.value = ''
  analysisNotice.value = ''
  try {
    const res = await request.post<VideoArticlePreview>(`/media/${id}/article-preview`, null, {
      timeout: 30000,
    })
    if (video.value?.id !== id) return
    if (!res.data?.draft) {
      analysisNotice.value = '未获取到草稿预览内容，请稍后重试。'
      return
    }
    articlePreview.value = res.data
    articleDialogOpen.value = true
  } catch (err) {
    const info = extractApiError(err, '生成文章预览失败，请稍后重试')
    if (info.status === 401) {
      openAuthDialog()
    } else if (info.status === 403) {
      analysisNotice.value = '仅视频作者可以生成文章草稿。'
    } else if (info.status === 404) {
      clearAnalysisState()
      analysisNotice.value = '视频已不可见或分析未就绪。'
    } else if (info.status === 409) {
      analysisNotice.value = info.message || '分析状态已更新，已重新拉取。'
      await loadAnalysis(id, true)
    } else if (info.status === 429) {
      analysisNotice.value = '操作过于频繁（每分钟最多 12 次），请稍后再试。'
    } else if (info.status === 503) {
      analysisNotice.value = '文章草稿服务暂时不可用，请稍后重试。'
    } else {
      analysisNotice.value = info.message
    }
  } finally {
    previewLoading.value = false
  }
}

async function confirmSaveArticleDraft() {
  const draft = articlePreview.value?.draft
  if (!draft || saveDraftBusy.value) return
  saveDraftBusy.value = true
  saveDraftError.value = ''
  try {
    // Reuse the exact same draft.clientRequestId across retries!
    const res = await request.post<{ articleId?: string; id?: string }>('/article/create', draft)
    const savedId = res.data?.articleId || res.data?.id
    if (!savedId) {
      saveDraftError.value = '草稿已提交，但未返回文章 ID，请前往草稿箱查看。'
      return
    }
    articleDialogOpen.value = false
    notify.success('已保存为文章草稿')
    void router.push({ path: '/edit-article', query: { id: String(savedId) } })
  } catch (err) {
    const info = extractApiError(err, '保存草稿失败，请直接点击重试（不会重复建稿）')
    if (info.status === 401) {
      openAuthDialog()
    }
    saveDraftError.value = info.message
  } finally {
    saveDraftBusy.value = false
  }
}

function handleVisibilityChange() {
  const id = video.value?.id
  if (!id) return
  if (document.hidden) {
    clearAnalysisPoll()
  } else if (analysis.value?.status === 'queued' || analysis.value?.status === 'running') {
    void loadAnalysis(id, true)
  }
}

function handleAuthStateChange() {
  isLoggedIn.value = Boolean(localStorage.getItem('token'))
  currentUserId.value = isLoggedIn.value ? localStorage.getItem('userId') : null
  if (!isLoggedIn.value) {
    viewerProfile.value = null
    qaHistory.value = []
    articlePreview.value = null
    articleDialogOpen.value = false
  } else {
    void loadViewerProfile()
  }
  if (video.value?.id) {
    void loadAnalysis(video.value.id, true)
  }
}

function handleAuthExpired() {
  handleAuthStateChange()
  openAuthDialog()
}

function onFollowChanged(payload: { isFollowing?: boolean }) {
  if (authorFollowerCount.value === null) return
  authorFollowerCount.value = Math.max(0, authorFollowerCount.value + (payload?.isFollowing ? 1 : -1))
}

async function handleCopy() {
  if (!video.value) return
  await copyVideoLink(video.value.id)
  copied.value = true
  window.clearTimeout(copyTimer)
  copyTimer = window.setTimeout(() => {
    copied.value = false
  }, 2000)
}

async function loadExtras(current: ChannelVideo, run: ReturnType<typeof requests.begin>) {
  authorLoading.value = true
  try {
    const [relatedRes, profileRes] = await Promise.all([
      request
        .get<VideoPage>('/media/videos', {
          params: { relatedTo: current.id, page: 1 },
          signal: run.signal,
        })
        .catch(() => null),
      request
        .get<AuthorProfile>('/user/space/' + current.authorId, { signal: run.signal })
        .catch(() => null),
    ])
    if (!run.isCurrent()) return

    const others = (relatedRes?.data?.items || []).filter((item) => item.id !== current.id).slice(0, 10)
    relatedVideos.value = others

    if (profileRes?.data && typeof profileRes.data === 'object') {
      authorProfile.value = profileRes.data
      if (typeof profileRes.data.followerCount === 'number') {
        authorFollowerCount.value = profileRes.data.followerCount
      }
    }

    // If fewer than 4 related videos exist, complement the right rail with real community articles
    if (others.length < 4) {
      const needed = Math.max(4, 6 - others.length)
      request
        .get('/article/list', { params: { page: 1, size: needed, sort: 'latest' }, signal: run.signal })
        .then((res) => {
          if (run.isCurrent() && Array.isArray(res.data?.records)) {
            recommendedArticles.value = res.data.records.slice(0, needed)
          }
        })
        .catch(() => {})
    }

    const ids = [...new Set([current.authorId, ...others.map((v) => v.authorId)].filter(Boolean))].join(',')
    if (!ids) return
    try {
      const res = await request.get<Record<string, string>>('/user/space/names', {
        params: { ids },
        signal: run.signal,
      })
      if (run.isCurrent()) authorNames.value = res.data || {}
    } catch {
      // Author names are optional.
    }
  } finally {
    if (run.isCurrent()) authorLoading.value = false
  }
}

async function load() {
  const id = String(route.params.id)
  const run = requests.begin()
  loading.value = true
  video.value = undefined
  relatedVideos.value = []
  recommendedArticles.value = []
  authorNames.value = {}
  authorProfile.value = null
  authorLoading.value = false
  authorFollowerCount.value = null
  copied.value = false
  descExpanded.value = false
  danmakuPanelOpen.value = false
  aiPanelOpen.value = false
  drawerTab.value = 'ask'
  playerCurrentTime.value = 0
  askInput.value = ''
  closeVideoSocket()
  clearDanmakuState()
  clearAnalysisState()
  try {
    if (!/^[a-f0-9]{32}$/.test(id)) return
    const result = await request.get<ChannelVideo>('/media/videos/' + id, { signal: run.signal })
    if (!run.isCurrent()) return
    video.value = result.data
    void loadExtras(result.data, run)
    void loadAnalysis(id)
    const startSec = initialSeekSec.value ?? 0
    void fetchDanmakuWindow(id, danmakuWindowStart(startSec * 1000))
    connectVideoSocket(id)
  } catch {
    /* Show the unavailable state */
  } finally {
    if (run.isCurrent()) loading.value = false
  }
}

watch(
  () => route.query.t,
  (nextT) => {
    const sec = parseSeekSec(nextT)
    if (sec != null && video.value) {
      seekToTime(sec)
    }
  },
)

watch(() => route.params.id, load, { immediate: true })
onMounted(() => {
  void loadViewerProfile()
  document.addEventListener('visibilitychange', handleVisibilityChange)
  eventBus.on(EVENT_AUTH_CHANGED, handleAuthStateChange)
  eventBus.on(EVENT_AUTH_EXPIRED, handleAuthExpired)
})
onBeforeUnmount(() => {
  disposed = true
  window.clearTimeout(copyTimer)
  closeVideoSocket()
  danmakuAbort.abort()
  clearAnalysisPoll()
  document.removeEventListener('visibilitychange', handleVisibilityChange)
  eventBus.off(EVENT_AUTH_CHANGED, handleAuthStateChange)
  eventBus.off(EVENT_AUTH_EXPIRED, handleAuthExpired)
  requests.cancel()
  analysisRequests.cancel()
})
</script>

<style scoped>
.watch-page {
  --bili-blue: var(--ej-accent, #1e80ff);
  --bili-blue-hover: var(--ej-accent-hover, #1171ee);
  --bili-blue-soft: var(--ej-accent-soft, #eaf3ff);
  --bili-pink: var(--ej-accent, #1e80ff);
  min-height: 100vh;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-family: var(--ej-font);
  padding: calc(var(--ej-header-height, 72px) + 14px) clamp(20px, 3vw, 40px) 80px;
  transition: padding-right 220ms cubic-bezier(0.22, 1, 0.36, 1);
}

.watch-page.ai-drawer-resizing {
  transition: none;
}

@media (min-width: 1121px) {
  .watch-page.ai-drawer-open {
    padding-right: calc(var(--video-ai-width, 440px) + 32px);
  }

  .watch-page.ai-drawer-open .bili-watch-layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 24px;
  }
}

@media (min-width: 1680px) {
  .watch-page.ai-drawer-open .bili-watch-layout {
    grid-template-columns: minmax(0, 1fr) 310px;
    gap: 24px;
  }
}

.watch-shell {
  max-width: 1248px;
  margin: 0 auto;
}

.status-card {
  background: var(--ej-surface);
  border-radius: 12px;
  padding: 64px 24px;
  text-align: center;
  display: grid;
  justify-items: center;
  gap: 14px;
}

.status-card p {
  margin: 0;
  font-size: 15px;
  font-weight: 550;
}

.status-actions {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}

.btn-primary,
.btn-outline {
  padding: 8px 18px;
  border-radius: 6px;
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
}

.btn-primary {
  border: 0;
  background: var(--bili-blue);
  color: #fff;
}

.btn-primary:hover {
  background: var(--bili-blue-hover);
}

.btn-outline {
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
}

/* Bilibili-style asymmetric 2-column stage */
.bili-watch-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 350px;
  gap: 30px;
  align-items: start;
}

.bili-watch-left {
  min-width: 0;
  display: flex;
  flex-direction: column;
}

/* Title & Meta cleanly above player — exact height match with right UP block */
.bili-video-head {
  display: flex;
  flex-direction: column;
  justify-content: center;
  min-height: 76px;
  gap: 8px;
  margin-bottom: 14px;
}

.bili-video-title {
  margin: 0;
  font-size: clamp(20px, 1.8vw, 22px);
  font-weight: 550;
  line-height: 1.35;
  color: var(--ej-ink);
  overflow-wrap: anywhere;
}

.bili-video-stats {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 16px;
  font-size: 13px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.stat-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.stat-subtle-tag {
  padding: 0;
  border-radius: 0;
  background: transparent;
  color: var(--ej-muted);
  font-size: 13px;
  font-weight: 400;
}

/* Player wrapper */
.bili-player-wrap {
  width: 100%;
  min-width: 0;
}

/* Under-Player Horizontal Action Bar */
.bili-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 16px 0 14px;
  border-bottom: 1px solid var(--ej-hairline);
}

.toolbar-left,
.toolbar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 28px;
}

.toolbar-right {
  gap: 18px;
}

.toolbar-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 2px 0;
  border: 0;
  background: transparent;
  color: var(--ej-body);
  font: inherit;
  font-size: 13.5px;
  font-weight: 500;
  text-decoration: none;
  cursor: pointer;
  transition: color 150ms ease;
}

.toolbar-btn:hover,
.toolbar-btn.active {
  color: var(--bili-blue);
}

.toolbar-quiet-btn,
.toolbar-quiet-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 13px;
  text-decoration: none;
  cursor: pointer;
  transition: color 150ms ease;
}

.toolbar-quiet-btn:hover,
.toolbar-quiet-link:hover {
  color: var(--bili-blue);
}

/* Open Description & Soft Borderless Tags */
.bili-desc-section {
  padding: 16px 0 22px;
  border-bottom: 1px solid var(--ej-hairline);
  display: grid;
  gap: 14px;
}

/* Analysis Summary / Extract & Chapters below description */
.bili-analysis-overview {
  padding: 16px 18px;
  margin-top: 14px;
  border-radius: 8px;
  background: var(--ej-surface);
  display: grid;
  gap: 12px;
}

.overview-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.overview-head h2 {
  margin: 0;
  font-size: 14.5px;
  font-weight: 600;
  color: var(--ej-ink);
}

.overview-modes {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.mode-pill {
  padding: 2px 8px;
  border-radius: 4px;
  background: var(--ej-soft);
  color: var(--ej-muted);
  font-size: 11.5px;
  font-weight: 500;
}

.overview-summary {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--ej-body);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.overview-chapters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.chapter-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 10px;
  border: 0;
  border-radius: 6px;
  background: var(--ej-soft);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  transition: background 140ms ease, color 140ms ease;
}

.chapter-chip:hover {
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
}

.chapter-time {
  color: var(--bili-blue);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.overview-keywords {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.kw-label {
  font-size: 12px;
  color: var(--ej-muted);
  margin-right: 2px;
}

.kw-chip {
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 12px;
}

.desc-text-wrap {
  display: grid;
  gap: 6px;
}

.desc-text {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.75;
  color: var(--ej-ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.desc-text.clamped {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.desc-toggle {
  justify-self: start;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

.desc-toggle:hover {
  color: var(--bili-blue);
}

.bili-tags-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.tag-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 12px;
  border-radius: 999px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 12.5px;
  text-decoration: none;
  transition: background 150ms ease, color 150ms ease;
}

.tag-chip:hover {
  color: var(--bili-blue);
}

.tag-chip.is-topic {
  background: var(--ej-soft);
  color: var(--ej-body);
  font-weight: 400;
}

/* Right Rail */
.bili-watch-right {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

/* UP主信息区（高度与左侧标题区精确对齐，底部平齐播放器上沿；不可加 overflow:hidden 以免裁切头像挂件） */
.up-card {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 76px;
  padding: 0;
  overflow: visible;
}

.up-card:has(.with-pendant) {
  padding-left: 10px;
  gap: 18px;
}

.up-avatar-link {
  flex-shrink: 0;
  text-decoration: none;
  overflow: visible;
}

.up-avatar {
  width: 48px;
  height: 48px;
  border-radius: 50%;
}

.up-info {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 4px;
}

.up-name-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.up-name {
  color: var(--ej-ink);
  font-size: 15px;
  font-weight: 600;
  text-decoration: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.up-name:hover {
  color: var(--bili-blue);
}

.up-name-skel {
  display: inline-block;
  width: 72px;
  height: 15px;
  border-radius: 4px;
  background: var(--ej-soft);
}

.up-msg-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--ej-muted);
  font-size: 12.5px;
  text-decoration: none;
  flex-shrink: 0;
}

.up-msg-link:hover {
  color: var(--bili-blue);
}

.up-bio {
  margin: 0;
  font-size: 12.5px;
  color: var(--ej-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.up-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 3px;
}

.up-fans-pill {
  font-size: 12px;
  color: var(--ej-muted);
  white-space: nowrap;
}

.up-btn-secondary,
.up-btn-primary {
  flex: 1;
  height: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 500;
  text-decoration: none;
  transition: background 150ms ease, color 150ms ease;
}

.up-btn-secondary {
  border: 0;
  background: var(--ej-soft);
  color: var(--ej-ink);
}

.up-btn-secondary:hover {
  background: color-mix(in srgb, var(--ej-ink) 8%, var(--ej-soft));
}

.up-btn-primary {
  border: 0;
  background: var(--bili-blue);
  color: #fff;
}

.up-btn-primary:hover {
  background: var(--bili-blue-hover);
}

/* 问 AI 侧边栏入口按钮 — 与弹幕列表保持完全一致的极简无边框浅灰条 */
.ask-video-ai-btn {
  width: 100%;
  min-height: 44px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 14px 0 16px;
  border: 0;
  border-radius: 6px;
  background: var(--ej-soft);
  color: var(--ej-ink);
  font: inherit;
  text-align: left;
  cursor: pointer;
  box-shadow: none;
  transition: background 150ms ease, color 150ms ease;
}

.ask-video-ai-btn:hover {
  background: color-mix(in srgb, var(--ej-ink) 6%, var(--ej-soft));
}

.ask-video-ai-btn.active {
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
}

.ask-ai-icon {
  width: auto;
  height: auto;
  border-radius: 0;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: transparent;
  color: var(--ej-body);
  border: 0;
}

.ask-video-ai-btn.active .ask-ai-icon {
  color: var(--bili-blue);
}

.ask-ai-copy {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}

.ask-ai-title-row {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  flex-shrink: 0;
}

.ask-ai-label {
  font-size: 14.5px;
  font-weight: 400;
  line-height: 1.3;
  color: inherit;
}

.ask-ai-sub {
  font-size: 12px;
  color: var(--ej-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ask-ai-arrow {
  flex-shrink: 0;
  color: var(--ej-muted);
  transition: color 150ms ease;
}

.ask-video-ai-btn:hover .ask-ai-arrow,
.ask-video-ai-btn.active .ask-ai-arrow {
  color: var(--bili-blue);
}

/* Soft Neutral Collapsible Bar (Bilibili Danmaku Bar aesthetic) */
.ai-drawer {
  border-radius: 6px;
  background: var(--ej-soft);
  overflow: hidden;
}

.ai-drawer-head {
  width: 100%;
  height: 44px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 14px;
  border: 0;
  background: transparent;
  color: var(--ej-ink);
  font: inherit;
  font-size: 14px;
  font-weight: 550;
  cursor: pointer;
}

.ai-drawer-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.drawer-chevron {
  color: var(--ej-muted);
  transition: transform 180ms ease;
}

.ai-drawer.open .drawer-chevron {
  transform: rotate(180deg);
}

.ai-drawer-body {
  padding: 12px 14px 14px;
  background: var(--ej-surface);
  display: grid;
  gap: 10px;
}

.analysis-status-pill {
  padding: 1px 7px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--ej-ink) 8%, transparent);
  color: var(--ej-muted);
  font-size: 11px;
  font-weight: 500;
}

.analysis-status-pill.ready {
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
}

.analysis-status-pill.failed {
  background: rgba(240, 75, 75, 0.12);
  color: #dc2626;
}

.drawer-state-box {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 12.5px;
  line-height: 1.5;
}

.drawer-state-box.muted {
  color: var(--ej-muted);
}

.drawer-state-box.failed {
  background: rgba(240, 75, 75, 0.08);
  color: #dc2626;
  justify-content: space-between;
}

.retry-analysis-btn {
  padding: 4px 11px;
  border: 0;
  border-radius: 5px;
  background: var(--bili-blue);
  color: #fff;
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.retry-analysis-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.drawer-inline-alert {
  margin: 0;
  padding: 7px 10px;
  border-radius: 6px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 12px;
  line-height: 1.45;
}

.drawer-inline-alert.danger {
  background: rgba(240, 75, 75, 0.1);
  color: #dc2626;
}

.drawer-tabs {
  display: flex;
  gap: 4px;
  padding: 3px;
  border-radius: 6px;
  background: var(--ej-soft);
}

.drawer-tabs button {
  flex: 1;
  padding: 5px 6px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: background 140ms ease, color 140ms ease;
}

.drawer-tabs button.active {
  background: var(--ej-surface);
  color: var(--bili-blue);
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}

.drawer-tab-panel {
  display: grid;
  gap: 10px;
}

.guest-ask-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 6px;
  background: var(--ej-soft);
}

.guest-ask-box p {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--ej-body);
}

.guest-ask-box .bili-action-btn {
  flex-shrink: 0;
}

.ask-form {
  display: grid;
  gap: 8px;
}

.ask-form textarea {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  min-height: 54px;
  padding: 8px 10px;
  border: 1px solid var(--ej-hairline);
  border-radius: 6px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12.5px;
  line-height: 1.5;
  outline: none;
}

.ask-form textarea:focus {
  border-color: var(--bili-blue);
}

.ask-form-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.attach-time-check {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  color: var(--ej-muted);
  cursor: pointer;
  font-variant-numeric: tabular-nums;
}

.bili-action-btn {
  padding: 5px 14px;
  border: 0;
  border-radius: 6px;
  background: var(--bili-blue);
  color: #fff;
  font: inherit;
  font-size: 12.5px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
}

.bili-action-btn:hover:not(:disabled) {
  background: var(--bili-blue-hover);
}

.bili-action-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.qa-list {
  display: grid;
  gap: 10px;
  max-height: 360px;
  overflow-y: auto;
  padding-right: 2px;
}

.qa-item {
  display: grid;
  gap: 7px;
  padding: 10px 11px;
  border-radius: 6px;
  background: var(--ej-canvas);
}

.qa-q {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--ej-ink);
  font-weight: 550;
}

.qa-q-label {
  flex-shrink: 0;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
  font-size: 10.5px;
  font-weight: 600;
}

.qa-q-text {
  overflow-wrap: anywhere;
}

.qa-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 11px;
}

.qa-mode-badge {
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-weight: 500;
}

.qa-mode-badge.model {
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
}

.qa-mode-badge.empty {
  color: var(--ej-muted);
}

.qa-frame-badge {
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(16, 185, 129, 0.12);
  color: #059669;
  font-weight: 500;
}

.qa-at-time {
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.qa-answer {
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--ej-body);
  overflow-wrap: anywhere;
}

.qa-answer :deep(p) {
  margin: 0 0 6px;
}

.qa-answer :deep(p:last-child) {
  margin-bottom: 0;
}

.qa-citations,
.seg-list {
  display: grid;
  gap: 4px;
}

.seg-list {
  max-height: 320px;
  overflow-y: auto;
  padding-right: 2px;
}

.citation-row,
.seg-row {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  width: 100%;
  padding: 6px 8px;
  border: 0;
  border-radius: 5px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font: inherit;
  font-size: 12px;
  line-height: 1.45;
  text-align: left;
  cursor: pointer;
  transition: background 130ms ease, color 130ms ease;
}

.citation-row:hover,
.seg-row:hover,
.seg-row.active {
  background: var(--bili-blue-soft);
  color: var(--ej-ink);
}

.cite-time,
.seg-time {
  flex-shrink: 0;
  color: var(--bili-blue);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}

.cite-kind {
  flex-shrink: 0;
  padding: 0 5px;
  border-radius: 3px;
  background: color-mix(in srgb, var(--ej-ink) 8%, transparent);
  color: var(--ej-muted);
  font-size: 10.5px;
  line-height: 1.6;
}

.cite-kind.frame {
  background: rgba(16, 185, 129, 0.12);
  color: #059669;
}

.cite-kind.mixed {
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
}

.cite-text,
.seg-text {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

.asr-tip,
.seg-empty {
  margin: 0;
  font-size: 12px;
  color: var(--ej-muted);
  line-height: 1.5;
}

.seg-empty {
  padding: 14px 8px;
  text-align: center;
}

.drawer-author-foot {
  display: flex;
  align-items: center;
  gap: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--ej-hairline);
}

.article-draft-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 12px;
  border: 1px solid var(--bili-blue);
  border-radius: 6px;
  background: transparent;
  color: var(--bili-blue);
  font: inherit;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
}

.article-draft-btn:hover:not(:disabled) {
  background: var(--bili-blue-soft);
}

.article-draft-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.author-foot-hint {
  font-size: 11.5px;
  color: var(--ej-muted);
}

.spin {
  animation: watch-spin 1s linear infinite;
}

@keyframes watch-spin {
  to {
    transform: rotate(360deg);
  }
}

/* Draft Preview Dialog */
.draft-preview-dialog {
  display: grid;
  gap: 14px;
}

.draft-preview-notice {
  margin: 0;
  padding: 8px 12px;
  border-radius: 6px;
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
  font-size: 13px;
}

.draft-preview-title {
  display: grid;
  gap: 4px;
  font-size: 16px;
  color: var(--ej-ink);
}

.draft-preview-label {
  font-size: 12px;
  font-weight: 500;
  color: var(--ej-muted);
}

.draft-preview-body {
  max-height: 360px;
  overflow-y: auto;
  padding: 14px 16px;
  border-radius: 8px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-size: 14px;
  line-height: 1.75;
}

.draft-preview-cites {
  display: grid;
  gap: 6px;
}

.draft-dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

/* Danmaku List Drawer */
.danmaku-drawer-body {
  padding: 8px 10px 10px;
}

.dm-table {
  display: grid;
  gap: 6px;
}

.dm-table-head {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) 44px;
  gap: 8px;
  padding: 0 6px 4px;
  border-bottom: 1px solid var(--ej-hairline);
  font-size: 11.5px;
  color: var(--ej-muted);
}

.dm-table-list {
  display: grid;
  gap: 2px;
  max-height: 260px;
  overflow-y: auto;
}

.dm-row {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) 44px;
  align-items: center;
  gap: 8px;
  padding: 5px 6px;
  border-radius: 5px;
  font-size: 12px;
  transition: background 120ms ease;
}

.dm-row:hover {
  background: var(--ej-soft);
}

.dm-row-time {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--bili-blue);
  font: inherit;
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  text-align: left;
  cursor: pointer;
}

.dm-row-text {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  color: var(--ej-body);
}

.dm-row-text > span:last-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dm-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  border: 1px solid rgba(0, 0, 0, 0.18);
}

.dm-row-acts {
  display: flex;
  justify-content: flex-end;
}

.dm-mini-act {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 11.5px;
  cursor: pointer;
}

.dm-mini-act:hover {
  color: var(--bili-blue);
}

.dm-mini-act.danger:hover {
  color: #dc2626;
}

/* Report Dialog */
.report-dialog-body {
  display: grid;
  gap: 12px;
}

.report-preview-quote {
  margin: 0;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 12px;
  border-radius: 6px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 13px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.report-kind-tag {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
  font-size: 11px;
  font-weight: 600;
}

.report-textarea {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  padding: 10px 12px;
  border: 1px solid var(--ej-hairline);
  border-radius: 6px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  line-height: 1.55;
  outline: none;
}

.report-textarea:focus {
  border-color: var(--bili-blue);
}

.ai-drawer-tip {
  margin: 0;
  font-size: 12.5px;
  color: var(--ej-muted);
  line-height: 1.5;
}

.ai-quick-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.prompt-btn {
  padding: 6px 11px;
  border-radius: 6px;
  border: 0;
  background: var(--ej-soft);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background 150ms ease, color 150ms ease;
}

.prompt-btn:hover {
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
}

.ai-open-link {
  justify-self: start;
  color: var(--bili-blue);
  font-size: 12.5px;
  font-weight: 500;
  text-decoration: none;
}

.ai-open-link:hover {
  text-decoration: underline;
}

/* Dense Bilibili Right-Rail Recommendations */
.bili-related {
  display: grid;
  gap: 12px;
  padding-top: 2px;
}

.related-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.related-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  color: var(--ej-ink);
}

.related-more {
  font-size: 12.5px;
  color: var(--ej-muted);
  text-decoration: none;
}

.related-more:hover {
  color: var(--bili-blue);
}

.related-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 12px;
}

.related-card {
  display: grid;
  grid-template-columns: 141px minmax(0, 1fr);
  gap: 10px;
  text-decoration: none;
  color: inherit;
}

.rel-cover {
  position: relative;
  width: 141px;
  height: 80px;
  border-radius: 6px;
  overflow: hidden;
  background: #18181b;
  flex-shrink: 0;
}

.rel-cover-img,
.rel-placeholder {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: transform 240ms ease;
}

.related-card:hover .rel-cover-img {
  transform: scale(1.04);
}

.rel-dur,
.rel-kind-badge {
  position: absolute;
  right: 5px;
  bottom: 5px;
  padding: 2px 5px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.68);
  color: #fff;
  font-size: 11px;
  font-weight: 500;
  line-height: 1.15;
  font-variant-numeric: tabular-nums;
}

.rel-meta {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-width: 0;
  padding: 1px 0;
}

.rel-title {
  margin: 0;
  font-size: 14px;
  font-weight: 500;
  line-height: 1.38;
  color: var(--ej-ink);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  transition: color 140ms ease;
}

.related-card:hover .rel-title {
  color: var(--bili-blue);
}

.rel-up,
.rel-stats {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--ej-muted);
  min-width: 0;
  line-height: 1.3;
}

.rel-up span:last-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.rel-stat-piece {
  display: inline-flex;
  align-items: center;
  gap: 3px;
}

.up-tag {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0 3px;
  height: 14px;
  border-radius: 3px;
  border: 1px solid currentColor;
  font-size: 9px;
  font-weight: 700;
  line-height: 1;
  flex-shrink: 0;
  opacity: 0.8;
}

.related-quiet-empty {
  margin: 0;
  font-size: 13px;
  color: var(--ej-muted);
}

@media (max-width: 1120px) {
  .bili-watch-layout {
    grid-template-columns: minmax(0, 1fr) 310px;
    gap: 22px;
  }

  .related-card {
    grid-template-columns: 122px minmax(0, 1fr);
  }

  .rel-cover {
    width: 122px;
    height: 70px;
  }
}

@media (max-width: 900px) {
  .bili-watch-layout {
    grid-template-columns: 1fr;
    gap: 22px;
  }
}

@media (max-width: 520px) {
  .watch-page {
    padding-inline: 14px;
  }

  .toolbar-left {
    gap: 18px;
  }

  .related-card {
    grid-template-columns: 124px minmax(0, 1fr);
  }

  .rel-cover {
    width: 124px;
    height: 72px;
  }
}
</style>

<style>
#app .watch-page .up-follow.relationship-control {
  flex: 1;
  display: flex;
}

#app .watch-page .up-follow .follow-btn {
  width: 100%;
  height: 30px;
  min-height: 30px;
  padding: 0 14px;
  border: 0;
  border-radius: 6px;
  background: var(--ej-accent);
  color: var(--ej-on-accent, #fff);
  font-size: 13px;
  font-weight: 400;
  box-shadow: none;
  transform: none;
  transition: background 150ms ease;
}

#app .watch-page .up-follow .follow-btn:hover:not(:disabled) {
  background: var(--ej-accent-hover);
  color: var(--ej-on-accent, #fff);
  border-color: transparent;
  box-shadow: none;
  transform: none;
}

#app .watch-page .up-follow .follow-btn.following {
  background: var(--ej-soft);
  color: var(--ej-muted);
  border: 0;
}

#app .watch-page .up-follow .follow-btn.following:hover:not(:disabled) {
  background: color-mix(in srgb, var(--ej-ink) 12%, var(--ej-soft));
  color: var(--ej-ink);
}
</style>

<template>
  <div class="draft-box-page">
    <div class="container">
      <div v-if="pilot==='allowed' || inDirectory" class="workspace-nav" role="group" aria-label="草稿工作区">
        <router-link :to="{ name: 'DraftBox' }" :class="{selected:!inDirectory}">草稿与审核</router-link>
        <router-link v-if="pilot==='allowed' || pilot==='unavailable'" :to="{ name: 'DraftBox', query:{tab:'collab'} }" :class="{selected:inDirectory}">
          <UsersRound :size="17" /> 多人协作
        </router-link>
      </div>
      <template v-if="inDirectory">
        <DraftDirectory v-if="pilot==='allowed'" :key="accessCheck" />
        <ContentState v-else-if="!pilot" kind="loading" title="正在检查协作权限" />
        <ContentState v-else-if="pilot==='unavailable'" kind="error" title="暂时无法检查协作权限" @retry="checkAccess" />
        <ContentState v-else kind="empty" title="当前账号没有协作内测权限" />
      </template>
      <template v-else>
        <div class="page-header">
          <div>
            <h1>草稿与审核</h1>
            <p class="page-description">统一管理文章与视频稿件的草稿、送审与公开状态。审核通过后才会公开展示。</p>
          </div>
          <div class="header-right">
            <span v-if="!loading && !loadError" class="draft-count">
              {{ countSummary }}
            </span>
            <div class="quick-create-links">
              <RouterLink to="/create-article" class="quick-link">写文章</RouterLink>
              <RouterLink to="/submit-video" class="quick-link accent">投稿视频</RouterLink>
              <RouterLink to="/my-media" class="quick-link subtle">我的媒体</RouterLink>
            </div>
          </div>
        </div>

        <div class="filters-bar">
          <div class="type-filters" role="group" aria-label="按内容类型筛选">
            <button
              v-for="tab in typeTabs"
              :key="tab.value"
              type="button"
              :class="{ active: typeFilter === tab.value }"
              :aria-pressed="typeFilter === tab.value"
              @click="changeTypeFilter(tab.value)"
            >
              {{ tab.label }}
            </button>
          </div>

          <div class="revision-filters" role="group" aria-label="按审核状态筛选">
            <button
              v-for="tab in stateTabs"
              :key="tab.value"
              type="button"
              :class="{ active: stateFilter === tab.value }"
              :aria-pressed="stateFilter === tab.value"
              @click="changeStateFilter(tab.value)"
            >
              {{ tab.label }}
            </button>
          </div>
        </div>

        <ContentState v-if="loading" kind="loading" title="正在加载创作列表" />
        <ContentState v-else-if="loadError" kind="error" title="创作列表暂时无法加载" :description="loadError" @retry="fetchCreations" />

        <div v-else-if="records.length === 0" class="empty-state">
          <div class="empty-icon">
            <svg viewBox="0 0 24 24" fill="currentColor">
              <path d="M14 2H6c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6zm2 16H8v-2h8v2zm0-4H8v-2h8v2zm-3-5V3.5L18.5 9H13z"/>
            </svg>
          </div>
          <p>{{ emptyTitle }}</p>
          <span class="empty-description">{{ emptyDescription }}</span>
          <div class="empty-actions">
            <button v-if="stateFilter !== '' || typeFilter !== 'all'" type="button" class="draft-button secondary" @click="resetFilters">查看全部</button>
            <button type="button" class="draft-button primary" @click="$router.push('/create-article')">写文章 <span aria-hidden="true">↗</span></button>
            <button type="button" class="draft-button secondary" @click="$router.push('/submit-video')">投稿视频 <span aria-hidden="true">↗</span></button>
          </div>
        </div>

        <div v-else class="draft-list">
          <article
            v-for="item in records"
            :key="creationRecordKey(item)"
            :ref="(el) => registerVideoCardEl(item, el as HTMLElement | null)"
            class="draft-card"
            :class="`type-${item.type}`"
          >
            <!-- Cover -->
            <div class="draft-cover">
              <template v-if="item.type === 'article'">
                <img
                  v-if="item.coverImage"
                  :src="getThumbUrl(getImageUrl(item.coverImage)) || getImageUrl(item.coverImage)"
                  alt="文章封面"
                  @error="handleArticleCoverError($event, item.coverImage)"
                />
                <div v-else class="draft-placeholder" aria-hidden="true">
                  <span class="placeholder-label">ARTICLE DRAFT</span>
                  <svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M13 6h15l9 9v27H13zM28 6v10h9M19 24h12M19 30h12M19 36h7"/></svg>
                  <span class="placeholder-version">{{ item.version ? `VERSION ${String(item.version).padStart(2, '0')}` : 'DRAFT' }}</span>
                </div>
              </template>
              <template v-else>
                <img
                  v-if="videoCoverUrl(item) && !brokenVideoCovers[item.id]"
                  :src="videoCoverUrl(item)"
                  :alt="item.title || '视频封面'"
                  loading="lazy"
                  @error="brokenVideoCovers[item.id] = true"
                />
                <div v-else class="draft-placeholder video-placeholder" aria-hidden="true">
                  <span class="placeholder-label">VIDEO STUDIO</span>
                  <Film :size="30" />
                  <span class="placeholder-version">{{ mediaStatusLabel(item.mediaStatus) }}</span>
                </div>
              </template>
            </div>

            <!-- Content -->
            <div class="draft-content">
              <div class="revision-label">
                <span class="type-pill" :class="item.type">{{ item.type === 'video' ? '视频' : '文章' }}</span>
                <span class="revision-badge" :class="`state-${item.state}`">
                  {{ displayCardState(item) }}
                </span>

                <!-- Independent video publicationStatus & mediaStatus badges -->
                <template v-if="item.type === 'video'">
                  <span
                    v-if="item.publicationStatus"
                    class="pub-badge"
                    :class="item.publicationStatus"
                  >
                    {{ publicationStatusLabel(item.publicationStatus) }}
                  </span>
                  <span
                    v-if="item.mediaStatus"
                    class="media-badge"
                    :class="item.mediaStatus"
                  >
                    {{ mediaStatusLabel(item.mediaStatus) }}
                  </span>
                </template>
                <template v-else>
                  <span v-if="item.version">V{{ item.version }}</span>
                  <span v-if="item.hasPublishedVersion === 1 && item.state !== 2" class="public-version">旧版继续公开</span>
                </template>
              </div>

              <h3 class="draft-title">{{ item.title || (item.type === 'video' ? '未命名视频稿件' : '无标题') }}</h3>
              <p class="draft-summary">
                {{
                  stripHtmlTags(
                    item.summary ||
                      (item.type === 'video'
                        ? '还没有简介，点击继续编辑完善视频信息。'
                        : '还没有摘要，继续编辑来完善这篇文章。'),
                  )
                }}
              </p>

              <!-- Review / Removal reason -->
              <p v-if="showItemReason(item)" class="revision-reason">
                <strong>{{ item.type === 'video' ? reviewReasonLabel(item.publicationStatus) : '审核意见' }}</strong>
                <span>{{ item.reviewReason }}</span>
              </p>

              <div class="draft-footer">
                <div class="draft-meta-group">
                  <span v-if="item.updatedAt" class="draft-meta">最后编辑 {{ dateTimeLabel(item.updatedAt) }}</span>
                  <span v-if="item.submittedAt" class="draft-meta">送审于 {{ dateTimeLabel(item.submittedAt) }}</span>
                </div>

                <!-- Article Actions -->
                <div v-if="item.type === 'article'" class="draft-actions">
                  <RouterLink
                    v-if="item.hasPublishedVersion === 1"
                    :to="`/article/${item.id}`"
                    target="_blank"
                    class="draft-button secondary link-btn"
                  >
                    查看公开 ↗
                  </RouterLink>
                  <button
                    v-if="item.state !== 1"
                    type="button"
                    class="draft-button primary"
                    :disabled="isBusy(item)"
                    @click="editArticle(item.id)"
                  >
                    {{ item.state === 2 ? '创建修改草稿' : '继续编辑' }} <span aria-hidden="true">↗</span>
                  </button>
                  <button
                    v-if="item.state === 0 || item.state === 3 || item.state === 4"
                    type="button"
                    class="draft-button secondary"
                    :disabled="isBusy(item)"
                    @click="publishArticle(item)"
                  >
                    提交审核
                  </button>
                  <button
                    v-else-if="item.state === 1"
                    type="button"
                    class="draft-button secondary"
                    :disabled="isBusy(item)"
                    @click="withdrawArticle(item)"
                  >
                    撤回审核
                  </button>
                  <button
                    type="button"
                    class="draft-button quiet"
                    :disabled="isBusy(item)"
                    @click="openArticleHistory(item)"
                  >
                    版本历史
                  </button>
                  <button
                    v-if="item.state === 0 || item.state === 3 || item.state === 4"
                    type="button"
                    class="draft-button quiet danger"
                    :disabled="isBusy(item)"
                    @click="item.hasPublishedVersion === 1 ? discardArticle(item) : deleteArticle(item)"
                  >
                    {{ item.hasPublishedVersion === 1 ? '丢弃修改' : '删除' }}
                  </button>
                </div>

                <!-- Video Actions -->
                <div v-else class="draft-actions">
                  <RouterLink
                    v-if="item.hasPublishedVersion === 1 || item.publicationStatus === 'published'"
                    :to="`/video/${item.id}`"
                    target="_blank"
                    class="draft-button secondary link-btn"
                  >
                    查看公开 ↗
                  </RouterLink>
                  <button
                    v-if="item.state !== 1"
                    type="button"
                    class="draft-button primary"
                    :disabled="isBusy(item)"
                    @click="editVideo(item.id)"
                  >
                    {{ item.state === 2 ? '编辑视频资料' : '继续编辑' }} <span aria-hidden="true">↗</span>
                  </button>
                  <button
                    v-if="item.state === 0 && item.mediaStatus === 'ready'"
                    type="button"
                    class="draft-button secondary"
                    :disabled="isBusy(item)"
                    @click="submitVideo(item)"
                  >
                    提交审核
                  </button>
                  <button
                    v-if="canWithdrawVideo(item)"
                    type="button"
                    class="draft-button secondary"
                    :disabled="isBusy(item)"
                    @click="withdrawVideo(item)"
                  >
                    {{ item.state === 1 || item.publicationStatus === 'pending' ? '撤回审核' : '撤回公开' }}
                  </button>
                  <button
                    v-if="item.state === 0 || item.state === 3 || item.state === 4"
                    type="button"
                    class="draft-button quiet danger"
                    :disabled="isBusy(item)"
                    @click="discardOrDeleteVideo(item)"
                  >
                    {{ item.hasPublishedVersion === 1 ? '丢弃修改' : '删除稿件' }}
                  </button>
                </div>
              </div>
            </div>
          </article>
        </div>

        <!-- 分页 -->
        <div v-if="!loading && !loadError && records.length > 0" class="pagination">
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
      </template>
    </div>

    <ArticleRevisionHistory
      v-if="historyArticle"
      v-model="showHistory"
      :article-id="historyArticle.articleId"
      :revision-id="historyArticle.revisionId"
      :lock-version="historyArticle.lockVersion"
      :initial-revision-id="historyArticle.initialRevisionId"
      :pending="historyArticle.revisionState === 1"
      @restored="fetchCreations"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Film, UsersRound } from '@lucide/vue'
import { useAuthDialog } from '@/composables/useAuthDialog'
import ArticleRevisionHistory from '@/components/ArticleRevisionHistory.vue'
import ContentState from '@/components/ContentState.vue'
import { confirmAction, errorMessage, notify } from '@/utils/feedback'
import { latestRequest } from '@/utils/latestRequest'
import { checkPilotAccess, type PilotAccess } from '@/collab/access'
import { bindDraftSession } from '@/collab/session'
import request from '../utils/request'
import { articleCoverUrl, DEFAULT_ARTICLE_COVER, getThumbUrl } from '../utils/image'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from '../utils/eventBus'
import {
  coverContentUrl,
  creationRecordKey,
  creationStateLabel,
  dateTimeLabel,
  extractApiError,
  mediaStatusLabel,
  publicationStatusLabel,
  reviewReasonLabel,
  type CreationPage,
  type CreationRecord,
} from '@/utils/videoChannel'

const router = useRouter()
const route = useRoute()
const notificationRequest = latestRequest()
const DraftDirectory = defineAsyncComponent(() => import('@/components/editor/DraftDirectory.vue'))

const pilot = ref<PilotAccess>()
let currentSession = bindDraftSession()
const inDirectory = computed(() => import.meta.env.VITE_COLLAB_ENABLED === 'true' && route.query.tab === 'collab')
let accessCheck = 0

async function checkAccess() {
  const attempt = ++accessCheck
  pilot.value = undefined
  currentSession = bindDraftSession()
  const result = await checkPilotAccess()
  if (attempt === accessCheck) pilot.value = result
}

function onAccountChange() {
  if (!currentSession()) void checkAccess()
}

// Unified creation list state
const records = ref<CreationRecord[]>([])
const loading = ref(false)
const loadError = ref('')
const total = ref(0)
const currentPage = ref(1)
const totalPages = ref(0)
const typeFilter = ref<'all' | 'article' | 'video'>('all')
const stateFilter = ref<'' | '0' | '1' | '2' | '3' | '4'>('')
const busyKeys = ref(new Set<string>())
const requests = latestRequest()

const typeTabs = [
  { value: 'all' as const, label: '全部作品' },
  { value: 'article' as const, label: '文章' },
  { value: 'video' as const, label: '视频' },
]

const stateTabs = [
  { value: '' as const, label: '全部状态' },
  { value: '0' as const, label: '草稿' },
  { value: '1' as const, label: '待审核' },
  { value: '2' as const, label: '已发布' },
  { value: '3' as const, label: '已驳回' },
  { value: '4' as const, label: '已撤回' },
]

const countSummary = computed(() => {
  const typeLabel = typeFilter.value === 'article' ? '文章' : typeFilter.value === 'video' ? '视频' : '作品'
  if (stateFilter.value !== '') {
    return `${creationStateLabel(Number(stateFilter.value))} · ${total.value} 件${typeLabel}`
  }
  return `共 ${total.value} 件${typeLabel}`
})

const emptyTitle = computed(() => {
  if (stateFilter.value !== '') return `暂无${creationStateLabel(Number(stateFilter.value))}作品`
  if (typeFilter.value === 'video') return '还没有视频稿件'
  if (typeFilter.value === 'article') return '还没有文章稿件'
  return '还没有创作内容'
})

const emptyDescription = computed(() => {
  if (stateFilter.value !== '' || typeFilter.value !== 'all') {
    return '切换类型或状态筛选，查看其他草稿与审核记录。'
  }
  return '写一篇文章或投稿一段视频，保存草稿后随时继续。'
})

// Lazy play-ticket authorization for visible private video covers
const authorizedVideoCovers = ref<Record<string, boolean>>({})
const authorizingVideoCovers = new Set<string>()
const brokenVideoCovers = ref<Record<string, boolean>>({})
const cardElements = new Map<HTMLElement, string>()
let coverObserver: IntersectionObserver | null = null

function ensureCoverObserver() {
  if (coverObserver || typeof IntersectionObserver === 'undefined') return
  coverObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue
        const mediaId = cardElements.get(entry.target as HTMLElement)
        if (mediaId) {
          coverObserver?.unobserve(entry.target)
          void authorizePrivateVideoCover(mediaId)
        }
      }
    },
    { rootMargin: '120px 0px' },
  )
}

async function authorizePrivateVideoCover(mediaId: string) {
  if (authorizedVideoCovers.value[mediaId] || authorizingVideoCovers.has(mediaId)) return
  authorizingVideoCovers.add(mediaId)
  try {
    await request.post(`/media/${mediaId}/play`)
    authorizedVideoCovers.value = { ...authorizedVideoCovers.value, [mediaId]: true }
    if (brokenVideoCovers.value[mediaId]) {
      const next = { ...brokenVideoCovers.value }
      delete next[mediaId]
      brokenVideoCovers.value = next
    }
  } catch {
    // Keep placeholder if private cover ticket cannot be acquired
  } finally {
    authorizingVideoCovers.delete(mediaId)
  }
}

function registerVideoCardEl(item: CreationRecord, el: HTMLElement | null) {
  if (item.type !== 'video' || item.mediaStatus !== 'ready') return
  const isPublic = item.hasPublishedVersion === 1 || item.publicationStatus === 'published'
  if (isPublic || authorizedVideoCovers.value[item.id]) return
  if (!el) return
  if (typeof IntersectionObserver === 'undefined') {
    void authorizePrivateVideoCover(item.id)
    return
  }
  ensureCoverObserver()
  cardElements.set(el, item.id)
  coverObserver?.observe(el)
}

function videoCoverUrl(item: CreationRecord): string {
  if (item.type !== 'video' || item.mediaStatus !== 'ready') return ''
  const isPublic = item.hasPublishedVersion === 1 || item.publicationStatus === 'published'
  if (!isPublic && !authorizedVideoCovers.value[item.id]) return ''
  return coverContentUrl(item.id, item.editVersion)
}

// Article history modal & notification deep link
const historyArticle = ref<any>()
const showHistory = ref(false)

watch(
  () => [route.query.articleId, route.query.revisionId],
  async () => {
    const ticket = notificationRequest.begin()
    showHistory.value = false
    const aid = route.query.articleId
    const rid = route.query.revisionId
    if (inDirectory.value) return
    if (typeof aid !== 'string' || !/^\d+$/.test(aid)) return
    if (rid !== undefined && (typeof rid !== 'string' || !/^\d+$/.test(rid))) return
    try {
      const result: any = await request.get(`/article/${aid}/edit`, { signal: ticket.signal })
      if (!ticket.isCurrent()) return
      historyArticle.value = { ...result.data, articleId: aid, initialRevisionId: rid }
      showHistory.value = true
    } catch (e) {
      if (ticket.isCurrent()) notify.error(errorMessage(e, '该文章已删除或暂时无法查看审核结果'))
    }
  },
  { immediate: true },
)

function openArticleHistory(item: CreationRecord) {
  historyArticle.value = {
    articleId: item.id,
    revisionId: item.revisionId || undefined,
    lockVersion: item.editVersion,
    revisionState: item.state,
  }
  showHistory.value = true
}

function isBusy(item: CreationRecord) {
  return busyKeys.value.has(creationRecordKey(item))
}

function setBusy(item: CreationRecord, active: boolean) {
  const key = creationRecordKey(item)
  const next = new Set(busyKeys.value)
  if (active) next.add(key)
  else next.delete(key)
  busyKeys.value = next
}

function displayCardState(item: CreationRecord): string {
  if (item.state === 0 && item.hasPublishedVersion === 1) return '修改草稿'
  return creationStateLabel(item.state)
}

function showItemReason(item: CreationRecord): boolean {
  if (!item.reviewReason) return false
  if (item.type === 'video') {
    return (
      item.publicationStatus === 'removed' ||
      item.publicationStatus === 'rejected' ||
      item.state === 3
    )
  }
  return item.state === 3
}

function canWithdrawVideo(item: CreationRecord): boolean {
  return (
    item.state === 1 ||
    item.state === 2 ||
    item.hasPublishedVersion === 1 ||
    item.publicationStatus === 'pending' ||
    item.publicationStatus === 'published'
  )
}

function changeTypeFilter(next: 'all' | 'article' | 'video') {
  if (typeFilter.value === next && !loadError.value) return
  typeFilter.value = next
  currentPage.value = 1
  void fetchCreations()
}

function changeStateFilter(next: '' | '0' | '1' | '2' | '3' | '4') {
  if (stateFilter.value === next && !loadError.value) return
  stateFilter.value = next
  currentPage.value = 1
  void fetchCreations()
}

function resetFilters() {
  typeFilter.value = 'all'
  stateFilter.value = ''
  currentPage.value = 1
  void fetchCreations()
}

async function fetchCreations() {
  const ticket = requests.begin()
  loadError.value = ''
  loading.value = true
  try {
    const params: Record<string, string | number> = {
      type: typeFilter.value,
      page: currentPage.value,
      size: 20,
    }
    if (stateFilter.value !== '') {
      params.state = Number(stateFilter.value)
    }
    const res = await request.get<CreationPage>('/creations', {
      params,
      signal: ticket.signal,
    })
    if (!ticket.isCurrent()) return
    if (res.code === 200 && res.data) {
      records.value = Array.isArray(res.data.records) ? res.data.records : []
      totalPages.value = res.data.pages || 0
      total.value = res.data.total || 0
      if (currentPage.value > Math.max(1, totalPages.value)) {
        currentPage.value = Math.max(1, totalPages.value)
        await fetchCreations()
      }
    } else {
      throw new Error('创作列表暂时不可用，请重新加载')
    }
  } catch (error) {
    if (ticket.isCurrent()) loadError.value = errorMessage(error, '请检查网络后重试')
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}

function changePage(page: number) {
  currentPage.value = page
  void fetchCreations()
  window.scrollTo(0, 0)
}

// --- Article actions (mapped from CreationRecord) ---
function editArticle(articleId: string) {
  void router.push(`/edit-article?id=${articleId}`)
}

async function publishArticle(item: CreationRecord) {
  if (isBusy(item)) return
  setBusy(item, true)
  try {
    const ok = await confirmAction(
      `将「${item.title || '无标题'}」提交给管理员审核。${
        item.hasPublishedVersion === 1
          ? '审核期间，当前公开版本保持不变；通过后更新正文。'
          : '审核通过后，这篇文章才会公开。'
      }`,
      '提交审核',
      { confirmText: '提交审核' },
    )
    if (!ok) return
    const res = await request.post(`/article/${item.id}/publish`, {
      expectedRevisionId: item.revisionId,
      expectedLockVersion: item.editVersion,
    })
    if (res.code === 200) {
      notify.success('已提交审核')
      await fetchCreations()
    }
  } catch (error) {
    notify.error(errorMessage(error, '提交审核失败，请重试'))
  } finally {
    setBusy(item, false)
  }
}

async function withdrawArticle(item: CreationRecord) {
  await articleRevisionAction(item, 'withdraw', '撤回后可以修改，该版本不再接受审核。', '已撤回审核')
}

async function discardArticle(item: CreationRecord) {
  await articleRevisionAction(
    item,
    'discard',
    '丢弃这份修改草稿？公开版本保持不变，历史快照仍然保留。',
    '已丢弃修改',
  )
}

async function articleRevisionAction(
  item: CreationRecord,
  action: string,
  message: string,
  success: string,
) {
  if (isBusy(item) || !item.revisionId) return
  setBusy(item, true)
  try {
    if (!(await confirmAction(message, '确认操作'))) return
    await request.post(`/article/${item.id}/revisions/${item.revisionId}/${action}`)
    notify.success(success)
    await fetchCreations()
  } catch (error) {
    notify.error(errorMessage(error, '操作失败，请刷新后重试'))
  } finally {
    setBusy(item, false)
  }
}

async function deleteArticle(item: CreationRecord) {
  if (isBusy(item)) return
  setBusy(item, true)
  try {
    const ok = await confirmAction('确定删除这篇草稿吗？删除后无法继续编辑。', '删除草稿', {
      confirmText: '删除草稿',
      type: 'error',
    })
    if (!ok) return
    const res = await request.delete(`/article/${item.id}`)
    if (res.code === 200) {
      notify.success('草稿已删除')
      await fetchCreations()
    }
  } catch (error) {
    notify.error(errorMessage(error, '删除失败，请重试'))
  } finally {
    setBusy(item, false)
  }
}

// --- Video actions (strict editVersion + NEVER DELETE /media/{id}) ---
function editVideo(mediaId: string) {
  void router.push(`/submit-video/${mediaId}`)
}

async function submitVideo(item: CreationRecord) {
  if (isBusy(item)) return
  setBusy(item, true)
  try {
    const ok = await confirmAction(
      item.hasPublishedVersion === 1
        ? `将「${item.title || '未命名视频'}」提交审核。重新送审会先撤下当前公开版本，审核通过后重新公开。`
        : `将「${item.title || '未命名视频'}」提交管理员审核，审核通过后公开播放。`,
      '提交视频审核',
      { confirmText: '提交审核' },
    )
    if (!ok) return
    await request.post(`/media/submissions/${item.id}/submit`, null, {
      params: { editVersion: item.editVersion },
    })
    notify.success('视频已提交审核')
    await fetchCreations()
  } catch (error) {
    const info = extractApiError(error, '提交审核失败，请进入投稿页检查标题和分类后重试')
    notify.error(info.message)
    if (info.status === 422) {
      void router.push(`/submit-video/${item.id}`)
    } else if (info.status === 409) {
      await fetchCreations()
    }
  } finally {
    setBusy(item, false)
  }
}

async function withdrawVideo(item: CreationRecord) {
  if (isBusy(item)) return
  setBusy(item, true)
  try {
    const isPending = item.state === 1 || item.publicationStatus === 'pending'
    const ok = await confirmAction(
      isPending
        ? '撤回审核后可继续修改资料或更换封面。确认撤回？'
        : '撤回公开后访客将无法继续播放，未提交的修改草稿会保留。确认撤回？',
      isPending ? '撤回审核' : '撤回公开',
      { confirmText: '确认撤回' },
    )
    if (!ok) return
    await request.post(`/media/submissions/${item.id}/withdraw`, null, {
      params: { editVersion: item.editVersion },
    })
    notify.success(isPending ? '已撤回审核' : '已撤回公开')
    await fetchCreations()
  } catch (error) {
    const info = extractApiError(error, '撤回失败，请刷新后重试')
    notify.error(info.message)
    if (info.status === 409) await fetchCreations()
  } finally {
    setBusy(item, false)
  }
}

async function discardOrDeleteVideo(item: CreationRecord) {
  if (isBusy(item)) return
  setBusy(item, true)
  try {
    const hasPublic = item.hasPublishedVersion === 1
    const ok = await confirmAction(
      hasPublic
        ? '确定丢弃这份视频修改草稿吗？当前公开视频与底层素材均不受影响。'
        : '确定删除此视频稿件记录吗？底层视频素材会保留在「我的媒体」中，不会被删除。',
      hasPublic ? '丢弃修改' : '删除稿件',
      { confirmText: hasPublic ? '丢弃修改' : '删除稿件', type: 'warning' },
    )
    if (!ok) return
    // Strictly DELETE /media/submissions/{id}?editVersion=N — NEVER DELETE /media/{id}!
    await request.delete(`/media/submissions/${item.id}`, {
      params: { editVersion: item.editVersion },
    })
    notify.success(hasPublic ? '已丢弃未提交修改' : '视频稿件已删除，底层素材已保留')
    await fetchCreations()
  } catch (error) {
    const info = extractApiError(error, '操作失败，请刷新后重试')
    notify.error(info.message)
    if (info.status === 409) await fetchCreations()
  } finally {
    setBusy(item, false)
  }
}

const getImageUrl = (url?: string | null) => articleCoverUrl(url || undefined, DEFAULT_ARTICLE_COVER)

function handleArticleCoverError(e: Event, originalCover?: string | null) {
  const target = e.target as HTMLImageElement
  const currentSrc = target.src
  if (currentSrc.includes('/thumbnails/') && originalCover) {
    target.src = getImageUrl(originalCover)
    return
  }
  target.src = DEFAULT_ARTICLE_COVER
}

function stripHtmlTags(str: string): string {
  if (!str) return ''
  return str.replace(/<[^>]*>/g, '')
}

const openAuthDialog = useAuthDialog(() => location.reload())

function handleAuthExpired() {
  accessCheck++
  pilot.value = 'denied'
  openAuthDialog()
}

onMounted(() => {
  eventBus.on(EVENT_AUTH_EXPIRED, handleAuthExpired)
  eventBus.on(EVENT_AUTH_CHANGED, onAccountChange)
  window.addEventListener('storage', onAccountChange)
  void checkAccess()
  if (!inDirectory.value) void fetchCreations()
})

watch(inDirectory, (active) => {
  if (active) {
    requests.cancel()
    showHistory.value = false
  } else {
    void fetchCreations()
  }
})

onUnmounted(() => {
  requests.cancel()
  notificationRequest.cancel()
  coverObserver?.disconnect()
  coverObserver = null
  cardElements.clear()
  accessCheck++
  eventBus.off(EVENT_AUTH_EXPIRED, handleAuthExpired)
  eventBus.off(EVENT_AUTH_CHANGED, onAccountChange)
  window.removeEventListener('storage', onAccountChange)
})
</script>

<style scoped>
.workspace-nav { display:flex; gap:4px; margin-bottom:24px; width:fit-content; padding:4px; border:1px solid var(--ej-ink); border-radius:24px; background:var(--ej-surface); }
.workspace-nav a { display:inline-flex; align-items:center; justify-content:center; gap:7px; padding:9px 16px; color:var(--ej-ink); font-weight:600; font-size:14px; text-decoration:none; border-radius:20px; }
.workspace-nav a.selected { background:var(--ej-ink); color:var(--ej-surface); }
.workspace-nav a:not(.selected):hover { background:var(--studio-lime); color:var(--ej-on-color); }

.draft-box-page {
  display: flow-root;
  font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
  min-height: 100vh;
  position: relative;
}

.draft-box-page::before {
  content: '';
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: var(--ej-canvas);
  z-index: -2;
}

#app .draft-box-page .container { margin: 110px auto 50px; padding: 0 24px; }
.page-header { display: flex; align-items: flex-end; justify-content: space-between; gap: 20px; margin-bottom: 22px; flex-wrap: wrap; }
.page-header h1 { font-size: 28px; margin: 0; }
.page-description { color: var(--ej-muted); font-size: 13px; line-height: 1.8; margin: 8px 0 0; }
.header-right { display: flex; flex-direction: column; align-items: flex-end; gap: 10px; }
.draft-count { font-size: 13px; color: var(--ej-muted); white-space: nowrap; }
.quick-create-links { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.quick-link { display: inline-flex; align-items: center; padding: 7px 14px; border-radius: 999px; border: 1px solid var(--ej-ink); background: var(--ej-surface); color: var(--ej-ink); font-size: 12.5px; font-weight: 650; text-decoration: none; transition: background 160ms ease; }
.quick-link.accent { background: var(--studio-lime); color: #11110f; }
.quick-link.subtle { border-color: var(--ej-line); color: var(--ej-muted); }
.quick-link:hover { background: var(--studio-lime); border-color: var(--ej-ink); color: #11110f; }

.filters-bar { display: flex; flex-direction: column; gap: 12px; margin-bottom: 24px; }
.type-filters { display: flex; gap: 8px; flex-wrap: wrap; }
.type-filters button { padding: 7px 16px; border: 1px solid var(--ej-ink); border-radius: 999px; background: var(--ej-surface); color: var(--ej-ink); font: inherit; font-size: 13px; font-weight: 650; cursor: pointer; transition: background 160ms ease, color 160ms ease; }
.type-filters button.active { background: var(--ej-ink); color: var(--ej-surface); }
.type-filters button:not(.active):hover { background: var(--studio-lime); color: var(--ej-on-color); }

.revision-filters { display: flex; gap: 8px; flex-wrap: wrap; }
.revision-filters button { padding: 7px 16px; border: 1px solid var(--ej-line); border-radius: 999px; color: var(--ej-ink); background: transparent; font: inherit; font-size: 13px; cursor: pointer; transition: background 180ms, border-color 180ms; }
.revision-filters button:hover { background: var(--ej-surface); border-color: var(--ej-ink); }
.revision-filters button.active { background: var(--studio-lime); border-color: var(--ej-ink); color: var(--ej-on-color); }

.draft-list { display: flex; flex-direction: column; gap: 18px; }
#app .draft-box-page .draft-card { display: grid; grid-template-columns: 168px minmax(0, 1fr); align-items: start; gap: 22px; padding: 22px; overflow: hidden; }
.draft-cover { width: 168px; aspect-ratio: 16 / 10; position: relative; overflow: hidden; border-radius: 12px; background: var(--ej-canvas); border: 1px solid var(--ej-line); }
.draft-cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
.draft-placeholder { display: flex; flex-direction: column; align-items: center; justify-content: space-between; height: 100%; padding: 12px 8px 10px; color: var(--ej-on-color); background: linear-gradient(135deg, #eff4d6 0%, #eff4d6 65%, #e3e9cc 65%); }
.draft-placeholder.video-placeholder { background: linear-gradient(135deg, #1f222a 0%, #15171d 100%); color: #e4e4e7; }
.draft-placeholder svg { width: 34px; height: 34px; }
.placeholder-label { font-size: 8px; letter-spacing: 1px; }
.placeholder-version { font-size: 10px; letter-spacing: 1px; }

.draft-content { min-width: 0; }
.revision-label { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 11px; color: var(--ej-muted); margin-bottom: 10px; }
.type-pill { display: inline-flex; align-items: center; padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 700; border: 1px solid var(--ej-ink); background: var(--ej-surface); color: var(--ej-ink); }
.type-pill.video { background: color-mix(in srgb, var(--studio-violet) calc(var(--ej-tint) * 0.4), var(--ej-surface)); }

.revision-badge,
.pub-badge,
.media-badge { display: inline-flex; align-items: center; gap: 5px; border-radius: 999px; padding: 3px 9px; font-weight: 650; font-size: 11px; }
.revision-badge { color: color-mix(in srgb, #56613f var(--ej-shade), var(--ej-ink)); background: var(--ej-canvas); }
.revision-badge::before { content: ''; width: 5px; height: 5px; background: currentColor; border-radius: 50%; }
.revision-badge.state-1 { background: color-mix(in srgb, #fff0d1 var(--ej-tint), var(--ej-surface)); color: color-mix(in srgb, #8b631a var(--ej-shade), var(--ej-ink)); }
.revision-badge.state-2 { background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.55), var(--ej-surface)); color: var(--ej-ink); }
.revision-badge.state-3 { background: color-mix(in srgb, #ffe4dc var(--ej-tint), var(--ej-surface)); color: color-mix(in srgb, #994735 var(--ej-shade), var(--ej-ink)); }
.revision-badge.state-4 { background: var(--ej-canvas); color: var(--ej-body); }

.pub-badge { border: 1px solid var(--ej-line); background: var(--ej-surface); color: var(--ej-body); }
.pub-badge.published { background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.45), var(--ej-surface)); border-color: var(--ej-ink); color: var(--ej-ink); }
.pub-badge.pending { background: color-mix(in srgb, #fff0d1 var(--ej-tint), var(--ej-surface)); color: color-mix(in srgb, #8b631a var(--ej-shade), var(--ej-ink)); }
.pub-badge.rejected,
.pub-badge.removed { background: color-mix(in srgb, #ffe4dc var(--ej-tint), var(--ej-surface)); color: color-mix(in srgb, #994735 var(--ej-shade), var(--ej-ink)); border-color: color-mix(in srgb, #c85c45 35%, transparent); }

.media-badge { border: 1px solid var(--ej-line); background: var(--ej-canvas); color: var(--ej-muted); }
.media-badge.ready { color: color-mix(in srgb, #3d6b1e var(--ej-shade), var(--ej-ink)); }
.media-badge.failed { color: #b44a36; }

.public-version { padding-left: 10px; border-left: 1px solid var(--ej-line); }
#app .draft-box-page .draft-title { font-size: 18px; line-height: 1.5; margin: 0 0 8px; overflow-wrap: anywhere; }
#app .draft-box-page .draft-summary { font-size: 13px; line-height: 1.8; color: var(--ej-muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; margin: 0; }
.revision-reason { display: flex; gap: 10px; padding: 10px 12px; margin-top: 12px; background: color-mix(in srgb, #fff1e9 var(--ej-tint), var(--ej-surface)); border-left: 2px solid var(--studio-coral); border-radius: 0 8px 8px 0; font-size: 13px; line-height: 1.7; color: color-mix(in srgb, #8b4939 var(--ej-shade), var(--ej-ink)); overflow-wrap: anywhere; }
.revision-reason strong { flex-shrink: 0; font-weight: 700; }

.draft-footer { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px 20px; margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--ej-line); }
.draft-meta-group { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.draft-meta { color: var(--ej-muted); font-size: 11.5px; font-variant-numeric: tabular-nums; }
.draft-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.draft-button { display: inline-flex; align-items: center; justify-content: center; gap: 8px; border: 1px solid transparent; border-radius: 999px; padding: 8px 14px; min-height: 36px; font: inherit; font-size: 12px; cursor: pointer; white-space: nowrap; color: var(--ej-ink); background: transparent; text-decoration: none; transition: background 180ms, box-shadow 200ms, border-color 180ms; }
.draft-button.primary { background: var(--ej-ink); color: var(--ej-surface); border-color: var(--ej-ink); }
.draft-button.secondary { border-color: var(--ej-line); }
.draft-button:not(:disabled):hover { background: var(--studio-lime); border-color: var(--ej-ink); color: var(--ej-on-color); }
.draft-button.primary:not(:disabled):hover { box-shadow: 2px 2px 0 var(--ej-ink); }
.draft-button.quiet { color: var(--ej-muted); padding: 8px 10px; }
.draft-button.danger:not(:disabled):hover { color: color-mix(in srgb, #994735 var(--ej-shade), var(--ej-ink)); background: color-mix(in srgb, #ffe4dc var(--ej-tint), var(--ej-surface)); border-color: transparent; }
.draft-button:disabled { opacity: .45; cursor: not-allowed; }
button:focus-visible { outline: 2px solid var(--ej-ink); outline-offset: 3px; }

.empty-state { text-align: center; padding: 70px 20px; color: var(--ej-muted); }
.empty-icon { width: 50px; height: 50px; margin: 0 auto 18px; opacity: .4; }
.empty-icon svg { width: 100%; height: 100%; }
.empty-description { display: block; font-size: 13px; margin-top: 10px; }
.empty-actions { display: flex; justify-content: center; flex-wrap: wrap; gap: 10px; margin-top: 22px; }
.pagination { display: flex; justify-content: center; align-items: center; gap: 20px; margin-top: 30px; }
.page-btn { padding: 9px 22px; font-size: 13px; cursor: pointer; }
.page-info { color: var(--ej-muted); font-size: 12px; }

@media (max-width: 768px) {
  #app .draft-box-page .container { margin-top: 86px; padding: 0 16px; }
  .page-header { flex-wrap: wrap; gap: 12px; margin-bottom: 18px; }
  .page-header h1 { font-size: 24px; }
  .header-right { align-items: flex-start; }
  #app .draft-box-page .draft-card { grid-template-columns: 112px minmax(0, 1fr); padding: 18px; gap: 14px; }
  .draft-cover { width: 112px; }
  #app .draft-box-page .draft-title { font-size: 16px; }
  .draft-footer { flex-direction: column; align-items: flex-start; }
  .draft-actions { gap: 6px; }
}

@media (max-width: 480px) {
  .page-description { font-size: 12px; }
  .revision-filters { gap: 6px; }
  .revision-filters button,
  .type-filters button { padding: 6px 12px; font-size: 12px; }
  #app .draft-box-page .draft-card { grid-template-columns: minmax(0, 1fr); padding: 18px; gap: 14px; }
  .draft-cover { width: 100%; }
  .draft-placeholder { flex-direction: row; padding: 18px; }
  .draft-actions { width: 100%; }
  .draft-button { padding: 8px 12px; }
  .revision-reason { flex-direction: column; gap: 4px; }
  .pagination { gap: 12px; }
  .page-btn { padding: 8px 15px; }
}
</style>

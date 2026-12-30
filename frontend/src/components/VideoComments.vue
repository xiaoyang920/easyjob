<template>
  <section class="video-comments" aria-label="视频评论区">
    <div class="comments-head">
      <div class="comments-title-group">
        <h2>评论</h2>
        <span class="comments-count">{{ total }}</span>
      </div>
      <div class="comments-sort" role="tablist" aria-label="评论排序">
        <button
          type="button"
          role="tab"
          :aria-selected="sort === 'hot'"
          :class="{ active: sort === 'hot' }"
          @click="changeSort('hot')"
        >
          最热
        </button>
        <span class="sort-sep" aria-hidden="true">|</span>
        <button
          type="button"
          role="tab"
          :aria-selected="sort === 'latest'"
          :class="{ active: sort === 'latest' }"
          @click="changeSort('latest')"
        >
          最新
        </button>
      </div>
    </div>

    <!-- Notification target missing banner -->
    <p v-if="targetNotice" class="target-notice" role="status">
      <span>{{ targetNotice }}</span>
      <button type="button" class="notice-dismiss" @click="targetNotice = ''">知道了</button>
    </p>

    <!-- Root Comment Composer -->
    <div class="composer-row">
      <SpaceAvatar
        class="composer-avatar"
        :src="viewerAvatar"
        :name="viewerName || '我'"
        :user-id="currentUserId || undefined"
      />
      <div v-if="!isLoggedIn" class="composer-guest">
        <span>登录后即可发表评论、回复与点赞</span>
        <button type="button" class="bili-submit-btn" @click="$emit('requestLogin')">立即登录</button>
      </div>
      <form v-else class="composer-form" @submit.prevent="submitRootComment">
        <textarea
          v-model="draftText"
          rows="2"
          :maxlength="MAX_COMMENT_TEXT_LEN"
          :disabled="submittingRoot"
          placeholder="发一条友善的评论"
          aria-label="发表视频评论"
          @keydown.meta.enter.prevent="submitRootComment"
          @keydown.ctrl.enter.prevent="submitRootComment"
        />
        <div class="composer-foot">
          <span class="char-count">{{ draftText.trim().length }} / {{ MAX_COMMENT_TEXT_LEN }}</span>
          <button
            type="submit"
            class="bili-submit-btn"
            :disabled="submittingRoot || !draftText.trim()"
          >
            {{ submittingRoot ? '发布中…' : '发布' }}
          </button>
        </div>
      </form>
    </div>

    <p v-if="commentError" class="inline-error" role="alert">{{ commentError }}</p>

    <!-- Highlighted Jump Target (if outside current page) -->
    <div v-if="standaloneTargetRoot" class="standalone-jump-wrap">
      <div class="jump-banner">
        <span>已从通知定位到相关评论</span>
        <button type="button" class="notice-dismiss" @click="clearJumpHighlight">收起定位</button>
      </div>
      <div class="comment-list">
        <article
          :id="'video-comment-' + standaloneTargetRoot.id"
          class="comment-item"
          :class="{ highlighted: highlightedId === standaloneTargetRoot.id }"
        >
          <RouterLink :to="'/user-space/' + standaloneTargetRoot.userId" class="c-avatar-link">
            <SpaceAvatar
              class="c-avatar"
              :src="standaloneTargetRoot.avatar"
              :name="standaloneTargetRoot.nickname || ''"
              :user-id="standaloneTargetRoot.userId"
            />
          </RouterLink>
          <div class="c-body">
            <div class="c-user-line">
              <RouterLink v-if="standaloneTargetRoot.nickname" :to="'/user-space/' + standaloneTargetRoot.userId" class="c-name">
                {{ standaloneTargetRoot.nickname }}
              </RouterLink>
              <span v-if="standaloneTargetRoot.userId === videoAuthorId" class="up-pill">UP</span>
              <span v-if="standaloneTargetRoot.pinned" class="pin-pill">置顶</span>
            </div>
            <p class="c-text">{{ standaloneTargetRoot.text }}</p>
            <div class="c-actions">
              <span class="c-time">{{ formatRelativeMs(standaloneTargetRoot.createdAt) }}</span>
              <button
                type="button"
                class="c-act-btn"
                :class="{ active: standaloneTargetRoot.liked }"
                :disabled="likeBusyId === standaloneTargetRoot.id"
                @click="toggleLike(standaloneTargetRoot)"
              >
                <ThumbsUp :size="13" />
                <span>{{ standaloneTargetRoot.likes || '赞' }}</span>
              </button>
              <button
                type="button"
                class="c-act-btn"
                @click="openReplyBox(standaloneTargetRoot, standaloneTargetRoot)"
              >
                回复
              </button>
            </div>
            <!-- Replies for standalone jumped root -->
            <div v-if="replyState[standaloneTargetRoot.id]?.open" class="replies-box">
              <div
                v-for="rep in replyState[standaloneTargetRoot.id].items"
                :key="rep.id"
                :id="'video-comment-' + rep.id"
                class="reply-item"
                :class="{ highlighted: highlightedId === rep.id }"
              >
                <RouterLink :to="'/user-space/' + rep.userId" class="r-avatar-link">
                  <SpaceAvatar
                    class="r-avatar"
                    :src="rep.avatar"
                    :name="rep.nickname || ''"
                    :user-id="rep.userId"
                  />
                </RouterLink>
                <div class="r-body">
                  <div class="r-content-line">
                    <RouterLink v-if="rep.nickname" :to="'/user-space/' + rep.userId" class="c-name">
                      {{ rep.nickname }}
                    </RouterLink>
                    <span v-if="rep.userId === videoAuthorId" class="up-pill">UP</span>
                    <span v-if="rep.replyTo && rep.replyTo !== standaloneTargetRoot.id && rep.replyNickname" class="reply-target">
                      回复 @{{ rep.replyNickname }}：
                    </span>
                    <span class="r-text">{{ rep.text }}</span>
                  </div>
                  <div class="c-actions">
                    <span class="c-time">{{ formatRelativeMs(rep.createdAt) }}</span>
                    <button
                      type="button"
                      class="c-act-btn"
                      :class="{ active: rep.liked }"
                      :disabled="likeBusyId === rep.id"
                      @click="toggleLike(rep)"
                    >
                      <ThumbsUp :size="12" />
                      <span>{{ rep.likes || '赞' }}</span>
                    </button>
                    <button
                      type="button"
                      class="c-act-btn"
                      @click="openReplyBox(standaloneTargetRoot, rep)"
                    >
                      回复
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </article>
      </div>
    </div>

    <!-- Main Comment List -->
    <div v-if="loading && items.length === 0" class="comments-state">正在加载评论…</div>
    <div v-else-if="!loading && items.length === 0" class="comments-state">还没有评论，快来抢沙发吧</div>
    <div v-else class="comment-list">
      <article
        v-for="item in items"
        :key="item.id"
        :id="'video-comment-' + item.id"
        class="comment-item"
        :class="{ highlighted: highlightedId === item.id }"
      >
        <RouterLink :to="'/user-space/' + item.userId" class="c-avatar-link">
          <SpaceAvatar
            class="c-avatar"
            :src="item.avatar"
            :name="item.nickname || ''"
            :user-id="item.userId"
          />
        </RouterLink>

        <div class="c-body">
          <div class="c-user-line">
            <RouterLink v-if="item.nickname" :to="'/user-space/' + item.userId" class="c-name">
              {{ item.nickname }}
            </RouterLink>
            <span v-if="item.userId === videoAuthorId" class="up-pill">UP</span>
            <span v-if="item.pinned" class="pin-pill">置顶</span>
          </div>

          <p class="c-text">{{ item.text }}</p>

          <div class="c-actions">
            <span class="c-time">{{ formatRelativeMs(item.createdAt) }}</span>
            <button
              type="button"
              class="c-act-btn"
              :class="{ active: item.liked }"
              :disabled="likeBusyId === item.id"
              :aria-pressed="item.liked"
              @click="toggleLike(item)"
            >
              <ThumbsUp :size="13" />
              <span>{{ item.likes > 0 ? item.likes : '赞' }}</span>
            </button>
            <button type="button" class="c-act-btn" @click="openReplyBox(item, item)">
              回复
            </button>
            <button
              v-if="canPin"
              type="button"
              class="c-act-btn"
              :disabled="pinBusyId === item.id"
              @click="togglePin(item)"
            >
              {{ item.pinned ? '取消置顶' : '置顶' }}
            </button>
            <button
              v-if="canDelete(item)"
              type="button"
              class="c-act-btn danger"
              :disabled="deleteBusyId === item.id"
              @click="deleteComment(item)"
            >
              删除
            </button>
            <button
              v-if="isLoggedIn && currentUserId !== item.userId"
              type="button"
              class="c-act-btn quiet"
              @click="$emit('report', { kind: 'comments', id: item.id, preview: item.text })"
            >
              举报
            </button>
          </div>

          <!-- Sub-Replies Expansion & Thread -->
          <div v-if="item.replies > 0 || replyState[item.id]?.open" class="replies-section">
            <button
              v-if="!replyState[item.id]?.open"
              type="button"
              class="expand-replies-btn"
              @click="toggleReplies(item.id)"
            >
              共 {{ item.replies }} 条回复，点击查看
            </button>

            <div v-else class="replies-box">
              <div v-if="replyState[item.id].loading && !replyState[item.id].items.length" class="reply-loading">
                正在加载回复…
              </div>
              <div
                v-for="rep in replyState[item.id].items"
                :key="rep.id"
                :id="'video-comment-' + rep.id"
                class="reply-item"
                :class="{ highlighted: highlightedId === rep.id }"
              >
                <RouterLink :to="'/user-space/' + rep.userId" class="r-avatar-link">
                  <SpaceAvatar
                    class="r-avatar"
                    :src="rep.avatar"
                    :name="rep.nickname || ''"
                    :user-id="rep.userId"
                  />
                </RouterLink>
                <div class="r-body">
                  <div class="r-content-line">
                    <RouterLink v-if="rep.nickname" :to="'/user-space/' + rep.userId" class="c-name">
                      {{ rep.nickname }}
                    </RouterLink>
                    <span v-if="rep.userId === videoAuthorId" class="up-pill">UP</span>
                    <span v-if="rep.replyTo && rep.replyTo !== item.id && rep.replyNickname" class="reply-target">
                      回复 @{{ rep.replyNickname }}：
                    </span>
                    <span class="r-text">{{ rep.text }}</span>
                  </div>
                  <div class="c-actions">
                    <span class="c-time">{{ formatRelativeMs(rep.createdAt) }}</span>
                    <button
                      type="button"
                      class="c-act-btn"
                      :class="{ active: rep.liked }"
                      :disabled="likeBusyId === rep.id"
                      :aria-pressed="rep.liked"
                      @click="toggleLike(rep)"
                    >
                      <ThumbsUp :size="12" />
                      <span>{{ rep.likes > 0 ? rep.likes : '赞' }}</span>
                    </button>
                    <button type="button" class="c-act-btn" @click="openReplyBox(item, rep)">
                      回复
                    </button>
                    <button
                      v-if="canDelete(rep)"
                      type="button"
                      class="c-act-btn danger"
                      :disabled="deleteBusyId === rep.id"
                      @click="deleteComment(rep, item)"
                    >
                      删除
                    </button>
                    <button
                      v-if="isLoggedIn && currentUserId !== rep.userId"
                      type="button"
                      class="c-act-btn quiet"
                      @click="$emit('report', { kind: 'comments', id: rep.id, preview: rep.text })"
                    >
                      举报
                    </button>
                  </div>
                </div>
              </div>

              <div class="replies-foot">
                <div v-if="replyState[item.id].total > replyPageSize" class="reply-pager">
                  <button
                    type="button"
                    class="pager-link"
                    :disabled="replyState[item.id].page <= 1 || replyState[item.id].loading"
                    @click="loadReplies(item.id, replyState[item.id].page - 1)"
                  >
                    上一页
                  </button>
                  <span>
                    {{ replyState[item.id].page }} /
                    {{ Math.ceil(replyState[item.id].total / replyPageSize) }}
                  </span>
                  <button
                    type="button"
                    class="pager-link"
                    :disabled="
                      replyState[item.id].page >= Math.ceil(replyState[item.id].total / replyPageSize) ||
                      replyState[item.id].loading
                    "
                    @click="loadReplies(item.id, replyState[item.id].page + 1)"
                  >
                    下一页
                  </button>
                </div>
                <button type="button" class="pager-link" @click="collapseReplies(item.id)">
                  收起回复
                </button>
              </div>
            </div>
          </div>

          <!-- Inline Reply Composer -->
          <form
            v-if="activeReplyRootId === item.id"
            class="inline-reply-form"
            @submit.prevent="submitReply(item)"
          >
            <textarea
              v-model="replyDraftText"
              rows="2"
              :maxlength="MAX_COMMENT_TEXT_LEN"
              :disabled="submittingReply"
              :placeholder="replyPlaceholder"
              aria-label="回复评论"
              @keydown.meta.enter.prevent="submitReply(item)"
              @keydown.ctrl.enter.prevent="submitReply(item)"
            />
            <div class="composer-foot">
              <button type="button" class="c-act-btn" @click="closeReplyBox">取消</button>
              <button
                type="submit"
                class="bili-submit-btn sm"
                :disabled="submittingReply || !replyDraftText.trim()"
              >
                {{ submittingReply ? '发送中…' : '回复' }}
              </button>
            </div>
          </form>
        </div>
      </article>
    </div>

    <!-- Root Comments Pagination -->
    <div v-if="totalPages > 1" class="comments-pagination">
      <button
        type="button"
        class="page-btn"
        :disabled="page <= 1 || loading"
        @click="goPage(page - 1)"
      >
        上一页
      </button>
      <span class="page-info">{{ page }} / {{ totalPages }}</span>
      <button
        type="button"
        class="page-btn"
        :disabled="page >= totalPages || loading"
        @click="goPage(page + 1)"
      >
        下一页
      </button>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { ThumbsUp } from '@lucide/vue'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import { confirmAction, notify } from '@/utils/feedback'
import { latestRequest } from '@/utils/latestRequest'
import request from '@/utils/request'
import { extractApiError } from '@/utils/videoChannel'
import {
  formatRelativeMs,
  MAX_COMMENT_TEXT_LEN,
  type VideoComment,
  type VideoCommentPage,
} from '@/utils/videoInteractions'

type ReplyThreadState = {
  open: boolean
  loading: boolean
  items: VideoComment[]
  total: number
  page: number
}

const props = defineProps<{
  videoId: string
  videoAuthorId: string
  isLoggedIn: boolean
  currentUserId: string | null
  isAdmin: boolean
  viewerAvatar?: string | null
  viewerName?: string | null
  targetCommentId?: string | null
}>()

const emit = defineEmits<{
  requestLogin: []
  videoUnavailable: []
  report: [payload: { kind: 'comments'; id: string; preview: string }]
}>()

const pageSize = 20
const replyPageSize = 20

const sort = ref<'hot' | 'latest'>('hot')
const page = ref(1)
const total = ref(0)
const items = ref<VideoComment[]>([])
const loading = ref(false)
const commentError = ref('')
const draftText = ref('')
const submittingRoot = ref(false)

const activeReplyRootId = ref<string | null>(null)
const activeReplyTarget = ref<VideoComment | null>(null)
const replyDraftText = ref('')
const submittingReply = ref(false)

const likeBusyId = ref('')
const pinBusyId = ref('')
const deleteBusyId = ref('')

const replyState = reactive<Record<string, ReplyThreadState>>({})

const highlightedId = ref<string | null>(null)
const targetNotice = ref('')
const standaloneTargetRoot = ref<VideoComment | null>(null)

const listRequests = latestRequest()
const targetRequests = latestRequest()
let disposed = false

const totalPages = computed(() => Math.ceil(total.value / pageSize))
const canPin = computed(
  () =>
    props.isLoggedIn &&
    (props.isAdmin || (props.currentUserId !== null && props.currentUserId === String(props.videoAuthorId))),
)
const replyPlaceholder = computed(() => {
  const target = activeReplyTarget.value
  return target?.nickname ? `回复 @${target.nickname}：` : '输入回复内容'
})

function canDelete(c: VideoComment): boolean {
  if (!props.isLoggedIn) return false
  return props.isAdmin || (props.currentUserId !== null && props.currentUserId === String(c.userId))
}

function handleApiFailure(err: unknown, fallback: string) {
  const info = extractApiError(err, fallback)
  if (info.status === 401) {
    emit('requestLogin')
    return info.message || '请先登录'
  }
  if (info.status === 404) {
    return info.message || '内容已删除或不可用'
  }
  if (info.status === 429) {
    return '操作过于频繁，请稍后再试'
  }
  if (info.status === 503) {
    return '服务暂不可用，请稍后重试'
  }
  return info.message
}

function ensureReplyState(rootId: string): ReplyThreadState {
  if (!replyState[rootId]) {
    replyState[rootId] = { open: false, loading: false, items: [], total: 0, page: 1 }
  }
  return replyState[rootId]
}

async function loadComments(silent = false) {
  const vid = props.videoId
  if (!vid) return
  const run = listRequests.begin()
  if (!silent) loading.value = true
  commentError.value = ''
  try {
    const res = await request.get<VideoCommentPage>(`/videos/${vid}/comments`, {
      params: { sort: sort.value, page: page.value, size: pageSize },
      signal: run.signal,
    })
    if (!run.isCurrent() || disposed || props.videoId !== vid) return
    const data = res.data
    items.value = Array.isArray(data?.items) ? data.items : []
    total.value = Number(data?.total) || 0
    // If jumped standalone root is now present on current page, drop duplicate standalone card
    if (standaloneTargetRoot.value && items.value.some((c) => c.id === standaloneTargetRoot.value!.id)) {
      standaloneTargetRoot.value = null
    }
  } catch (err) {
    if (!run.isCurrent() || disposed || props.videoId !== vid) return
    const info = extractApiError(err)
    if (info.status === 404) {
      clearAll()
      emit('videoUnavailable')
      return
    }
    if (!silent) {
      commentError.value = handleApiFailure(err, '评论暂时无法加载')
    }
  } finally {
    if (run.isCurrent() && !disposed) loading.value = false
  }
}

async function loadReplies(rootId: string, targetPage = 1) {
  const vid = props.videoId
  if (!vid || !rootId) return
  const st = ensureReplyState(rootId)
  st.open = true
  st.loading = true
  st.page = targetPage
  try {
    const res = await request.get<VideoCommentPage>(`/videos/${vid}/comments/${rootId}/replies`, {
      params: { page: targetPage, size: replyPageSize },
    })
    if (disposed || props.videoId !== vid) return
    st.items = Array.isArray(res.data?.items) ? res.data.items : []
    st.total = Number(res.data?.total) || st.items.length
  } catch (err) {
    if (disposed || props.videoId !== vid) return
    notify.error(handleApiFailure(err, '回复加载失败'))
  } finally {
    if (!disposed) st.loading = false
  }
}

function toggleReplies(rootId: string) {
  const st = ensureReplyState(rootId)
  if (st.open) {
    st.open = false
  } else {
    void loadReplies(rootId, 1)
  }
}

function collapseReplies(rootId: string) {
  if (replyState[rootId]) replyState[rootId].open = false
}

function changeSort(next: 'hot' | 'latest') {
  if (sort.value === next) return
  sort.value = next
  page.value = 1
  void loadComments()
}

function goPage(nextPage: number) {
  if (nextPage < 1 || nextPage > totalPages.value) return
  page.value = nextPage
  void loadComments()
}

async function submitRootComment() {
  const text = draftText.value.trim()
  if (!text || submittingRoot.value) return
  if (!props.isLoggedIn) {
    emit('requestLogin')
    return
  }
  submittingRoot.value = true
  commentError.value = ''
  try {
    const res = await request.post<VideoComment>(`/videos/${props.videoId}/comments`, { text })
    draftText.value = ''
    if (res.data?.id) {
      if (page.value === 1 && sort.value === 'latest') {
        const pinnedCount = items.value.filter((c) => c.pinned).length
        items.value.splice(pinnedCount, 0, res.data)
        total.value += 1
      } else {
        await loadComments(true)
      }
    }
    notify.success('评论已发布')
  } catch (err) {
    commentError.value = handleApiFailure(err, '评论发送失败')
  } finally {
    submittingRoot.value = false
  }
}

function openReplyBox(root: VideoComment, target: VideoComment) {
  if (!props.isLoggedIn) {
    emit('requestLogin')
    return
  }
  activeReplyRootId.value = root.id
  activeReplyTarget.value = target
  replyDraftText.value = ''
}

function closeReplyBox() {
  activeReplyRootId.value = null
  activeReplyTarget.value = null
  replyDraftText.value = ''
}

async function submitReply(root: VideoComment) {
  const text = replyDraftText.value.trim()
  const replyTo = activeReplyTarget.value?.id || root.id
  if (!text || submittingReply.value) return
  if (!props.isLoggedIn) {
    emit('requestLogin')
    return
  }
  submittingReply.value = true
  try {
    await request.post<VideoComment>(`/videos/${props.videoId}/comments`, { text, replyTo })
    closeReplyBox()
    root.replies = (root.replies || 0) + 1
    await loadReplies(root.id, 1)
    notify.success('回复已发布')
  } catch (err) {
    notify.error(handleApiFailure(err, '回复发送失败'))
  } finally {
    submittingReply.value = false
  }
}

async function toggleLike(target: VideoComment) {
  if (!props.isLoggedIn) {
    emit('requestLogin')
    return
  }
  if (likeBusyId.value) return
  likeBusyId.value = target.id
  const nextLiked = !target.liked
  try {
    const res = nextLiked
      ? await request.put<{ liked: boolean; likes: number }>(`/videos/${props.videoId}/comments/${target.id}/like`)
      : await request.delete<{ liked: boolean; likes: number }>(`/videos/${props.videoId}/comments/${target.id}/like`)
    if (res.data) {
      target.liked = Boolean(res.data.liked)
      target.likes = Number(res.data.likes) || 0
    }
  } catch (err) {
    notify.error(handleApiFailure(err, '点赞操作失败'))
  } finally {
    likeBusyId.value = ''
  }
}

async function togglePin(target: VideoComment) {
  if (!canPin.value || pinBusyId.value) return
  pinBusyId.value = target.id
  const nextPin = !target.pinned
  try {
    if (nextPin) {
      await request.put(`/videos/${props.videoId}/comments/${target.id}/pin`)
    } else {
      await request.delete(`/videos/${props.videoId}/comments/${target.id}/pin`)
    }
    notify.success(nextPin ? '已置顶该评论' : '已取消置顶')
    await loadComments(true)
  } catch (err) {
    notify.error(handleApiFailure(err, '置顶操作失败'))
  } finally {
    pinBusyId.value = ''
  }
}

async function deleteComment(target: VideoComment, parentRoot?: VideoComment) {
  if (!canDelete(target) || deleteBusyId.value) return
  const msg = parentRoot
    ? '确定删除这条回复吗？'
    : '确定删除这条评论吗？删除一级评论后其下所有回复也将不可见。'
  const confirmed = await confirmAction(msg, '删除评论', {
    confirmText: '确认删除',
    type: 'warning',
  })
  if (!confirmed) return
  deleteBusyId.value = target.id
  try {
    await request.delete(`/videos/${props.videoId}/comments/${target.id}`)
    notify.success('评论已删除')
    if (parentRoot) {
      parentRoot.replies = Math.max(0, (parentRoot.replies || 1) - 1)
      const st = replyState[parentRoot.id]
      if (st?.open) await loadReplies(parentRoot.id, st.page)
    } else {
      if (standaloneTargetRoot.value?.id === target.id) standaloneTargetRoot.value = null
      delete replyState[target.id]
      await loadComments(true)
    }
  } catch (err) {
    notify.error(handleApiFailure(err, '删除评论失败'))
  } finally {
    deleteBusyId.value = ''
  }
}

function clearJumpHighlight() {
  highlightedId.value = null
  standaloneTargetRoot.value = null
  targetNotice.value = ''
}

async function locateTargetComment(targetId: string) {
  const vid = props.videoId
  if (!vid || !targetId) return
  const run = targetRequests.begin()
  targetNotice.value = ''
  try {
    const res = await request.get<VideoComment>(`/videos/${vid}/comments/${targetId}`, {
      signal: run.signal,
    })
    if (!run.isCurrent() || disposed || props.videoId !== vid) return
    const comment = res.data
    if (!comment?.id) {
      targetNotice.value = '该评论已删除或不可用。'
      return
    }
    highlightedId.value = comment.id
    const rootId = comment.rootId || comment.id
    const onCurrentPage = items.value.some((c) => c.id === rootId)
    if (!onCurrentPage) {
      if (comment.rootId) {
        const rootRes = await request.get<VideoComment>(`/videos/${vid}/comments/${rootId}`, {
          signal: run.signal,
        })
        if (!run.isCurrent() || disposed || props.videoId !== vid) return
        standaloneTargetRoot.value = rootRes.data || null
      } else {
        standaloneTargetRoot.value = comment
      }
    } else {
      standaloneTargetRoot.value = null
    }
    if (comment.rootId) {
      await loadReplies(rootId, 1)
    }
    await nextTick()
    const el = document.getElementById('video-comment-' + comment.id)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  } catch (err) {
    if (!run.isCurrent() || disposed || props.videoId !== vid) return
    const info = extractApiError(err)
    if (info.status === 404) {
      targetNotice.value = '该评论已删除或不可用。'
    }
  }
}

async function refreshFromRealtime() {
  await loadComments(true)
  const openRoots = Object.entries(replyState)
    .filter(([, st]) => st.open)
    .map(([rootId, st]) => ({ rootId, page: st.page }))
  await Promise.all(openRoots.map((entry) => loadReplies(entry.rootId, entry.page)))
}

function clearAll() {
  listRequests.cancel()
  targetRequests.cancel()
  items.value = []
  total.value = 0
  commentError.value = ''
  closeReplyBox()
  clearJumpHighlight()
  for (const key of Object.keys(replyState)) delete replyState[key]
}

watch(
  () => props.videoId,
  async () => {
    clearAll()
    page.value = 1
    sort.value = 'hot'
    await loadComments()
    if (props.targetCommentId) {
      await locateTargetComment(props.targetCommentId)
    }
  },
  { immediate: true },
)

watch(
  () => props.targetCommentId,
  (nextId) => {
    if (nextId) void locateTargetComment(nextId)
  },
)

watch(
  () => props.isLoggedIn,
  () => {
    if (props.videoId) void loadComments(true)
  },
)

onBeforeUnmount(() => {
  disposed = true
  listRequests.cancel()
  targetRequests.cancel()
})

defineExpose({
  refreshFromRealtime,
  clearAll,
})
</script>

<style scoped>
.video-comments {
  margin-top: 22px;
  display: grid;
  gap: 16px;
}

.comments-head {
  display: flex;
  align-items: center;
  gap: 24px;
}

.comments-title-group {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
}

.comments-title-group h2 {
  margin: 0;
  font-size: 19px;
  font-weight: 600;
  color: var(--ej-ink);
}

.comments-count {
  font-size: 13px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.comments-sort {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-size: 13.5px;
}

.comments-sort button {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  cursor: pointer;
}

.comments-sort button:hover,
.comments-sort button.active {
  color: var(--ej-ink);
  font-weight: 600;
}

.sort-sep {
  color: var(--ej-hairline);
}

.target-notice,
.jump-banner {
  margin: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 14px;
  border-radius: 6px;
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
  font-size: 13px;
}

.notice-dismiss {
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  font-size: 12.5px;
  font-weight: 600;
  cursor: pointer;
}

.standalone-jump-wrap {
  display: grid;
  gap: 10px;
  padding-bottom: 12px;
  border-bottom: 1px dashed var(--ej-hairline);
}

/* Composer */
.composer-row {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  overflow: visible;
}

.composer-avatar {
  width: 42px;
  height: 42px;
  flex-shrink: 0;
  border-radius: 50%;
}

.composer-guest {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 16px;
  border-radius: 8px;
  background: var(--ej-soft);
  color: var(--ej-muted);
  font-size: 13.5px;
}

.composer-form,
.inline-reply-form {
  flex: 1;
  display: grid;
  gap: 8px;
  min-width: 0;
}

.composer-form textarea,
.inline-reply-form textarea {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  min-height: 56px;
  padding: 10px 12px;
  border: 1px solid var(--ej-hairline);
  border-radius: 8px;
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13.5px;
  line-height: 1.55;
  outline: none;
  transition: border-color 140ms ease;
}

.composer-form textarea:focus,
.inline-reply-form textarea:focus {
  border-color: var(--ej-accent);
}

.composer-foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;
}

.char-count {
  font-size: 12px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.bili-submit-btn {
  padding: 6px 18px;
  border: 0;
  border-radius: 6px;
  background: var(--ej-accent);
  color: var(--ej-on-accent, #fff);
  font: inherit;
  font-size: 13.5px;
  font-weight: 400;
  cursor: pointer;
  white-space: nowrap;
  transition: background 140ms ease;
}

.bili-submit-btn.sm {
  padding: 4px 14px;
  font-size: 12.5px;
}

.bili-submit-btn:hover:not(:disabled) {
  background: var(--ej-accent-hover);
}

.bili-submit-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.inline-error {
  margin: 0;
  padding: 8px 12px;
  border-radius: 6px;
  background: rgba(240, 75, 75, 0.1);
  color: #dc2626;
  font-size: 13px;
}

.comments-state {
  padding: 36px 16px;
  text-align: center;
  color: var(--ej-muted);
  font-size: 13.5px;
}

/* Comment Rows */
.comment-list {
  display: grid;
}

.comment-item {
  display: flex;
  align-items: flex-start;
  gap: 14px;
  padding: 18px 4px;
  border-bottom: 1px solid var(--ej-hairline);
  overflow: visible;
  transition: background 220ms ease;
}

.comment-item.highlighted,
.reply-item.highlighted {
  background: var(--ej-accent-soft);
  border-radius: 8px;
  padding-inline: 10px;
}

.c-avatar-link,
.r-avatar-link {
  flex-shrink: 0;
  overflow: visible;
  text-decoration: none;
}

.c-avatar {
  width: 40px;
  height: 40px;
  border-radius: 50%;
}

.r-avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
}

.c-body,
.r-body {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 6px;
}

.c-user-line {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.c-name {
  color: var(--ej-body);
  font-size: 13.5px;
  font-weight: 550;
  text-decoration: none;
}

.c-name:hover {
  color: var(--ej-accent);
}

.up-pill {
  padding: 0 4px;
  border-radius: 3px;
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
  font-size: 10px;
  font-weight: 600;
  line-height: 1.5;
}

.pin-pill {
  padding: 0 5px;
  border-radius: 3px;
  background: var(--ej-accent-soft);
  color: var(--ej-accent);
  font-size: 10.5px;
  font-weight: 500;
  line-height: 1.55;
}

.c-text {
  margin: 0;
  font-size: 14.5px;
  line-height: 1.65;
  color: var(--ej-ink);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.c-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 12.5px;
  color: var(--ej-muted);
}

.c-time {
  font-variant-numeric: tabular-nums;
}

.c-act-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  transition: color 140ms ease;
}

.c-act-btn:hover:not(:disabled),
.c-act-btn.active {
  color: var(--ej-accent);
}

.c-act-btn.danger:hover:not(:disabled) {
  color: #dc2626;
}

.c-act-btn.quiet {
  opacity: 0.72;
}

.c-act-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* Replies Thread */
.replies-section {
  margin-top: 4px;
}

.expand-replies-btn {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
}

.expand-replies-btn:hover {
  color: var(--ej-accent);
}

.replies-box {
  display: grid;
  gap: 10px;
  margin-top: 4px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--ej-soft);
}

.reply-loading {
  font-size: 12.5px;
  color: var(--ej-muted);
}

.reply-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 4px 0;
}

.r-content-line {
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ej-ink);
  overflow-wrap: anywhere;
}

.r-content-line .c-name {
  margin-right: 6px;
  font-size: 13px;
}

.r-content-line .up-pill {
  margin-right: 6px;
}

.reply-target {
  color: var(--ej-accent);
  margin-right: 2px;
}

.r-text {
  white-space: pre-wrap;
}

.replies-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding-top: 4px;
  font-size: 12px;
  color: var(--ej-muted);
}

.reply-pager {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

.pager-link {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}

.pager-link:hover:not(:disabled) {
  color: var(--ej-accent);
}

.pager-link:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.inline-reply-form {
  margin-top: 8px;
}

.comments-pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 14px;
  margin-top: 8px;
}

.page-btn {
  padding: 6px 15px;
  border: 1px solid var(--ej-hairline);
  border-radius: 6px;
  background: var(--ej-surface);
  color: var(--ej-body);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

.page-btn:hover:not(:disabled) {
  border-color: var(--ej-accent);
  color: var(--ej-accent);
}

.page-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.page-info {
  font-size: 13px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}
</style>

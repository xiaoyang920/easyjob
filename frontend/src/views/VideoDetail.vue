<template>
  <main class="video-detail-page">
    <div v-if="!video" class="not-found-box">
      <Film :size="32" />
      <h1>未找到该示例视频</h1>
      <p>返回首页视频模块查看全部技术视频。</p>
      <RouterLink :to="{ path: '/', query: { tab: 'videos' } }" class="btn-lime">返回首页视频</RouterLink>
    </div>

    <div v-else class="watch-shell">
      <div class="top-bar-row">
        <RouterLink :to="{ path: '/', query: { tab: 'videos' } }" class="back-pill">
          <ArrowLeft :size="15" />
          <span>返回首页视频</span>
        </RouterLink>
        <div class="top-meta-pills">
          <span class="proto-tag">前端设计原型 · 模拟视频数据</span>
          <RouterLink to="/my-media" class="back-pill">我的媒体库 ↗</RouterLink>
        </div>
      </div>

      <div class="watch-layout">
        <!-- Main Left Column: Player + Info + Chapters + Comments -->
        <div class="watch-main">
          <VideoStudioPlayer
            ref="playerRef"
            :video="video"
            @update:current-time="currentTime = $event"
          />

          <section class="video-meta-card">
            <div class="title-row">
              <span class="cat-badge">{{ video.category }}</span>
              <span v-for="tag in video.tags" :key="tag" class="tag-pill">#{{ tag }}</span>
            </div>

            <h1>{{ video.title }}</h1>

            <div class="stats-and-actions">
              <div class="author-block">
                <span class="author-avatar" :class="`tone-${video.author.tone}`">
                  {{ video.author.name.slice(0, 1) }}
                </span>
                <div class="author-copy">
                  <strong>{{ video.author.name }}</strong>
                  <span>{{ video.author.role }} · {{ formatCompactCount(video.author.followers + (followed ? 1 : 0)) }} 粉丝</span>
                </div>
                <button
                  type="button"
                  class="follow-chip"
                  :class="{ following: followed }"
                  @click="followed = !followed"
                >
                  <UserCheck v-if="followed" :size="14" />
                  <UserPlus v-else :size="14" />
                  <span>{{ followed ? '已关注' : '关注' }}</span>
                </button>
              </div>

              <div class="action-buttons">
                <button type="button" class="act-btn" :class="{ active: liked }" @click="liked = !liked">
                  <ThumbsUp :size="15" />
                  <span>{{ formatCompactCount(video.likes + (liked ? 1 : 0)) }}</span>
                </button>
                <button type="button" class="act-btn" :class="{ active: favorited }" @click="favorited = !favorited">
                  <Bookmark :size="15" />
                  <span>{{ formatCompactCount(video.favorites + (favorited ? 1 : 0)) }}</span>
                </button>
                <button type="button" class="act-btn" @click="shareVideo">
                  <Check v-if="copied" :size="15" />
                  <Share2 v-else :size="15" />
                  <span>{{ copied ? '已复制链接' : '分享' }}</span>
                </button>
              </div>
            </div>

            <div class="desc-box">
              <div class="desc-stats">
                <span>{{ formatCompactCount(video.views) }} 次播放</span>
                <span>· {{ video.publishedAt }}</span>
                <span>· 时长 {{ formatVideoTime(video.durationSec) }}</span>
              </div>
              <p>{{ video.description }}</p>
            </div>

            <div class="chapters-strip">
              <div class="strip-head">
                <ListVideo :size="15" />
                <strong>章节导航（点击直达）</strong>
              </div>
              <div class="chapter-grid">
                <button
                  v-for="ch in video.chapters"
                  :key="ch.timeSec"
                  type="button"
                  class="chapter-card"
                  :class="{ active: activeChapterTime === ch.timeSec }"
                  @click="jumpTo(ch.timeSec)"
                >
                  <span class="chapter-time">{{ formatVideoTime(ch.timeSec) }}</span>
                  <span class="chapter-label">{{ ch.label }}</span>
                </button>
              </div>
            </div>
          </section>

          <!-- Comments with @AI mention prototype -->
          <section class="comments-card" aria-label="视频评论区">
            <header class="section-head">
              <h2><MessageSquare :size="17" /> 评论与 @AI 问答 <small>({{ comments.length }})</small></h2>
              <button type="button" class="mention-hint-btn" @click="prefillAtAi">
                <Sparkles :size="13" />
                <span>插入 @AI 提问</span>
              </button>
            </header>

            <form class="comment-form" @submit.prevent="submitComment">
              <textarea
                v-model.trim="commentInput"
                rows="2"
                placeholder="写下你的想法，或输入「@AI 刚才这里讲的什么？」让助手结合字幕回答…"
              />
              <div class="comment-form-foot">
                <span>提示：评论中带 <code>@AI</code> 会按当前播放进度 {{ formatVideoTime(currentTime) }} 触发视频问答演示</span>
                <button type="submit" class="btn-lime btn-sm" :disabled="!commentInput">发表评论</button>
              </div>
            </form>

            <ul v-if="comments.length" class="comment-list">
              <li v-for="c in comments" :key="c.id" class="comment-item" :class="{ ai: c.isAi }">
                <span class="comment-avatar" :class="`tone-${c.avatarTone}`">
                  <Sparkles v-if="c.isAi" :size="13" />
                  <template v-else>{{ c.author.slice(0, 1) }}</template>
                </span>
                <div class="comment-body">
                  <div class="comment-head">
                    <strong>{{ c.author }}</strong>
                    <span v-if="c.isAi" class="ai-role-badge">视频助手</span>
                    <small>{{ c.createdAt }}</small>
                    <button
                      v-if="c.timestampSec !== undefined"
                      type="button"
                      class="ts-chip"
                      @click="jumpTo(c.timestampSec)"
                    >
                      {{ formatVideoTime(c.timestampSec) }}
                    </button>
                  </div>
                  <p>{{ c.content }}</p>
                </div>
              </li>
            </ul>
            <p v-else class="comment-empty">还没有评论，试试在上面输入 <code>@AI 总结一下核心要点</code>。</p>
          </section>
        </div>

        <!-- Right Sticky Rail: AI Video Assistant + Related Videos -->
        <aside class="watch-rail">
          <section class="ai-panel" aria-label="AI 看视频助手">
            <header class="ai-panel-head">
              <div class="ai-brand">
                <span class="ai-icon-box"><Sparkles :size="16" /></span>
                <div>
                  <strong>AI 看视频</strong>
                  <small>已同步进度 {{ formatVideoTime(currentTime) }} · 字幕理解原型</small>
                </div>
              </div>
              <div class="rail-tabs" role="tablist">
                <button
                  type="button"
                  role="tab"
                  :aria-selected="railTab === 'ai'"
                  :class="{ active: railTab === 'ai' }"
                  @click="railTab = 'ai'"
                >
                  助手
                </button>
                <button
                  type="button"
                  role="tab"
                  :aria-selected="railTab === 'transcript'"
                  :class="{ active: railTab === 'transcript' }"
                  @click="railTab = 'transcript'"
                >
                  字幕
                </button>
              </div>
            </header>

            <!-- Tab 1: AI Chat -->
            <template v-if="railTab === 'ai'">
              <div class="quick-prompts">
                <button
                  v-for="prompt in quickPrompts"
                  :key="prompt"
                  type="button"
                  class="prompt-chip"
                  @click="askAi(prompt)"
                >
                  {{ prompt }}
                </button>
              </div>

              <div ref="aiFeedEl" class="ai-messages">
                <article v-for="msg in aiMessages" :key="msg.id" class="ai-msg" :class="msg.role">
                  <div class="ai-bubble">
                    <p>{{ msg.text }}</p>
                    <div v-if="msg.timestamps?.length" class="msg-ts-row">
                      <button
                        v-for="sec in msg.timestamps"
                        :key="sec"
                        type="button"
                        class="ts-chip"
                        @click="jumpTo(sec)"
                      >
                        <Clock :size="11" />
                        <span>跳至 {{ formatVideoTime(sec) }}</span>
                      </button>
                    </div>
                  </div>
                </article>
              </div>

              <form class="ai-input-row" @submit.prevent="sendAiQuestion">
                <input
                  v-model.trim="aiInput"
                  type="text"
                  placeholder="问当前视频内容，如：刚才讲了什么？"
                  aria-label="向 AI 提问视频内容"
                />
                <button type="submit" class="ai-send-btn" :disabled="!aiInput" aria-label="发送提问">
                  <Send :size="15" />
                </button>
              </form>
            </template>

            <!-- Tab 2: Searchable Timestamped Transcript -->
            <template v-else>
              <label class="transcript-search">
                <Search :size="14" />
                <input v-model.trim="transcriptQuery" type="search" placeholder="搜索视频字幕关键词" />
              </label>
              <ul class="transcript-list">
                <li
                  v-for="line in filteredTranscript"
                  :key="line.startSec"
                  :class="{ active: currentTime >= line.startSec && currentTime < line.endSec }"
                  @click="jumpTo(line.startSec)"
                >
                  <span class="t-time">{{ formatVideoTime(line.startSec) }}</span>
                  <span class="t-text">{{ line.text }}</span>
                </li>
              </ul>
            </template>
          </section>

          <!-- Related Videos -->
          <section class="related-card" aria-label="相关视频推荐">
            <h3>相关推荐</h3>
            <ul class="related-list">
              <li
                v-for="item in relatedVideos"
                :key="item.id"
                class="related-item"
                tabindex="0"
                role="link"
                @click="openRelated(item.id)"
                @keydown.enter="openRelated(item.id)"
              >
                <div class="rel-thumb">
                  <img class="rel-thumb-img" :src="item.coverUrl" :alt="item.title" loading="lazy" />
                  <span class="rel-dur">{{ formatVideoTime(item.durationSec) }}</span>
                </div>
                <div class="rel-info">
                  <strong>{{ item.title }}</strong>
                  <span>{{ item.author.name }}</span>
                  <small>{{ formatCompactCount(item.views) }} 播放 · {{ item.publishedAt }}</small>
                </div>
              </li>
            </ul>
          </section>
        </aside>
      </div>
    </div>
  </main>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  ArrowLeft,
  Bookmark,
  Check,
  Clock,
  Film,
  ListVideo,
  MessageSquare,
  Search,
  Send,
  Share2,
  Sparkles,
  ThumbsUp,
  UserCheck,
  UserPlus,
} from '@lucide/vue'
import VideoStudioPlayer from '@/components/VideoStudioPlayer.vue'
import {
  SHOWCASE_VIDEOS,
  buildPrototypeAiAnswer,
  formatCompactCount,
  formatVideoTime,
  getShowcaseVideo,
  type VideoCommentItem,
} from '@/data/videoShowcase'

type AiChatMsg = {
  id: string
  role: 'user' | 'assistant'
  text: string
  timestamps?: number[]
}

const route = useRoute()
const router = useRouter()

const playerRef = ref<InstanceType<typeof VideoStudioPlayer>>()
const aiFeedEl = ref<HTMLElement>()

const video = computed(() => getShowcaseVideo(String(route.params.id || '')))
const relatedVideos = computed(() =>
  SHOWCASE_VIDEOS.filter((v) => v.id !== video.value?.id).slice(0, 4),
)

const currentTime = ref(0)
const liked = ref(false)
const favorited = ref(false)
const followed = ref(false)
const copied = ref(false)

const railTab = ref<'ai' | 'transcript'>('ai')
const aiInput = ref('')
const transcriptQuery = ref('')
const commentInput = ref('')

const comments = ref<VideoCommentItem[]>([])
const aiMessages = ref<AiChatMsg[]>([])

const quickPrompts = ['总结核心要点', '刚才这段讲了什么？', '整理章节笔记']

const activeChapterTime = computed(() => {
  if (!video.value) return 0
  return (
    [...video.value.chapters].reverse().find((c) => currentTime.value >= c.timeSec)?.timeSec ?? 0
  )
})

const filteredTranscript = computed(() => {
  if (!video.value) return []
  const q = transcriptQuery.value.toLowerCase()
  if (!q) return video.value.transcript
  return video.value.transcript.filter((line) => line.text.toLowerCase().includes(q))
})

function initForVideo() {
  const v = video.value
  currentTime.value = 0
  liked.value = false
  favorited.value = false
  followed.value = false
  railTab.value = 'ai'
  transcriptQuery.value = ''
  commentInput.value = ''
  aiInput.value = ''
  if (!v) return
  comments.value = v.comments.map((c) => ({ ...c }))
  aiMessages.value = [
    {
      id: 'welcome-' + v.id,
      role: 'assistant',
      text: `已载入《${v.title}》的字幕与章节索引。你可以直接点下方快捷指令，或问我当前播放片段的内容。`,
      timestamps: v.chapters.slice(0, 2).map((c) => c.timeSec),
    },
  ]
}

watch(() => route.params.id, initForVideo, { immediate: true })

function jumpTo(seconds: number) {
  playerRef.value?.seekTo(seconds, true)
}

async function scrollAiFeed() {
  await nextTick()
  if (aiFeedEl.value) aiFeedEl.value.scrollTop = aiFeedEl.value.scrollHeight
}

function askAi(question: string) {
  if (!video.value || !question.trim()) return
  railTab.value = 'ai'
  aiMessages.value.push({ id: 'u-' + Date.now(), role: 'user', text: question.trim() })
  const answer = buildPrototypeAiAnswer(video.value, question, currentTime.value)
  aiMessages.value.push({
    id: 'a-' + Date.now() + Math.random(),
    role: 'assistant',
    text: answer.text,
    timestamps: [...new Set(answer.timestamps)],
  })
  void scrollAiFeed()
}

function sendAiQuestion() {
  const q = aiInput.value
  if (!q) return
  aiInput.value = ''
  askAi(q)
}

function prefillAtAi() {
  if (!commentInput.value.startsWith('@AI')) {
    commentInput.value = `@AI ${commentInput.value}`.trimEnd() + ' '
  }
}

function submitComment() {
  if (!video.value || !commentInput.value) return
  const text = commentInput.value
  commentInput.value = ''
  const nowSec = Math.floor(currentTime.value)
  const mentionsAi = /@ai\b/i.test(text)
  comments.value.unshift({
    id: 'cm-' + Date.now(),
    author: localStorage.getItem('nickName') || '访客用户',
    avatarTone: 'violet',
    createdAt: '刚刚',
    content: text,
    likes: 0,
    timestampSec: mentionsAi ? nowSec : undefined,
  })
  if (mentionsAi) {
    const cleanQ = text.replace(/@ai\b/gi, '').trim() || '刚才这段讲了什么？'
    const answer = buildPrototypeAiAnswer(video.value, cleanQ, currentTime.value)
    comments.value.splice(1, 0, {
      id: 'ai-' + Date.now(),
      author: 'EasyJob AI',
      avatarTone: 'lime',
      createdAt: '刚刚',
      content: answer.text,
      likes: 0,
      isAi: true,
      timestampSec: answer.timestamps[0],
    })
  }
}

async function shareVideo() {
  try {
    await navigator.clipboard.writeText(window.location.href)
    copied.value = true
    window.setTimeout(() => {
      copied.value = false
    }, 2000)
  } catch {
    copied.value = true
  }
}

function openRelated(id: string) {
  void router.push({ name: 'VideoDetail', params: { id } })
  window.scrollTo({ top: 0, behavior: 'smooth' })
}
</script>

<style scoped>
.video-detail-page {
  min-height: 100vh;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-family: var(--ej-font);
  padding: calc(var(--ej-header-height, 72px) + 22px) clamp(16px, 3.6vw, 48px) 72px;
  isolation: isolate;
}

.video-detail-page::before {
  content: '';
  position: fixed;
  inset: 0;
  z-index: -1;
  pointer-events: none;
  opacity: var(--ej-texture-opacity);
  background: repeating-radial-gradient(circle at 20% 30%, var(--ej-texture) 0 0.65px, transparent 0.85px 4px);
  background-size: 7px 7px;
}

.not-found-box {
  max-width: 520px;
  margin: 80px auto;
  padding: 48px 24px;
  text-align: center;
  background: var(--ej-surface);
  border: 1.5px solid var(--ej-ink);
  border-radius: 24px;
  box-shadow: var(--ej-shadow);
  display: grid;
  justify-items: center;
  gap: 12px;
}

.watch-shell {
  max-width: 1360px;
  margin: 0 auto;
  display: grid;
  gap: 18px;
}

.top-bar-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.top-meta-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.back-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 13px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font-size: 13px;
  font-weight: 650;
  text-decoration: none;
  transition: background 180ms ease, border-color 180ms ease, color 180ms ease;
}

.back-pill:hover {
  background: var(--studio-lime);
  border-color: var(--ej-ink);
  color: var(--ej-on-color);
}

.proto-tag {
  padding: 5px 11px;
  border-radius: 999px;
  border: 1px solid var(--ej-ink);
  background: color-mix(in srgb, var(--studio-violet) calc(var(--ej-tint) * 0.35), var(--ej-surface));
  color: var(--ej-ink);
  font-size: 11px;
  font-weight: 700;
}

.watch-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 390px;
  gap: 24px;
  align-items: start;
}

.watch-main {
  display: grid;
  gap: 20px;
  min-width: 0;
}

/* Video Info Card */
.video-meta-card,
.comments-card,
.ai-panel,
.related-card {
  background: var(--ej-surface);
  border: 1.5px solid var(--ej-ink);
  border-radius: 22px;
  padding: 22px;
  box-shadow: var(--ej-shadow);
  min-width: 0;
}

.video-meta-card {
  display: grid;
  gap: 16px;
}

.title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.cat-badge {
  padding: 3px 10px;
  border-radius: 999px;
  border: 1px solid var(--ej-ink);
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font-size: 12px;
  font-weight: 750;
}

.tag-pill {
  padding: 3px 9px;
  border-radius: 999px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  color: var(--ej-muted);
  font-size: 12px;
  font-weight: 600;
}

.video-meta-card h1 {
  margin: 0;
  font-size: clamp(20px, 2.4vw, 28px);
  font-weight: 850;
  line-height: 1.35;
  letter-spacing: -0.025em;
}

.stats-and-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 14px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--ej-hairline);
}

.author-block {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.author-avatar,
.comment-avatar {
  width: 40px;
  height: 40px;
  border-radius: 50%;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  font-weight: 800;
  font-size: 15px;
  border: 1.5px solid var(--ej-ink);
  color: var(--ej-on-color);
  background: var(--studio-coral-soft);
}

.author-avatar.tone-violet,
.comment-avatar.tone-violet {
  background: var(--studio-violet);
}

.author-avatar.tone-lime,
.comment-avatar.tone-lime {
  background: var(--studio-lime);
}

.author-copy {
  display: grid;
  gap: 2px;
}

.author-copy strong {
  font-size: 14px;
}

.author-copy span {
  font-size: 12px;
  color: var(--ej-muted);
}

.follow-chip,
.act-btn,
.btn-lime {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 15px;
  border-radius: 999px;
  border: 1px solid var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  text-decoration: none;
  transition: background 180ms ease, color 180ms ease, transform 200ms var(--studio-spring);
}

.follow-chip {
  background: var(--ej-ink);
  color: var(--ej-surface);
}

.follow-chip.following {
  background: var(--ej-canvas);
  color: var(--ej-ink);
  border-color: var(--ej-line);
}

.follow-chip:hover,
.act-btn:hover,
.btn-lime {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}

.action-buttons {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.act-btn {
  background: var(--ej-canvas);
  color: var(--ej-ink);
  border-color: var(--ej-line);
}

.act-btn.active {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}

.btn-sm {
  padding: 7px 14px;
  font-size: 12px;
}

.desc-box {
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  border-radius: 14px;
  padding: 14px 16px;
  display: grid;
  gap: 8px;
}

.desc-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12px;
  font-weight: 700;
  color: var(--ej-muted);
}

.desc-box p {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--ej-body);
}

.chapters-strip {
  display: grid;
  gap: 10px;
}

.strip-head {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13px;
}

.chapter-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.chapter-card {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border-radius: 12px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  text-align: left;
  font: inherit;
  font-size: 13px;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease;
}

.chapter-card:hover,
.chapter-card.active {
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.45), var(--ej-surface));
  border-color: var(--ej-ink);
}

.chapter-card.active {
  box-shadow: inset 3px 0 0 var(--studio-lime);
}

.chapter-card.active .chapter-time {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}

.chapter-time {
  padding: 2px 7px;
  border-radius: 6px;
  background: var(--ej-ink);
  color: var(--ej-surface);
  font-size: 11px;
  font-weight: 750;
  font-variant-numeric: tabular-nums;
  flex-shrink: 0;
}

.chapter-label {
  font-weight: 650;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Comments */
.comments-card {
  display: grid;
  gap: 16px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
}

.section-head h2 {
  margin: 0;
  font-size: 17px;
  font-weight: 800;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.section-head small {
  color: var(--ej-muted);
  font-weight: 600;
}

.mention-hint-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--ej-ink);
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.45), var(--ej-surface));
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.comment-form {
  display: grid;
  gap: 10px;
}

.comment-form textarea {
  width: 100%;
  resize: vertical;
  padding: 12px 14px;
  border-radius: 14px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 14px;
  line-height: 1.6;
}

.comment-form textarea:focus {
  outline: none;
  border-color: var(--ej-ink);
}

.comment-form-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 12px;
  color: var(--ej-muted);
}

.comment-form-foot code,
.comment-empty code {
  padding: 2px 6px;
  border-radius: 6px;
  background: var(--ej-accent-soft);
  color: var(--ej-ink);
  font-weight: 700;
}

.comment-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 12px;
}

.comment-item {
  display: flex;
  gap: 12px;
  padding: 14px;
  border-radius: 16px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
}

.comment-item.ai {
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.28), var(--ej-surface));
  border-color: var(--ej-ink);
}

.comment-avatar {
  width: 34px;
  height: 34px;
  font-size: 13px;
}

.comment-body {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 6px;
}

.comment-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
}

.comment-head small {
  color: var(--ej-muted);
  font-size: 12px;
}

.ai-role-badge {
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--ej-ink);
  color: var(--ej-surface);
  font-size: 10px;
  font-weight: 750;
}

.comment-body p {
  margin: 0;
  font-size: 14px;
  line-height: 1.65;
  white-space: pre-line;
  color: var(--ej-body);
}

.comment-empty {
  margin: 0;
  padding: 24px 0 8px;
  text-align: center;
  color: var(--ej-muted);
  font-size: 13px;
}

/* Right Rail */
.watch-rail {
  position: sticky;
  top: calc(var(--ej-header-height, 72px) + 18px);
  display: grid;
  gap: 20px;
  min-width: 0;
}

.ai-panel {
  padding: 18px;
  display: grid;
  gap: 14px;
}

.ai-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.ai-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.ai-icon-box {
  width: 36px;
  height: 36px;
  border-radius: 12px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border: 1.5px solid var(--ej-ink);
}

.ai-brand strong {
  display: block;
  font-size: 15px;
  font-weight: 800;
}

.ai-brand small {
  display: block;
  font-size: 11px;
  color: var(--ej-muted);
  font-variant-numeric: tabular-nums;
}

.rail-tabs {
  display: inline-flex;
  padding: 3px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
}

.rail-tabs button {
  padding: 5px 11px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--ej-muted);
  font: inherit;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.rail-tabs button.active {
  background: var(--ej-ink);
  color: var(--ej-surface);
}

.quick-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.prompt-chip {
  padding: 6px 10px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease;
}

.prompt-chip:hover {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}

.ai-messages {
  max-height: 300px;
  overflow-y: auto;
  display: grid;
  gap: 10px;
  padding-right: 2px;
}

.ai-msg {
  display: flex;
}

.ai-msg.user {
  justify-content: flex-end;
}

.ai-bubble {
  max-width: 92%;
  padding: 10px 13px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-line;
  display: grid;
  gap: 8px;
}

.ai-msg.assistant .ai-bubble {
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  color: var(--ej-ink);
}

.ai-msg.user .ai-bubble {
  background: var(--ej-ink);
  color: var(--ej-surface);
}

.ai-bubble p {
  margin: 0;
}

.msg-ts-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.ts-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid var(--ej-ink);
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font: inherit;
  font-size: 11px;
  font-weight: 750;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
}

.ai-input-row {
  display: flex;
  gap: 8px;
}

.ai-input-row input {
  flex: 1;
  min-width: 0;
  padding: 9px 13px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
}

.ai-input-row input:focus {
  outline: none;
  border-color: var(--ej-ink);
}

.ai-send-btn {
  width: 38px;
  height: 38px;
  border-radius: 50%;
  border: 1px solid var(--ej-ink);
  background: var(--studio-lime);
  color: var(--ej-on-color);
  display: grid;
  place-items: center;
  cursor: pointer;
  flex-shrink: 0;
}

.ai-send-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

/* Transcript Tab */
.transcript-search {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-canvas);
  color: var(--ej-muted);
}

.transcript-search input {
  flex: 1;
  border: 0;
  outline: none;
  background: transparent;
  color: var(--ej-ink);
  font-size: 13px;
}

.transcript-list {
  list-style: none;
  padding: 0;
  margin: 0;
  max-height: 340px;
  overflow-y: auto;
  display: grid;
  gap: 6px;
}

.transcript-list li {
  display: grid;
  grid-template-columns: 48px minmax(0, 1fr);
  gap: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  cursor: pointer;
  font-size: 12.5px;
  line-height: 1.55;
  border: 1px solid transparent;
  transition: background 150ms ease, border-color 150ms ease;
}

.transcript-list li:hover {
  background: var(--ej-canvas);
}

.transcript-list li.active {
  background: color-mix(in srgb, var(--studio-lime) calc(var(--ej-tint) * 0.42), var(--ej-surface));
  border-color: var(--ej-ink);
}

.t-time {
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  color: var(--ej-accent);
}

/* Related Videos */
.related-card {
  padding: 18px;
  display: grid;
  gap: 14px;
}

.related-card h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 800;
}

.related-list {
  list-style: none;
  padding: 0;
  margin: 0;
  display: grid;
  gap: 12px;
}

.related-item {
  display: grid;
  grid-template-columns: 118px minmax(0, 1fr);
  gap: 12px;
  cursor: pointer;
  padding: 6px;
  margin: -6px;
  border-radius: 14px;
  transition: background 160ms ease;
}

.related-item:hover {
  background: var(--ej-canvas);
}

.rel-thumb {
  position: relative;
  aspect-ratio: 16 / 9;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid color-mix(in srgb, var(--ej-ink) 10%, transparent);
  background: #18181b;
  padding: 0;
}

.rel-thumb-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: transform 240ms ease;
}

.related-item:hover .rel-thumb-img {
  transform: scale(1.04);
}

.rel-dur {
  position: absolute;
  right: 5px;
  bottom: 5px;
  padding: 2px 5px;
  border-radius: 4px;
  background: rgba(0, 0, 0, 0.72);
  color: #fff;
  font-size: 10px;
  font-weight: 600;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
}

.rel-info {
  display: grid;
  align-content: start;
  gap: 4px;
  min-width: 0;
}

.rel-info strong {
  font-size: 13px;
  line-height: 1.4;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.rel-info span,
.rel-info small {
  font-size: 11px;
  color: var(--ej-muted);
}

@media (max-width: 1080px) {
  .watch-layout {
    grid-template-columns: 1fr;
  }
  .watch-rail {
    position: static;
  }
}

@media (max-width: 680px) {
  .chapter-grid {
    grid-template-columns: 1fr;
  }
  .video-meta-card,
  .comments-card,
  .ai-panel,
  .related-card {
    padding: 16px;
  }
}
</style>

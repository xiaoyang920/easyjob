<template>
  <Teleport to="body">
    <div v-if="open && !docked" class="video-ai-backdrop" aria-hidden="true" @click="emit('close')" />

    <Transition name="video-ai-slide">
      <aside
        v-if="open"
        id="video-ai-panel"
        ref="panelRef"
        class="video-ai-drawer"
        :class="{ docked, resizing }"
        :style="drawerStyle"
        :role="docked ? 'complementary' : 'dialog'"
        :aria-modal="docked ? undefined : true"
        aria-label="视频 AI 助手"
        tabindex="-1"
        @keydown.esc.stop.prevent="emit('close')"
      >
        <PanelResizeHandle
          v-if="resizable"
          :width="width"
          :minimum="minWidth"
          :maximum="maxWidth"
          :default-width="defaultWidth"
          :enabled="open && resizable"
          label="调整视频 AI 侧边栏宽度"
          controls="video-ai-panel"
          @update:width="emit('update:width', $event)"
          @resizing="onResizing"
        />

        <div v-if="resizing" class="resize-width-badge" aria-live="polite">
          {{ width }} px
        </div>

        <header class="drawer-header">
          <div class="drawer-header-main">
            <span class="drawer-brand-icon" aria-hidden="true">
              <Sparkles :size="15" />
            </span>
            <div class="drawer-title-group">
              <div class="drawer-title-row">
                <h2>问 AI</h2>
                <span v-if="analysisStatusBadge" class="analysis-status-pill" :class="analysis?.status">
                  {{ analysisStatusBadge }}
                </span>
              </div>
              <p class="drawer-video-subtitle" :title="video.title">{{ video.title }}</p>
            </div>
          </div>

          <div class="drawer-header-actions">
            <button
              v-if="resizable && width !== defaultWidth"
              type="button"
              class="drawer-icon-btn"
              title="恢复默认宽度"
              aria-label="恢复侧边栏默认宽度"
              @click="emit('update:width', defaultWidth)"
            >
              <RotateCcw :size="15" />
            </button>
            <button
              type="button"
              class="drawer-icon-btn"
              title="关闭 (Esc)"
              aria-label="关闭视频 AI 侧边栏"
              @click="emit('close')"
            >
              <X :size="17" />
            </button>
          </div>
        </header>

        <div v-if="analysis?.status === 'ready'" class="drawer-tabs-bar">
          <div class="drawer-tabs" role="tablist" aria-label="视频分析视图">
            <button
              type="button"
              role="tab"
              :aria-selected="tab === 'ask'"
              :class="{ active: tab === 'ask' }"
              @click="emit('update:tab', 'ask')"
            >
              问答
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="tab === 'speech'"
              :class="{ active: tab === 'speech' }"
              @click="emit('update:tab', 'speech')"
            >
              语音字幕 ({{ speechSegments.length }})
            </button>
            <button
              type="button"
              role="tab"
              :aria-selected="tab === 'frame'"
              :class="{ active: tab === 'frame' }"
              @click="emit('update:tab', 'frame')"
            >
              画面文字 ({{ frameSegments.length }})
            </button>
          </div>
        </div>

        <div class="drawer-body">
          <p v-if="analysisNotice" class="drawer-inline-alert" role="status">{{ analysisNotice }}</p>

          <!-- Queued / Running -->
          <div
            v-if="analysis?.status === 'queued' || analysis?.status === 'running'"
            class="drawer-state-box"
          >
            <LoaderCircle :size="16" class="spin" />
            <span>正在识别视频语音与画面文字，完成后自动刷新（播放器可正常观看）。</span>
          </div>

          <!-- Disabled -->
          <div v-else-if="analysis?.status === 'disabled'" class="drawer-state-box muted">
            <span>当前环境未启用视频内容分析服务，播放器可正常观看。</span>
          </div>

          <!-- Failed -->
          <div v-else-if="analysis?.status === 'failed'" class="drawer-state-box failed">
            <span>视频内容分析失败，播放器仍可正常观看。</span>
            <button
              v-if="isOwnVideo"
              type="button"
              class="retry-analysis-btn"
              :disabled="retryBusy"
              @click="emit('retry')"
            >
              {{ retryBusy ? '正在提交…' : '重试分析' }}
            </button>
          </div>

          <!-- Ready Content -->
          <template v-else-if="analysis?.status === 'ready'">
            <!-- Q&A Tab -->
            <div v-if="tab === 'ask'" class="drawer-tab-panel ask-panel" role="tabpanel">
              <div v-if="!isLoggedIn" class="guest-ask-box">
                <p>登录后可围绕视频内容与画面提问</p>
                <button type="button" class="bili-action-btn" @click="emit('login')">立即登录</button>
              </div>

              <template v-else>
                <div v-if="qaHistory.length" class="qa-list">
                  <article v-for="item in qaHistory" :key="item.id" class="qa-item">
                    <div class="qa-q">
                      <span class="qa-q-label">问</span>
                      <span class="qa-q-text">{{ item.question }}</span>
                    </div>
                    <div class="qa-meta">
                      <span class="qa-mode-badge" :class="item.mode">{{ askModeLabel(item.mode) }}</span>
                      <span v-if="item.frameUsed" class="qa-frame-badge">已结合当前画面</span>
                      <span v-if="item.atSec !== null" class="qa-at-time">进度 {{ runtime(item.atSec) }}</span>
                    </div>
                    <!-- eslint-disable-next-line vue/no-v-html -- Answer HTML is generated by renderChatMarkdown and sanitized via DOMPurify safeHtml. -->
                    <div class="qa-answer" v-html="renderSafeAnswer(item.answer)" />
                    <div v-if="item.citations?.length" class="qa-citations">
                      <button
                        v-for="(cite, cIdx) in item.citations"
                        :key="cIdx + '-' + cite.startSec"
                        type="button"
                        class="citation-row"
                        @click="emit('seek', cite.startSec)"
                      >
                        <span class="cite-time">{{ runtime(cite.startSec) }}</span>
                        <span class="cite-kind" :class="cite.kind">{{ segmentKindLabel(cite.kind) }}</span>
                        <span class="cite-text">{{ cite.text }}</span>
                      </button>
                    </div>
                  </article>
                </div>

                <div v-else class="qa-empty-welcome">
                  <p class="qa-welcome-lead">针对当前视频内容或画面自由提问，回答将附带可点击跳转的时间戳。</p>
                  <div class="ai-quick-prompts">
                    <button
                      type="button"
                      class="prompt-btn"
                      :disabled="askLoading"
                      @click="emit('ask', '这个视频主要讲了什么？', null)"
                    >
                      这个视频主要讲了什么？
                    </button>
                    <button
                      type="button"
                      class="prompt-btn"
                      :disabled="askLoading"
                      @click="emit('ask', '当前画面上写了什么？', playerCurrentTime)"
                    >
                      当前画面上写了什么？
                    </button>
                  </div>
                </div>
              </template>
            </div>

            <!-- Speech Transcript Tab -->
            <div v-else-if="tab === 'speech'" class="drawer-tab-panel" role="tabpanel">
              <p v-if="allSegments.length === 0" class="seg-empty">未识别到语音或画面文字</p>
              <p v-else-if="speechSegments.length === 0" class="seg-empty">暂未识别到语音字幕</p>
              <template v-else>
                <p class="asr-tip">自动转写可能听错专有名词，点击时间戳可回放核对。</p>
                <div class="seg-list">
                  <button
                    v-for="(seg, idx) in speechSegments"
                    :key="idx + '-' + seg.startSec"
                    type="button"
                    class="seg-row"
                    :class="{ active: isSegmentActive(seg) }"
                    @click="emit('seek', seg.startSec)"
                  >
                    <span class="seg-time">{{ runtime(seg.startSec) }}</span>
                    <span v-if="seg.kind === 'mixed'" class="cite-kind mixed">
                      {{ segmentKindLabel(seg.kind) }}
                    </span>
                    <span class="seg-text">{{ seg.text }}</span>
                  </button>
                </div>
              </template>
            </div>

            <!-- Frame OCR Tab -->
            <div v-else class="drawer-tab-panel" role="tabpanel">
              <p v-if="allSegments.length === 0" class="seg-empty">未识别到语音或画面文字</p>
              <p v-else-if="frameSegments.length === 0" class="seg-empty">暂未识别到画面文字</p>
              <div v-else class="seg-list">
                <button
                  v-for="(seg, idx) in frameSegments"
                  :key="idx + '-' + seg.startSec"
                  type="button"
                  class="seg-row"
                  :class="{ active: isSegmentActive(seg) }"
                  @click="emit('seek', seg.startSec)"
                >
                  <span class="seg-time">{{ runtime(seg.startSec) }}</span>
                  <span class="cite-kind frame">画面</span>
                  <span class="seg-text">{{ seg.text }}</span>
                </button>
              </div>
            </div>
          </template>

          <!-- Fallback before analysis data is loaded -->
          <div v-else class="drawer-fallback">
            <p class="ai-drawer-tip">围绕《{{ video.title }}》可快速前往对话整理笔记：</p>
            <RouterLink to="/ai-chat" class="ai-open-link">进入完整对话 ›</RouterLink>
          </div>
        </div>

        <!-- Bottom-Anchored Composer (only in ready Q&A tab for signed-in users) -->
        <div
          v-if="analysis?.status === 'ready' && tab === 'ask' && isLoggedIn"
          class="drawer-composer"
        >
          <div v-if="qaHistory.length" class="ai-quick-prompts compact">
            <button
              type="button"
              class="prompt-btn"
              :disabled="askLoading"
              @click="emit('ask', '这个视频主要讲了什么？', null)"
            >
              这个视频主要讲了什么？
            </button>
            <button
              type="button"
              class="prompt-btn"
              :disabled="askLoading"
              @click="emit('ask', '当前画面上写了什么？', playerCurrentTime)"
            >
              当前画面上写了什么？
            </button>
          </div>

          <p v-if="askError" class="drawer-inline-alert danger" role="alert">{{ askError }}</p>

          <form class="ask-form" @submit.prevent="emit('ask', askInput)">
            <textarea
              ref="askTextareaRef"
              :value="askInput"
              rows="3"
              maxlength="500"
              :disabled="askLoading"
              placeholder="输入问题，例如：现在画面上写了什么？"
              aria-label="输入视频问答问题"
              @input="emit('update:askInput', ($event.target as HTMLTextAreaElement).value)"
              @keydown.enter.exact.prevent="emit('ask', askInput)"
            />
            <div class="ask-form-foot">
              <label class="attach-time-check">
                <input
                  type="checkbox"
                  :checked="attachCurrentTime"
                  @change="emit('update:attachCurrentTime', ($event.target as HTMLInputElement).checked)"
                />
                <span>结合当前进度 {{ runtime(playerCurrentTime) }}</span>
              </label>
              <button
                type="submit"
                class="bili-action-btn"
                :disabled="askLoading || !askInput.trim()"
              >
                {{ askLoading ? '提问中…' : '提问' }}
              </button>
            </div>
          </form>
        </div>

        <!-- Author-only Video to Article Draft Preview Footer -->
        <footer v-if="isOwnVideo && analysis?.status === 'ready'" class="drawer-author-foot">
          <button
            type="button"
            class="article-draft-btn"
            :disabled="previewLoading || allSegments.length === 0"
            :title="
              allSegments.length === 0
                ? '暂无可用片段，无法整理文章草稿'
                : '先预览整理结果，确认后再保存为草稿'
            "
            @click="emit('articlePreview')"
          >
            <FileText :size="14" />
            <span>{{ previewLoading ? '正在生成预览…' : '生成文章草稿' }}</span>
          </button>
          <span v-if="allSegments.length === 0" class="author-foot-hint">暂无可用片段</span>
          <span v-else-if="resizable" class="resize-hint-text">可拖动左侧边缘调整宽度</span>
        </footer>
        <footer v-else-if="resizable" class="drawer-quiet-foot">
          <span>拖动左侧边缘可调整宽度，双击还原默认</span>
        </footer>
      </aside>
    </Transition>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { FileText, LoaderCircle, RotateCcw, Sparkles, X } from '@lucide/vue'
import PanelResizeHandle from '@/components/PanelResizeHandle.vue'
import { renderChatMarkdown } from '@/utils/chatMarkdown'
import { safeHtml } from '@/utils/safeHtml'
import {
  askModeLabel,
  runtime,
  segmentKindLabel,
  type ChannelVideo,
  type VideoAnalysis,
  type VideoAnalysisSegment,
  type VideoAskMode,
} from '@/utils/videoChannel'

export type VideoQaEntry = {
  id: number
  question: string
  answer: string
  mode: VideoAskMode
  frameUsed: boolean
  atSec: number | null
  citations: VideoAnalysisSegment[]
}

const props = defineProps<{
  open: boolean
  video: ChannelVideo
  analysis: VideoAnalysis | null
  analysisNotice: string
  analysisStatusBadge: string
  isLoggedIn: boolean
  isOwnVideo: boolean
  playerCurrentTime: number
  retryBusy: boolean
  askLoading: boolean
  askError: string
  askInput: string
  attachCurrentTime: boolean
  tab: 'ask' | 'speech' | 'frame'
  qaHistory: VideoQaEntry[]
  previewLoading: boolean
  width: number
  minWidth: number
  maxWidth: number
  defaultWidth: number
  docked: boolean
  resizable: boolean
}>()

const emit = defineEmits<{
  close: []
  'update:width': [width: number]
  'update:tab': [tab: 'ask' | 'speech' | 'frame']
  'update:askInput': [value: string]
  'update:attachCurrentTime': [value: boolean]
  resizing: [value: boolean]
  login: []
  retry: []
  ask: [question: string, explicitAtSec?: number | null]
  seek: [sec: number]
  articlePreview: []
}>()

const panelRef = ref<HTMLElement>()
const askTextareaRef = ref<HTMLTextAreaElement>()
const resizing = ref(false)

const allSegments = computed(() =>
  Array.isArray(props.analysis?.segments) ? props.analysis!.segments! : [],
)
const speechSegments = computed(() =>
  allSegments.value.filter((seg) => seg.kind === 'speech' || seg.kind === 'mixed'),
)
const frameSegments = computed(() => allSegments.value.filter((seg) => seg.kind === 'frame'))

const drawerStyle = computed(() =>
  props.resizable
    ? { width: `${props.width}px` }
    : undefined,
)

function onResizing(value: boolean) {
  resizing.value = value
  emit('resizing', value)
}

function renderSafeAnswer(text: string): string {
  return safeHtml(renderChatMarkdown(text || ''))
}

function isSegmentActive(seg: VideoAnalysisSegment): boolean {
  const t = props.playerCurrentTime
  const end =
    Number.isFinite(seg.endSec) && seg.endSec >= seg.startSec ? seg.endSec : seg.startSec + 2
  return t >= seg.startSec && t < end + 0.25
}

function focusInput() {
  void nextTick(() => {
    if (askTextareaRef.value) {
      askTextareaRef.value.focus({ preventScroll: true })
    } else {
      panelRef.value?.focus({ preventScroll: true })
    }
  })
}

watch(
  () => props.open,
  (isOpen) => {
    if (!isOpen) {
      if (resizing.value) onResizing(false)
      return
    }
    focusInput()
  },
)

defineExpose({ focusInput })
</script>

<style scoped>
.video-ai-backdrop {
  position: fixed;
  inset: var(--ej-header-height, 72px) 0 0;
  z-index: 1990;
  background: color-mix(in srgb, var(--ej-ink) 18%, transparent);
  backdrop-filter: blur(2px);
}

.video-ai-drawer {
  --bili-blue: var(--ej-accent, #1e80ff);
  --bili-blue-hover: var(--ej-accent-hover, #1171ee);
  --bili-blue-soft: var(--ej-accent-soft, #eaf3ff);
  position: fixed;
  z-index: 2000;
  top: var(--ej-header-height, 72px);
  right: 0;
  bottom: 0;
  width: min(440px, 100vw);
  max-width: min(800px, calc(100vw - 24px));
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 0;
  border-left: 1px solid var(--ej-line);
  border-radius: 0;
  background: var(--ej-surface);
  color: var(--ej-ink);
  font-family: var(--ej-font);
  box-shadow: -4px 0 24px rgba(24, 25, 28, 0.06);
  outline: none;
}

.video-ai-drawer.resizing {
  user-select: none;
}

.resize-width-badge {
  position: absolute;
  top: 14px;
  left: 16px;
  z-index: 5;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--ej-ink);
  color: var(--ej-surface);
  font-size: 11px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  pointer-events: none;
}

.drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 16px 12px 18px;
  border-bottom: 1px solid var(--ej-hairline);
  background: var(--ej-surface);
  flex-shrink: 0;
}

.drawer-header-main {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  flex: 1;
}

.drawer-brand-icon {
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

.drawer-title-group {
  min-width: 0;
  display: grid;
  gap: 2px;
}

.drawer-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.drawer-title-row h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  line-height: 1.25;
  color: var(--ej-ink);
}

.drawer-video-subtitle {
  margin: 0;
  font-size: 11.5px;
  color: var(--ej-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drawer-header-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.drawer-icon-btn {
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--ej-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background 140ms ease, color 140ms ease;
}

.drawer-icon-btn:hover {
  background: var(--ej-soft);
  color: var(--ej-ink);
}

.analysis-status-pill {
  padding: 0;
  border-radius: 0;
  background: transparent;
  color: var(--ej-muted);
  font-size: 12px;
  font-weight: 400;
  white-space: nowrap;
}

.analysis-status-pill.ready {
  background: transparent;
  color: var(--ej-muted);
}

.analysis-status-pill.failed {
  background: transparent;
  color: var(--ej-coral-text, #dc2626);
}

.drawer-tabs-bar {
  padding: 0 20px;
  border-bottom: 1px solid var(--ej-line);
  flex-shrink: 0;
}

.drawer-tabs {
  display: flex;
  gap: 22px;
  padding: 0;
  border-radius: 0;
  background: transparent;
}

.drawer-tabs button {
  flex: 0 0 auto;
  padding: 9px 0 10px;
  border: 0;
  border-bottom: 2px solid transparent;
  border-radius: 0;
  background: transparent;
  color: var(--ej-body);
  font: inherit;
  font-size: 13.5px;
  font-weight: 400;
  white-space: nowrap;
  cursor: pointer;
  transition: color 140ms ease, border-color 140ms ease;
}

.drawer-tabs button:hover:not(.active) {
  color: var(--ej-ink);
}

.drawer-tabs button.active {
  background: transparent;
  color: var(--bili-blue);
  border-bottom-color: var(--bili-blue);
  font-weight: 500;
  box-shadow: none;
}

.drawer-body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 14px 16px 14px 18px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.drawer-tab-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 0;
}

.drawer-state-box {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 13px;
  line-height: 1.55;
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
  padding: 5px 12px;
  border: 0;
  border-radius: 6px;
  background: var(--bili-blue);
  color: #fff;
  font: inherit;
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
}

.retry-analysis-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.drawer-inline-alert {
  margin: 0;
  padding: 8px 11px;
  border-radius: 8px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font-size: 12.5px;
  line-height: 1.5;
}

.drawer-inline-alert.danger {
  background: rgba(240, 75, 75, 0.1);
  color: #dc2626;
}

.guest-ask-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px;
  border-radius: 10px;
  background: var(--ej-soft);
}

.guest-ask-box p {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ej-body);
}

.guest-ask-box .bili-action-btn {
  flex-shrink: 0;
}

.qa-empty-welcome {
  display: grid;
  gap: 12px;
  padding: 4px 0;
  border-radius: 0;
  background: transparent;
  border: 0;
}

.qa-welcome-lead {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--ej-muted);
}

.qa-list {
  display: grid;
  gap: 18px;
}

.qa-item {
  display: grid;
  gap: 8px;
  padding: 0 0 16px;
  border-radius: 0;
  background: transparent;
  border: 0;
  border-bottom: 1px solid var(--ej-hairline);
}

.qa-item:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.qa-q {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--ej-ink);
  font-weight: 550;
}

.qa-q-label {
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
  font-size: 11px;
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
  font-size: 11.5px;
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
  font-size: 13px;
  line-height: 1.7;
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
  gap: 5px;
}

.citation-row,
.seg-row {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
  padding: 7px 9px;
  border: 0;
  border-radius: 7px;
  background: var(--ej-soft);
  color: var(--ej-body);
  font: inherit;
  font-size: 12.5px;
  line-height: 1.5;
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
  line-height: 1.65;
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
  font-size: 12.5px;
  color: var(--ej-muted);
  line-height: 1.55;
}

.seg-empty {
  padding: 24px 8px;
  text-align: center;
}

.drawer-fallback {
  display: grid;
  gap: 8px;
  padding: 12px 14px;
  border-radius: 10px;
  background: var(--ej-soft);
}

.ai-drawer-tip {
  margin: 0;
  font-size: 13px;
  color: var(--ej-muted);
  line-height: 1.55;
}

.ai-open-link {
  justify-self: start;
  color: var(--bili-blue);
  font-size: 13px;
  font-weight: 550;
  text-decoration: none;
}

.ai-open-link:hover {
  text-decoration: underline;
}

.drawer-composer {
  flex-shrink: 0;
  padding: 12px 16px 12px 18px;
  border-top: 1px solid var(--ej-hairline);
  background: var(--ej-surface);
  display: grid;
  gap: 8px;
}

.ai-quick-prompts {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.ai-quick-prompts.compact {
  gap: 6px;
}

.prompt-btn {
  padding: 6px 11px;
  border-radius: 6px;
  border: 0;
  background: var(--ej-soft);
  color: var(--ej-body);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  transition: background 140ms ease, color 140ms ease;
}

.prompt-btn:hover:not(:disabled) {
  background: var(--bili-blue-soft);
  color: var(--bili-blue);
}

.prompt-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.ask-form {
  display: grid;
  gap: 8px;
}

.ask-form textarea {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  min-height: 68px;
  max-height: 180px;
  padding: 10px 12px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: var(--ej-soft);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13.5px;
  line-height: 1.55;
  outline: none;
  transition: background 140ms ease, border-color 140ms ease;
}

.ask-form textarea:focus {
  background: var(--ej-surface);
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
  gap: 6px;
  font-size: 12px;
  color: var(--ej-muted);
  cursor: pointer;
  font-variant-numeric: tabular-nums;
}

.bili-action-btn {
  padding: 6px 16px;
  border: 0;
  border-radius: 8px;
  background: var(--bili-blue);
  color: #fff;
  font: inherit;
  font-size: 13px;
  font-weight: 550;
  white-space: nowrap;
  cursor: pointer;
  transition: background 140ms ease;
}

.bili-action-btn:hover:not(:disabled) {
  background: var(--bili-blue-hover);
}

.bili-action-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.drawer-author-foot {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 16px 12px 18px;
  border-top: 1px solid var(--ej-hairline);
  background: var(--ej-canvas);
}

.drawer-quiet-foot {
  flex-shrink: 0;
  padding: 7px 16px 8px 18px;
  border-top: 1px solid var(--ej-hairline);
  background: var(--ej-canvas);
  font-size: 11px;
  color: var(--ej-muted);
  text-align: center;
}

.article-draft-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 10px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--ej-body);
  font: inherit;
  font-size: 12.5px;
  font-weight: 400;
  cursor: pointer;
  transition: background 140ms ease, color 140ms ease;
}

.article-draft-btn:hover:not(:disabled) {
  background: var(--ej-soft);
  color: var(--bili-blue);
}

.article-draft-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.author-foot-hint,
.resize-hint-text {
  font-size: 11.5px;
  color: var(--ej-muted);
  white-space: nowrap;
}

.spin {
  animation: video-ai-spin 1s linear infinite;
}

@keyframes video-ai-spin {
  to {
    transform: rotate(360deg);
  }
}

.video-ai-slide-enter-active,
.video-ai-slide-leave-active {
  transition: opacity 200ms ease, transform 220ms cubic-bezier(0.22, 1, 0.36, 1);
}

.video-ai-slide-enter-from,
.video-ai-slide-leave-to {
  opacity: 0;
  transform: translateX(20px);
}

@media (max-width: 767px) {
  .video-ai-drawer {
    top: calc(var(--ej-header-height, 64px) + 8px);
    right: 8px;
    bottom: 8px;
    width: calc(100vw - 16px) !important;
    max-width: calc(100vw - 16px);
    border-radius: 16px;
  }

  .resize-hint-text {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .video-ai-slide-enter-active,
  .video-ai-slide-leave-active {
    transition: none;
  }
}
</style>

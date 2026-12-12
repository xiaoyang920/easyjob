<template>
  <div :class="['conversation-sidebar', { hidden: !visible }]">
    <div class="sidebar-header">
      <div class="sidebar-heading"><h3>我的对话</h3><p>随时回到之前的话题</p></div>
      <button class="new-chat-btn" @click="emit('new-chat')" :disabled="newChatDisabled">
        <svg viewBox="0 0 24 24" width="18" height="18">
          <path fill="currentColor" d="M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z"/>
        </svg>
        开启新对话
      </button>
    </div>

    <div class="conversation-search-wrap">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/></svg>
      <input v-model="keyword" class="conversation-search" aria-label="搜索对话" maxlength="80" placeholder="搜索对话…" />
      <button v-if="keyword" class="conversation-search-clear" aria-label="清空对话搜索" @click="keyword = ''">×</button>
    </div>
    <div class="conversation-list" @scroll="handleConversationScroll">
      <details class="recent-ai-runs" @toggle="refreshOpenedRuns">
        <summary>最近运行</summary>
        <p v-if="aiRunConnection === 'reconnecting'" role="status">暂时无法同步运行记录，正在重试…</p>
        <p v-else-if="!aiRunSynced" role="status">正在同步运行记录…</p>
        <p v-else-if="!recentAiRuns.length">暂无运行记录</p>
        <ul v-if="recentAiRuns.length">
          <li v-for="run in recentAiRuns" :key="run.runId">
            <RouterLink :to="{ path: '/ai-chat', query: { conversationId: run.conversationId } }">
              <span>{{ run.title || '未命名对话' }}</span>
              <small>{{ runCategory(run) }} · {{ runStatusLabel(run) }}</small>
            </RouterLink>
          </li>
        </ul>
      </details>
      <section v-for="group in groups" :key="group.scope" class="conversation-group">
        <button class="conversation-group-toggle" @click="emit('toggle-group', group.scope)" :aria-expanded="group.open">
          <span class="conversation-group-title">{{ group.title }}<span v-if="group.updates" class="conversation-group-updates" :aria-label="`${group.updates} 条未读更新`">{{ group.updates }} 条更新</span></span><svg :class="{ expanded: group.open }" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m9 5 7 7-7 7"/></svg>
        </button>
        <template v-if="group.open">
          <AiConversationItem
            v-for="conv in group.items"
            :key="conv.conversationId"
            :conversation="conv"
            :active="String(currentConversationId) === String(conv.conversationId)"
            :time="formatTime(conv.updateTime)"
            :status="conversationStatus(conv.conversationId)"
            :busy="conversationBusy(conv.conversationId)"
            :updating="updatingConversationIds.has(String(conv.conversationId))"
            @select="emit('select', conv)"
            @pin="emit('pin', conv)"
            @rename="emit('rename', conv)"
            @delete="emit('delete', conv)"
          />
          <div v-if="group.items.length === 0 && !loading" class="no-conversations">{{ keyword.trim() ? '没有找到匹配的对话' : group.scope === 'article' ? '在文章页提问后，对话会出现在这里' : group.scope === 'writing' ? '写作时与 AI 的讨论会出现在这里' : '开启新对话，聊聊你的想法' }}</div>
          <button v-if="hasMoreByScope[group.scope] && group.items.length" class="conversation-load-more" :disabled="loadingMore" @click="emit('load-more', group.scope)">加载更多</button>
        </template>
      </section>

      <div v-if="loading" class="loading-conversations">
        加载中...
      </div>
      <div v-if="loadingMore" class="loading-conversations">
        加载更多...
      </div>
    </div>
    <RouterLink to="/ai-plugins" class="sidebar-memory-link"><span class="sidebar-memory-icon" aria-hidden="true">＋</span><span><strong>插件</strong><small>启用并连接外部工具</small></span><span aria-hidden="true">↗</span></RouterLink>
    <RouterLink to="/ai-memory" class="sidebar-memory-link"><span class="sidebar-memory-icon" aria-hidden="true">✦</span><span><strong>长期记忆</strong><small>管理记住的偏好与信息</small></span><span aria-hidden="true">↗</span></RouterLink>
  </div>
</template>

<script setup lang="ts">
import AiConversationItem from '@/components/AiConversationItem.vue'
import { aiRunConnection, aiRunSynced, recentAiRuns, refreshAiRuns } from '@/utils/aiRuns'
import type { ConversationScope, ConversationSource } from '@/utils/conversationScope'
import { runCategory, runStatusLabel } from '@/utils/runOverview'

interface ConversationEntry extends ConversationSource {
  conversationId: string
  title?: string
  isPinned?: boolean | number | string
  originArticleTitle?: string
  updateTime?: string
}

interface ConversationGroup {
  scope: ConversationScope
  title: string
  open: boolean
  items: ConversationEntry[]
  updates: number
}

const props = defineProps<{
  visible: boolean
  newChatDisabled: boolean
  groups: ConversationGroup[]
  currentConversationId: string | null
  hasMoreByScope: Record<ConversationScope, boolean>
  loading: boolean
  loadingMore: boolean
  conversationStatus: (id: string) => string
  conversationBusy: (id: string) => boolean
  updatingConversationIds: ReadonlySet<string>
}>()

const keyword = defineModel<string>('keyword', { required: true })
const emit = defineEmits<{
  'new-chat': []
  'toggle-group': [scope: ConversationScope]
  'load-more': [scope: ConversationScope]
  select: [conversation: ConversationEntry]
  pin: [conversation: ConversationEntry]
  rename: [conversation: ConversationEntry]
  delete: [conversation: ConversationEntry]
}>()

function refreshOpenedRuns(event: Event) {
  if ((event.currentTarget as HTMLDetailsElement).open) void refreshAiRuns()
}

function handleConversationScroll(event: Event) {
  const list = event.currentTarget as HTMLElement
  if (list.scrollHeight - list.scrollTop - list.clientHeight >= 50) return
  const group = props.groups.find(group => group.open && props.hasMoreByScope[group.scope])
  if (group) emit('load-more', group.scope)
}

function formatTime(timeStr?: string): string {
  if (!timeStr) return ''
  const date = new Date(timeStr)
  const now = new Date()
  const diff = now.getTime() - date.getTime()

  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return Math.floor(diff / 60000) + '分钟前'
  if (diff < 86400000) return Math.floor(diff / 3600000) + '小时前'
  if (diff < 604800000) return Math.floor(diff / 86400000) + '天前'

  return `${date.getMonth() + 1}/${date.getDate()}`
}
</script>

<style scoped>
.conversation-sidebar {
  width: 280px;
  background: var(--ej-surface);
  border-right: 1px solid var(--ej-hairline);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  height: 100%;
  overflow: hidden;
}

.sidebar-header {
  padding: 20px;
  border-bottom: 1px solid var(--ej-hairline);
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.sidebar-header h3 {
  margin: 0;
  font-size: 16px;
  color: var(--ej-ink);
  font-weight: 600;
}

.new-chat-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 14px;
  background: var(--ej-accent);
  color: var(--ej-surface);
  border: none;
  border-radius: 8px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 500;
  transition: background 0.2s ease, transform 0.15s ease;
}

.new-chat-btn:hover {
  background: var(--ej-ink);
  transform: translateY(-1px);
}

.conversation-list {
  flex: 1;
  overflow-y: auto;
  padding: 12px;
}

.recent-ai-runs { margin-bottom: 8px; }
.recent-ai-runs summary { padding: 8px 12px; cursor: pointer; font-weight: 600; }
.recent-ai-runs p { margin: 6px 12px; font-size: 12px; color: var(--ej-muted); }
.recent-ai-runs ul { max-height: 230px; overflow: auto; overscroll-behavior: contain; margin: 0; padding: 0; list-style: none; }
.recent-ai-runs a { display: grid; gap: 3px; padding: 7px 12px; color: var(--ej-ink); text-decoration: none; border-radius: 8px; }
.recent-ai-runs a:hover { background: var(--ej-canvas); }
.recent-ai-runs a span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-ai-runs small { color: var(--ej-muted); }

.conversation-item {
  display: flex;
  align-items: center;
  gap: 0;
  padding: 0;
  border-radius: 10px;
  cursor: pointer;
  position: relative;
  margin-bottom: 6px;
  transition: all 0.2s;
}

.conversation-item:hover {
  background: var(--ej-canvas);
}

.conversation-item.active {
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
}

.sidebar-heading p { margin: 6px 0 0; color: var(--ej-muted); font-size: 12px; }
.conversation-search-wrap { display: flex; align-items: center; gap: 8px; margin: 4px 16px 12px; padding: 0 10px; min-height: 40px; border: 1px solid var(--ej-line); border-radius: 10px; background: var(--ej-surface); }
.conversation-search-wrap:focus-within { outline: 2px solid var(--ej-accent); outline-offset: 2px; }
.conversation-search-wrap > svg { width: 16px; height: 16px; flex-shrink: 0; color: var(--ej-muted); }
.conversation-search { flex: 1; min-width: 0; width: 0; padding: 10px 0; border: 0; background: transparent; font-size: 12px; color: var(--ej-ink); outline: 0; }
.conversation-search-clear { width: 24px; height: 24px; flex-shrink: 0; border: 0; border-radius: 5px; background: transparent; color: var(--ej-muted); font-size: 19px; cursor: pointer; }
.conversation-search-clear:hover { color: var(--ej-ink); background: var(--ej-soft); }
.sidebar-memory-link { display: flex; align-items: center; gap: 10px; flex-shrink: 0; margin: 8px 16px 16px; padding: 14px 2px 0; border-top: 1px solid var(--ej-line); text-decoration: none; color: var(--ej-ink); }
.sidebar-memory-icon { display: grid; place-items: center; width: 30px; height: 30px; border-radius: 9px; background: var(--ej-surface); font-size: 20px; }
.sidebar-memory-link > span:nth-child(2) { display: flex; flex: 1; flex-direction: column; gap: 4px; }
.sidebar-memory-link strong { font-size: 12px; font-weight: 600; }
.sidebar-memory-link small { color: var(--ej-muted); font-size: 10px; }
.sidebar-memory-link:hover strong { text-decoration: underline; text-underline-offset: 3px; }

.no-conversations,
.loading-conversations {
  text-align: center;
  color: var(--ej-muted);
  padding: 40px 0;
  font-size: 14px;
}

.conversation-group + .conversation-group { margin-top: 20px; }
.conversation-group-toggle { display: flex; align-items: center; justify-content: space-between; width: 100%; padding: 8px 12px; border: 0; background: transparent; color: var(--ej-muted); font-size: 12px; font-weight: 650; cursor: pointer; }
.conversation-group-toggle svg { width: 12px; height: 12px; transition: transform 160ms; }
.conversation-group-toggle svg.expanded { transform: rotate(90deg); }
.conversation-group-title { display: inline-flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.conversation-group-updates { padding: 2px 7px; border: 1px solid var(--ej-line); border-radius: 999px; background: var(--studio-lime-soft); color: var(--ej-on-color); font-size: 10px; font-weight: 600; line-height: 1.5; }
.conversation-load-more { width: 100%; padding: 10px; background: transparent; border: 0; color: var(--ej-muted); cursor: pointer; font-size: 12px; }

@media (max-width: 768px) {
  .conversation-sidebar {
    position: fixed;
    left: 0;
    top: 56px;
    bottom: 0;
    width: 280px;
    z-index: 100;
    transform: translateX(0);
    transition: transform 0.3s ease;
  }

  .conversation-sidebar.hidden {
    transform: translateX(-100%);
  }

  .sidebar-header {
    padding: 12px 15px;
  }

  .sidebar-header h3 {
    font-size: 15px;
  }

  .new-chat-btn {
    padding: 6px 12px;
    font-size: 12px;
  }
}

@media (max-width: 480px) {
  .conversation-sidebar {
    top: 52px;
    width: 100%;
  }

  .sidebar-header {
    padding: 10px 12px;
  }
}
</style>

<template>
  <aside v-if="open" class="discussion" aria-label="文档批注" @keydown.esc.stop="close">
    <header>
      <MessageSquareText :size="19" /><strong>批注</strong>
      <span class="count">{{ roots.filter((r) => !r.resolved).length }}</span>
      <button aria-label="刷新批注" title="刷新批注" :disabled="loading" @click="reload">
        <RefreshCw :size="16" />
      </button>
      <button aria-label="关闭批注" @click="close"><X :size="18" /></button>
    </header>
    <nav aria-label="筛选批注">
      <button
        v-for="(name, key) in filters"
        :key="key"
        :aria-pressed="filter === key"
        @click="filter = key"
      >
        {{ name }}
      </button>
    </nav>
    <div v-if="problem" class="error" role="alert">
      {{ problem }} <button @click="reload">重新加载</button>
    </div>
    <div class="threads">
      <p v-if="!board && !problem" role="status">正在加载批注…</p>
      <p v-else-if="board && !threads.length" class="empty">
        {{
          filter === 'open'
            ? '暂无待处理批注'
            : filter === 'mine'
              ? '暂无提及你的批注'
              : '暂无已解决的批注'
        }}
      </p>
      <section
        v-for="root in threads"
        :key="root.id"
        :id="'thread-' + root.id"
        :class="{ chosen: active === root.id }"
      >
        <button
          class="quote"
          :disabled="detached(root.id)"
          title="定位原文"
          @click="locate(root.id)"
        >
          <span v-if="detached(root.id)">原文已删除 · </span>{{ root.quote }}
        </button>
        <div v-for="msg in [root, ...(replies.get(root.id) || [])]" :key="msg.id" class="entry">
          <div class="by">
            <b>{{ msg.name || '协作成员' }}</b><time>{{
              localDateTime(new Date(Number(msg.createdAt)).toISOString(), false)
            }}</time>
          </div>
          <div class="text">
            <span v-if="msg.mention" class="mention">@{{ msg.mentionName || '协作成员' }} </span
            >{{ msg.text }}
          </div>
        </div>
        <footer>
          <small v-if="root.resolved"><Check :size="14" /> 已解决</small>
          <button v-else-if="writer" :disabled="busy" @click="reply(root)">回复</button>
          <button
            v-if="writer && (head?.role === 'OWNER' || root.author === user)"
            :disabled="busy"
            @click="resolve(root)"
          >
            {{ root.resolved ? '重新打开' : '解决' }}
          </button>
        </footer>
      </section>
    </div>
    <form v-if="writer && composing" @submit.prevent="publish">
      <div class="target">
        <span>{{ parent ? '回复 ' + parent.name : '「' + quote + '」' }}</span>
        <button type="button" :disabled="busy" aria-label="取消输入" @click="cancel">
          <X :size="15" />
        </button>
      </div>
      <textarea
        ref="input"
        v-model="text"
        maxlength="2000"
        rows="3"
        :disabled="busy"
        :placeholder="parent ? '写下回复…' : '写下批注…'"
        aria-label="批注内容"
        @keydown.ctrl.enter.prevent="publish"
        @keydown.meta.enter.prevent="publish"
      />
      <div class="send">
        <select v-model="mention" aria-label="提及成员" :disabled="busy">
          <option value="">@ 提及成员</option>
          <option v-for="member in others" :key="member.user" :value="member.user">
            @{{ member.name }} · {{ member.user }}
          </option>
        </select>
        <button class="primary" :disabled="!head || !text.trim() || busy || invalid">
          {{ parent ? '发送回复' : '发表批注' }}
        </button>
      </div>
      <p v-if="invalid" role="alert">
        {{ parent ? '讨论已解决，请取消回复' : '选中文字已变更，请重新选择原文' }}
      </p>
    </form>
    <div v-else class="bottom">
      <button v-if="writer" class="primary" :disabled="!head" @mousedown.prevent @click="compose">
        选中文字添加批注
      </button>
      <p v-else>{{ head ? '当前为只读模式' : '等待文档同步…' }}</p>
    </div>
  </aside>
</template>
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { Check, MessageSquareText, RefreshCw, X } from '@lucide/vue'
import { ElMessage } from 'element-plus'
import type { Editor } from '@tiptap/core'
import { TextSelection, type EditorState } from '@tiptap/pm/state'
import { getVersion, sendableSteps } from 'prosemirror-collab'
import { catchUp, commentsKey, composingId, visibleRanges } from '@/collab/comments'
import { selectedText, type Anchor } from '@/collab/commentRange'
import type { Confirmed } from '@/collab/client'
import { bindDraftSession } from '@/collab/session'
import { latestRequest } from '@/utils/latestRequest'
import { localDateTime } from '@/utils/displayDate'
import request from '@/utils/request'

type Entry = {
  id: string
  parent: string | null
  author: string
  name: string
  mention: string | null
  mentionName: string | null
  text: string
  quote: string
  createdAt: number
  resolved: boolean
}
type Board = {
  updating?: boolean
  version: number
  entries: Entry[]
  anchors: Anchor[]
  members: { user: string; name: string }[]
}
const props = defineProps<{
  session: string
  editor: Editor
  state: EditorState
  head: Confirmed | null
  open: boolean
  revision: number
}>()
const emit = defineEmits<{ close: []; open: [] }>()
const user = localStorage.getItem('userId')
const login = bindDraftSession()
const url = '/collab/' + encodeURIComponent(props.session) + '/comments'
const board = shallowRef<Board>()
const filters = { open: '待处理', mine: '@ 我的', done: '已解决' }
const filter = ref<keyof typeof filters>('open')
const input = ref<HTMLTextAreaElement>()
const text = ref(''),
  quote = ref(''),
  mention = ref(''),
  problem = ref('')
const parent = shallowRef<Entry>()
const composing = computed(() => !!parent.value || !!quote.value)
const busy = ref(false),
  loading = ref(false)
const role = ref(props.head?.role)
const writer = computed(() => role.value === 'EDITOR' || role.value === 'OWNER')
const others = computed(() => board.value?.members.filter((m) => m.user !== user) || [])
const roots = computed(() => board.value?.entries.filter((e) => !e.parent).reverse() || [])
const replies = computed(() => {
  const byParent = new Map<string, Entry[]>()
  for (const entry of board.value?.entries || [])
    if (entry.parent) {
      const items = byParent.get(entry.parent) || []
      items.push(entry)
      byParent.set(entry.parent, items)
    }
  return byParent
})
const threads = computed(() =>
  roots.value.filter((root) =>
    filter.value === 'mine'
      ? [root, ...(replies.value.get(root.id) || [])].some((e) => e.mention === user)
      : root.resolved === (filter.value === 'done'),
  ),
)
const ranges = computed(() => visibleRanges(props.state))
const active = computed(() => commentsKey.getState(props.state)?.active)
const detached = (id: string) => (ranges.value.get(id)?.from ?? -1) < 0
const invalid = computed(() => {
  if (parent.value) return !roots.value.some((e) => e.id === parent.value!.id && !e.resolved)
  const range = ranges.value.get(composingId)
  return !!quote.value && (!range || selectedText(props.state.doc, range) !== quote.value)
})
function update(meta: object) {
  const e = props.editor
  if (!e.isDestroyed) e.view.dispatch(e.state.tr.setMeta(commentsKey, meta))
}
function locate(id: string) {
  update({ active: id })
  props.editor.view.dom
    .querySelector('[data-comment-id="' + id + '"]')
    ?.scrollIntoView({ block: 'center', behavior: 'smooth' })
}
function onHighlight(event: MouseEvent) {
  const id = (event.target as HTMLElement).closest<HTMLElement>('[data-comment-id]')?.dataset
    .commentId
  if (!id || id === composingId) return
  if (!props.open) emit('open')
  filter.value = roots.value.find((r) => r.id === id)?.resolved ? 'done' : 'open'
  update({ active: id })
}
const requests = latestRequest()
let disposed = false
let waiting: Board | undefined
let timer: number | undefined
function install(next: Board) {
  if (disposed || !login()) return
  if (next.updating) {
    schedule()
    return
  }
  const state = props.editor.state
  if (next.version > getVersion(state)) {
    waiting = next
    return
  }
  const ids = new Set(
    props.open
      ? next.entries.filter((e) => !e.resolved && !e.parent).map((e) => e.id)
      : next.anchors.map((a) => a.id),
  )
  const mapped = catchUp(state, next.version, next.anchors)
  if (!mapped) {
    schedule()
    return
  }
  if (props.open) board.value = next
  waiting = undefined
  // Keep resolved ranges for navigation; only open discussions are highlighted.
  const chosen = commentsKey.getState(state)?.active || ''
  update({
    ranges: mapped,
    openIds: ids,
    active: chosen === composingId || ids.has(chosen) ? chosen : '',
  })
}
async function reload() {
  if (disposed || !login()) return
  window.clearTimeout(timer)
  const ticket = requests.begin()
  const open = props.open
  waiting = undefined
  loading.value = true
  problem.value = ''
  try {
    const { data } = await request.get<Board>(url, {
      signal: ticket.signal,
      params: open ? undefined : { anchorsOnly: true },
    })
    if (ticket.isCurrent() && open === props.open) install(data)
  } catch (error: any) {
    if (ticket.isCurrent()) {
      board.value = undefined
      waiting = undefined
      update({ ranges: new Map() })
      problem.value = error?.message || '批注加载失败'
    }
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
function schedule() {
  window.clearTimeout(timer)
  timer = window.setTimeout(reload, 120)
}
watch(() => props.revision, schedule)
watch(
  () => getVersion(props.state),
  (version) => {
    if (waiting && version >= waiting.version) install(waiting)
  },
)
watch(
  () => props.head,
  (head) => {
    if (!head) return
    role.value = head.role
    if (!writer.value && composing.value) cancel()
  },
)
function focus() {
  void nextTick(() => input.value?.focus())
}
function compose() {
  if (!writer.value || !props.head || busy.value) return
  const state = props.editor.state
  const { from, to } = state.selection
  const selected = state.selection instanceof TextSelection && selectedText(state.doc, { from, to })
  if (!selected || sendableSteps(state))
    return ElMessage.info('请在同一段内选中 1 到 1000 个文字，避开图片和换行')
  if (composing.value && text.value.trim() && !invalid.value)
    return ElMessage.info('请先发表或取消当前输入')
  parent.value = undefined
  quote.value = selected
  update({ composing: { from, to }, active: composingId })
  focus()
}
function cancel() {
  parent.value = undefined
  text.value = quote.value = mention.value = ''
  update({ composing: null, active: '' })
}
function reply(root: Entry) {
  if (composing.value && text.value.trim()) return ElMessage.info('请先发表或取消当前输入')
  cancel()
  parent.value = root
  update({ active: root.id })
  focus()
}
function close() {
  if (!busy.value && (!text.value.trim() || window.confirm('放弃尚未发表的内容？'))) emit('close')
}
async function publish() {
  const head = props.head,
    state = props.editor.state
  if (
    !head ||
    busy.value ||
    invalid.value ||
    !text.value.trim() ||
    !login() ||
    !writer.value ||
    getVersion(state) !== head.version ||
    sendableSteps(state)
  )
    return
  const range = commentsKey.getState(state)?.ranges.get(composingId)
  if (!parent.value && (!range || selectedText(state.doc, range) !== quote.value)) return
  busy.value = true
  try {
    const id = crypto.randomUUID()
    await request.post(url, {
      id,
      parent: parent.value?.id,
      text: text.value.trim(),
      mention: mention.value || null,
      selection: parent.value
        ? null
        : {
            from: range!.from,
            to: range!.to,
            version: head.version,
            hash: head.hash,
            quote: quote.value,
          },
    })
    if (disposed) return
    const thread = parent.value?.id || id
    cancel()
    filter.value = 'open'
    await reload()
    if (!disposed) {
      update({ active: thread })
      await nextTick()
      document.getElementById('thread-' + thread)?.scrollIntoView({ block: 'nearest' })
    }
  } catch (error: any) {
    ElMessage.error(error?.message || '发表失败，请稍后重试')
  } finally {
    busy.value = false
  }
}
async function resolve(root: Entry) {
  if (!props.head || busy.value || !login()) return
  busy.value = true
  try {
    await request.put(url + '/' + root.id, { resolved: !root.resolved })
    await reload()
  } catch (error: any) {
    ElMessage.error(error?.message || '更新失败，请稍后重试')
  } finally {
    busy.value = false
  }
}
function refresh() {
  if (!document.hidden) schedule()
}
watch(
  () => props.open,
  (open) => {
    if (!open) {
      cancel()
      filter.value = 'open'
      board.value = undefined
    } else if (writer.value && !active.value && !props.editor.state.selection.empty) compose()
    void reload()
  },
)
watch([active, board], ([id, data]) => {
  if (id && data && id !== composingId)
    void nextTick(() =>
      document.getElementById('thread-' + id)?.scrollIntoView({ block: 'nearest' }),
    )
})
onMounted(() => {
  update({ open: true })
  props.editor.view.dom.addEventListener('click', onHighlight)
  document.addEventListener('visibilitychange', refresh)
  if (props.open && writer.value && !props.editor.state.selection.empty) compose()
  void reload()
})
onBeforeUnmount(() => {
  disposed = true
  requests.cancel()
  window.clearTimeout(timer)
  document.removeEventListener('visibilitychange', refresh)
  if (!props.editor.isDestroyed) {
    props.editor.view.dom.removeEventListener('click', onHighlight)
    update({ open: false })
  }
})
defineExpose({ compose, close })
</script>
<style scoped>
.discussion {
  position: fixed;
  top: calc(var(--ej-header-height) + 18px);
  right: 20px;
  bottom: 20px;
  width: min(370px, calc(100vw - 40px));
  display: flex;
  flex-direction: column;
  background: var(--ej-surface);
  color: var(--ej-ink);
  border: 1px solid var(--ej-ink);
  border-radius: 22px;
  box-shadow: var(--ej-shadow);
  z-index: 50;
  overflow: hidden;
  font-size: 14px;
}
button,
textarea,
select {
  font: inherit;
  color: inherit;
}
button {
  border: 0;
  background: none;
  cursor: pointer;
  padding: 6px 8px;
  border-radius: 9px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
button:disabled {
  opacity: 0.55;
  cursor: default;
}
button:hover:not(:disabled) {
  background: var(--ej-accent-soft);
}
header,
nav,
footer,
.by,
.send,
.target,
small {
  display: flex;
  align-items: center;
  gap: 6px;
}
header {
  padding: 14px 14px 8px 20px;
  font-size: 17px;
}
.count {
  margin-right: auto;
  border-radius: 20px;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  padding: 2px 9px;
  font-size: 13px;
}
nav {
  padding: 5px 16px 13px;
  border-bottom: 1px solid var(--ej-line);
}
nav button {
  border-radius: 22px;
  padding: 6px 13px;
  border: 1px solid transparent;
}
nav button[aria-pressed='true'] {
  background: var(--ej-accent-soft);
  border-color: var(--ej-ink);
  font-weight: 600;
}
.threads {
  flex: 1;
  overflow: auto;
  padding: 16px;
  background: var(--ej-canvas);
  overscroll-behavior: contain;
}
.empty,
.bottom p {
  text-align: center;
  color: var(--ej-muted);
  margin: 12px auto;
}
section {
  border: 1px solid var(--ej-line);
  border-radius: 15px;
  padding: 14px;
  background: var(--ej-surface);
  margin-bottom: 12px;
  overflow-wrap: anywhere;
}
section.chosen {
  border-color: var(--ej-ink);
  box-shadow: var(--ej-shadow);
}
.quote {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 3;
  overflow: hidden;
  text-align: left;
  border-left: 3px solid var(--studio-lime);
  color: var(--ej-muted);
  border-radius: 0;
  padding: 0 9px;
  line-height: 1.65;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.entry {
  margin-top: 12px;
}
.entry + .entry {
  margin-left: 12px;
  border-top: 1px dashed var(--ej-line);
  padding-top: 10px;
}
.by,
footer,
.target,
.send {
  justify-content: space-between;
}
time,
small {
  font-size: 12px;
  color: var(--ej-muted);
}
.mention,
footer button {
  color: var(--ej-accent);
  font-weight: 600;
}
.text {
  white-space: pre-wrap;
  line-height: 1.65;
  margin-top: 4px;
}
footer {
  margin-top: 6px;
}
.bottom,
form {
  padding: 14px 16px;
  border-top: 1px solid var(--ej-line);
}
.primary {
  border: 1px solid var(--ej-ink);
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font-weight: 650;
  padding: 8px 14px;
  border-radius: 24px;
  justify-content: center;
}
.bottom button {
  width: 100%;
}
select {
  max-width: 57%;
  padding: 7px;
  border-radius: 10px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
}
textarea {
  resize: vertical;
  box-sizing: border-box;
  width: 100%;
  max-height: 24vh;
  padding: 10px;
  margin: 6px 0 10px;
  line-height: 1.6;
  border: 1px solid var(--ej-ink);
  border-radius: 12px;
  background: var(--ej-surface);
}
.target span {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.error,
form p {
  padding: 8px 12px;
  color: var(--ej-ink);
  background: var(--ej-accent-soft);
}
@media (max-width: 1100px) {
  .discussion {
    top: auto;
    max-height: 55dvh;
    right: 10px;
    bottom: 10px;
    width: min(370px, calc(100vw - 20px));
  }
}
</style>

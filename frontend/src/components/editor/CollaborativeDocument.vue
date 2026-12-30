<template>
  <main
    class="network"
    :class="{
      embedded,
      'article-editor-page': !embedded,
      standalone: preview,
      assisting: assistantOpen,
      discussing: commentsOpen,
    }"
    :style="{ '--assistant-width': width + 'px' }"
  >
    <header v-if="preview">
      <a href="./tiptap.html" class="logo">EasyJob</a><strong>协同试写</strong><ThemeModeControl />
    </header>
    <article ref="root">
      <Teleport :disabled="!embedded" :to="embedded ? '#article-actions' : 'body'">
        <div class="row" :class="{ 'collab-actions': embedded }">
          <output aria-live="polite" :data-version="confirmed?.version">{{ status }}</output>
          <div v-if="participants.length" class="online-members" role="group" aria-label="在线成员">
            <DraftPeerMenu
              v-for="group in peerGroups"
              :key="group.key"
              :peers="group.peers"
              :more="group.more"
              :can-manage="embedded && owner && !!confirmed"
              @locate="locatePeer"
              @manage="emit('manage', $event)"
            />
          </div>
          <button v-if="editor" @click="download()">
            {{ recovery ? '导出服务器版本' : '导出 HTML' }}
          </button>
          <button
            v-if="!preview && editor && state"
            class="comment-button"
            :title="commentsChanged ? '有新批注' : '查看文档批注'"
            :aria-expanded="commentsOpen"
            :disabled="!confirmed && !commentsOpen"
            @mousedown.prevent
            @click="toggleComments"
          >
            <MessageSquareText :size="16" />
            {{ !state.selection.empty && editor.isEditable ? '添加批注' : '批注' }}
            <span v-if="commentsChanged" aria-hidden="true"></span>
          </button>
          <slot name="actions" :confirmed="confirmed" :peers="participants" />
        </div>
      </Teleport>
      <slot name="members" />
      <div v-if="recovery" class="recovery" role="region" aria-label="恢复本地修改">
        <strong>发现未同步的修改</strong>
        <time>{{ new Date(recovery.savedAt).toLocaleString() }}</time>
        <p>
          {{ recovery.reason || '服务器版本未变' }}。下方显示服务器正文。
          {{
            recovery.reason
              ? '可导出本地副本，保留自己的修改。'
              : '确认恢复后，修改会同步给协作者。'
          }}
        </p>
        <details>
          <summary>预览本地正文</summary>
          <pre>{{ recovery.preview || '（正文为空）' }}</pre>
        </details>
        <button v-if="!recovery.reason" class="restore" @click="recovery.restore()">
          恢复并同步
        </button>
        <button @click="download(recovery.html())">导出本地副本</button>
        <button @click="discard">放弃本地修改</button>
      </div>
      <p v-if="storageError" role="alert">本页暂存异常，刷新或关闭前请先导出未同步的内容。</p>
      <div
        v-if="editor && state"
        v-show="editor.isEditable"
        class="tools toolbar"
        role="toolbar"
        aria-label="协作正文格式"
        @mousedown="($event.target as Element).closest('button') && $event.preventDefault()"
      >
        <button title="撤销" aria-label="撤销" @click="format('undo')"><Undo2 :size="17" /></button>
        <button title="重做" aria-label="重做" @click="format('redo')"><Redo2 :size="17" /></button>
        <template v-if="!editor.isActive('codeBlock')">
          <select
            aria-label="段落样式"
            :value="editor.getAttributes('heading').level || 0"
            @change="heading"
          >
            <option value="0">正文</option>
            <option v-for="n in 6" :key="n" :value="n">{{ n }} 级标题</option>
          </select>
          <div class="marks">
            <button
              v-for="item in formats"
              :key="item.name"
              :title="item.label"
              :aria-label="item.label"
              :aria-pressed="editor.isActive(item.name)"
              @click="format(item.command)"
            >
              <component :is="item.icon" :size="17" />
            </button>
          </div>
          <button
            title="链接"
            aria-label="链接"
            @click="link"
            :aria-pressed="editor.isActive('link')"
          >
            <Link :size="17" />
          </button>
          <button
            v-if="!preview"
            title="上传图片"
            aria-label="上传图片"
            @click="fileInput?.click()"
          >
            <Image :size="17" />
          </button>
          <button title="代码块" aria-label="代码块" @click="format('toggleCodeBlock')">
            <CodeXml :size="17" />
          </button>
        </template>
        <template v-else>
          <select
            aria-label="代码语言"
            :value="editor.getAttributes('codeBlock').language || ''"
            @change="language"
          >
            <option value="">纯文本</option>
            <option
              v-for="lang in [
                'java',
                'python',
                'typescript',
                'javascript',
                'sql',
                'html',
                'css',
                'go',
                'rust',
                'json',
                'bash',
                'xml',
              ]"
              :key="lang"
            >
              {{ lang }}
            </option>
          </select>
          <button @click="format('toggleCodeBlock')">转为正文</button>
        </template>
        <TiptapTableTools :editor="editor" :state="state" />
        <button
          v-if="owner"
          class="ask"
          :disabled="!confirmed"
          aria-controls="writing-ai-panel"
          :aria-expanded="assistantOpen"
          @click="ask"
        >
          ✦ 问 AI
        </button>
      </div>
      <input
        ref="fileInput"
        hidden
        type="file"
        accept="image/jpeg,image/png,image/gif,image/webp"
        @change="pickFile"
      />
      <EditorTableOfContents
        v-if="editor && state"
        :editor="changes"
        :root="root"
        :document-layout="!!embedded"
        :fullscreen="false"
      />
      <div class="body-wrap">
        <section ref="host" data-tiptap-body />
        <TiptapBlockHandle
          v-if="editor && editor.isEditable"
          :editor="editor"
          :can-quote="owner && !!confirmed"
          @quote="ask"
        />
      </div>
      <div
        v-if="menu && filtered.length"
        role="listbox"
        aria-label="插入块"
        class="slash"
        :style="menu.style"
        @mousedown.prevent
      >
        <button
          type="button"
          v-for="(cmd, i) in filtered"
          :key="cmd.key"
          role="option"
          :aria-selected="i === active"
          @click="execute(cmd.key)"
        >
          {{ cmd.label }}<small>/{{ cmd.key }}</small>
        </button>
      </div>
    </article>
    <p v-if="!embedded">
      {{
        preview ? '本地联调文档。' : '正文自动同步，作者结束协作后写回草稿。'
      }}临时副本仅保留在当前标签页，关闭前请先确认同步或导出。
    </p>
    <div
      v-if="shortcut"
      class="selection-actions"
      :style="{ left: shortcut.left, top: shortcut.top }"
      @mousedown.prevent
    >
      <button v-if="owner" type="button" @click="ask">✦ 引用给 AI</button>
      <button
        v-if="shortcut.comment"
        type="button"
        @click="toggleComments"
        aria-label="批注所选文字"
      >
        <MessageSquareText :size="16" /> 批注
      </button>
    </div>
    <DraftComments
      v-if="commentsReady && editor && state"
      :open="commentsOpen"
      @open="openComments"
      ref="comments"
      :editor="editor"
      :state="state"
      :session="session"
      :head="confirmed"
      :revision="commentRevision"
      @close="commentsOpen = false"
    />
    <WritingAssistant
      v-if="assistant && mountedPanel && owner"
      :open="assistantOpen"
      :fullscreen="false"
      v-model:width="width"
      :min-width="minimum"
      :max-width="maximum"
      selection-only
      :conversation-scope="'collab-' + session"
      :get-editor-context="assistant.read"
      :apply-edit="assistant.apply"
      :undo-edit="assistant.undo"
      @close="assistantOpen = false"
      @login-required="assistantOpen = false"
    >
      <template #selection>
        <section class="ai-context" aria-live="polite">
          <template v-if="selection?.conflict">
            <strong>选区已变化，请重新引用</strong>
            <p>原文 · {{ selection.before }}</p>
            <p>当前 · {{ selection.now || '已删除' }}</p>
          </template>
          <template v-else-if="selection">
            <strong>{{ confirmed ? '仅发送选中文字' : '等待作者端同步' }}</strong>
            <p>{{ selection.before }}</p>
          </template>
          <strong v-else>在正文中选择文字，再点「引用给 AI」</strong>
        </section>
      </template>
    </WritingAssistant>
  </main>
</template>
<script setup lang="ts">
import { isolateLines, toggleCodeBlockLines } from '@/editor/tiptap/lineFormat'
import { selectedText } from '@/collab/commentRange'
import {
  watch,
  ref,
  shallowRef,
  onMounted,
  onBeforeUnmount,
  computed,
  defineAsyncComponent,
} from 'vue'
import { ElMessage } from 'element-plus'
import { useWritingAssistantWidth } from '@/composables/useWritingAssistantWidth'
import { createCollabAssistant } from '../../collab/assistant'
import type { Editor } from '@tiptap/core'
import type { EditorState } from '@tiptap/pm/state'
import { sendableSteps } from 'prosemirror-collab'
import {
  Undo2,
  Redo2,
  Image,
  Link,
  CodeXml,
  MessageSquareText,
  Bold,
  Italic,
  Underline,
  List,
  ListOrdered,
  Quote,
} from '@lucide/vue'
import EditorTableOfContents from '../EditorTableOfContents.vue'
import { useEditorCommands } from './useEditorCommands'
import ThemeModeControl from '../ThemeModeControl.vue'
import TiptapBlockHandle from './TiptapBlockHandle.vue'
import TiptapTableTools from './TiptapTableTools.vue'
import { connectDraft, type Confirmed, type RecoveryNotice } from '../../collab/client'
import type { Peer } from '../../collab/presence'
import DraftPeerMenu from './DraftPeerMenu.vue'
const props = defineProps<{ session: string; preview?: boolean; embedded?: boolean }>()
const emit = defineEmits<{ panel: [width: number]; manage: [user: string] }>()
const confirmed = shallowRef<Confirmed | null>(null)
const recovery = shallowRef<RecoveryNotice | null>(null)
const storageError = ref(false)
const peers = shallowRef<Peer[]>([])
const participants = computed(() => [...new Map(peers.value.map((p) => [p.user, p])).values()])
const peerGroups = computed(() => {
  const list = participants.value
  const groups = list.slice(0, 5).map((peer) => ({ key: peer.user, peers: [peer], more: false }))
  if (list.length > 5) groups.push({ key: 'more', peers: list.slice(5), more: true })
  return groups
})
function locatePeer(user: string) {
  // Use the rendered presence decoration, never stale offsets or the local selection.
  const caret = host.value?.querySelector<HTMLElement>(
    `.peer-caret[data-user="${CSS.escape(user)}"]`,
  )
  if (!caret) return ElMessage.info('对方当前没有可定位的光标')
  caret.scrollIntoView({ block: 'center', inline: 'nearest' })
  caret.animate([{ boxShadow: '0 0 0 6px var(--peer)' }, { boxShadow: 'none' }], 800)
}
defineExpose({
  unsaved,
  focusStart: () => editor.value?.commands.focus('start'),
  confirmed: () => confirmed.value,
})
const host = ref<HTMLElement>(),
  editor = shallowRef<Editor>(),
  state = shallowRef<EditorState>()
const root = ref<HTMLElement>(),
  fileInput = ref<HTMLInputElement>()
const changes = {
  on(_name: 'change', listener: () => void) {
    editor.value?.on('update', listener)
  },
  off(_name: 'change', listener: () => void) {
    editor.value?.off('update', listener)
  },
}
const {
  menu,
  filtered,
  active,
  execute,
  link,
  pickFile,
  editorProps,
  trackCommands,
  resetCommands,
} = useEditorCommands(editor, state, root, fileInput, () => !props.preview)
const status = ref('正在连接…')
const DraftComments = defineAsyncComponent(() => import('./DraftComments.vue'))
const comments = ref<InstanceType<typeof DraftComments>>()
const commentsReady = ref(false),
  commentsOpen = ref(false),
  commentsChanged = ref(false),
  commentRevision = ref(0)
const shortcut = ref<{ left: string; top: string; comment: boolean }>()
function placeShortcut() {
  shortcut.value = undefined
  const e = editor.value
  if (
    props.preview ||
    !e?.isEditable ||
    !confirmed.value ||
    e.isDestroyed ||
    !e.view.hasFocus() ||
    e.view.composing ||
    e.state.selection.empty
  )
    return
  const { doc, selection } = e.state
  const comment = !!selectedText(doc, selection)
  if (
    !comment &&
    (!owner.value ||
      !selection.$from.sameParent(selection.$to) ||
      selection.to - selection.from > 12000 ||
      !doc.textBetween(selection.from, selection.to).trim())
  )
    return
  const start = e.view.coordsAtPos(selection.from)
  const end = e.view.coordsAtPos(selection.to)
  const toolbar = root.value?.querySelector('.tools')?.getBoundingClientRect()
  const header = Math.max(0, toolbar?.bottom ?? 68)
  if (end.bottom < header || start.top > window.innerHeight - 10) return
  const left = Math.abs(start.top - end.top) < 4 ? (start.left + end.left) / 2 : start.left
  const width = (owner.value ? 116 : 0) + (comment ? 82 : 0)
  shortcut.value = {
    comment,
    left: Math.max(8, Math.min(left - width / 2, window.innerWidth - width - 8)) + 'px',
    top:
      Math.min(window.innerHeight - 48, start.top > header + 48 ? start.top - 45 : end.bottom + 7) +
      'px',
  }
}
watch([() => state.value?.selection, () => !!confirmed.value, commentsOpen], placeShortcut, {
  flush: 'post',
})
function toggleComments() {
  shortcut.value = undefined
  if (commentsOpen.value) {
    if (editor.value?.isEditable && !editor.value.state.selection.empty) comments.value?.compose()
    else comments.value?.close()
    return
  }
  openComments()
}
function openComments() {
  assistantOpen.value = false
  commentsOpen.value = true
  commentsChanged.value = false
}
function discussion(event: 'changed' | 'locked') {
  if (event === 'locked') {
    commentsReady.value = commentsOpen.value = false
    return
  }
  commentRevision.value++
  if (!commentsOpen.value) commentsChanged.value = true
}
const WritingAssistant = defineAsyncComponent(() => import('../WritingAssistant.vue'))
const { width, minimum, maximum } = props.preview
  ? { width: ref(424), minimum: 360, maximum: 800 }
  : useWritingAssistantWidth()
const assistant = shallowRef<ReturnType<typeof createCollabAssistant>>()
const mountedPanel = ref(false),
  assistantOpen = ref(false),
  owner = ref(false)
watch([assistantOpen, commentsOpen, width], () =>
  emit('panel', assistantOpen.value ? width.value : commentsOpen.value ? 390 : 0),
)
const selection = computed(() => {
  const doc = state.value?.doc,
    a = assistant.value?.anchor()
  if (!doc || !a) return null
  return {
    conflict: a.conflict,
    before: a.original.content.firstChild!.text,
    now: doc.textBetween(a.from, a.to, '\n'),
  }
})
function ask() {
  if (!owner.value || !assistant.value) return
  if (commentsOpen.value) {
    comments.value?.close()
    if (commentsOpen.value) return
  }
  if (!editor.value?.state.selection.empty || !selection.value) {
    const problem = assistant.value.select()
    if (problem) {
      ElMessage.info(problem)
      return
    }
  }
  shortcut.value = undefined
  mountedPanel.value = assistantOpen.value = true
}
let disconnect: () => void
const formats = [
  { name: 'bold', label: '加粗', icon: Bold, command: 'toggleBold' },
  { name: 'italic', label: '斜体', icon: Italic, command: 'toggleItalic' },
  { name: 'underline', label: '下划线', icon: Underline, command: 'toggleUnderline' },
  { name: 'bulletList', label: '无序列表', icon: List, command: 'toggleBulletList' },
  { name: 'orderedList', label: '有序列表', icon: ListOrdered, command: 'toggleOrderedList' },
  { name: 'blockquote', label: '引用', icon: Quote, command: 'toggleBlockquote' },
] as const
function format(
  command: (typeof formats)[number]['command'] | 'undo' | 'redo' | 'toggleCodeBlock',
) {
  const e = editor.value
  if (!e?.isEditable || e.view.composing) return
  const chain = e.chain().focus()
  if (command === 'toggleCodeBlock') {
    chain.command(isolateLines).command(toggleCodeBlockLines).run()
    return
  }
  if (['toggleOrderedList', 'toggleBulletList', 'toggleBlockquote'].includes(command))
    chain.command(isolateLines)
  chain[command]().run()
}
function heading(event: Event) {
  const e = editor.value
  if (!e?.isEditable || e.view.composing) return
  const select = event.target as HTMLSelectElement
  const level = Number(select.value) as 0 | 1 | 2 | 3 | 4 | 5 | 6
  const chain = e.chain().focus().command(isolateLines)
  if (level) chain.setHeading({ level }).run()
  else chain.setParagraph().run()
  select.value = String(e.getAttributes('heading').level || 0)
}
function language(event: Event) {
  const e = editor.value
  if (!e?.isEditable || e.view.composing || !e.isActive('codeBlock')) return
  const { $head } = e.state.selection
  if ($head.parent.type.name !== 'codeBlock') return
  const value = (event.target as HTMLSelectElement).value || null
  e.view.dispatch(e.state.tr.setNodeAttribute($head.before(), 'language', value))
  e.view.focus()
}
function unsaved() {
  return !!recovery.value || (!!editor.value && !!sendableSteps(editor.value.state))
}
function guard(event: BeforeUnloadEvent) {
  if (unsaved()) {
    event.preventDefault()
    event.returnValue = true
  }
}
onMounted(() => {
  window.addEventListener('beforeunload', guard)
  window.addEventListener('resize', placeShortcut)
  window.addEventListener('scroll', placeShortcut, true)
  disconnect = connectDraft(
    host.value!,
    props.session,
    (text) => (status.value = text),
    (e) => {
      editor.value = e
      if (!props.preview)
        assistant.value = createCollabAssistant(props.session, e, () => confirmed.value)
      state.value = e.state
      e.setOptions({ editorProps: { ...e.options.editorProps, ...editorProps } })
      e.on('focus', placeShortcut)
      e.on('blur', () => {
        shortcut.value = undefined
        menu.value = undefined
      })
      e.on('transaction', ({ transaction }) => {
        state.value = e.state
        if (e.isEditable) trackCommands(transaction)
        else resetCommands()
      })
    },
    (head) => {
      confirmed.value = head
      if (head) {
        commentsReady.value = !props.preview
        owner.value =
          !props.preview && head.role === 'OWNER' && head.user === localStorage.getItem('userId')
        if (!owner.value) mountedPanel.value = assistantOpen.value = false
      }
    },
    (list) => (peers.value = list),
    (notice) => (recovery.value = notice),
    (failed) => (storageError.value = failed),
    props.preview ? undefined : discussion,
  )
})
onBeforeUnmount(() => {
  resetCommands()
  window.removeEventListener('beforeunload', guard)
  window.removeEventListener('resize', placeShortcut)
  window.removeEventListener('scroll', placeShortcut, true)
  disconnect?.()
})
function discard() {
  if (window.confirm('放弃未同步的本地修改？服务器正文不会改变。')) recovery.value?.discard()
}
function download(copy?: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(
    new Blob(['<!doctype html><meta charset="utf-8">', copy ?? editor.value!.getHTML()], {
      type: 'text/html',
    }),
  )
  link.download = copy ? 'EasyJob-本地副本.html' : 'EasyJob-协同试写.html'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 500)
}
</script>
<style scoped src="./slash.css"></style>
<style scoped>
.network:not(.standalone) {
  padding-top: calc(var(--ej-header-height) + 16px);
}
@media (min-width: 1200px) {
  .network.assisting {
    padding-right: calc(var(--assistant-width) + 32px);
  }
}
.network .tools > button.ask:not([aria-label]) {
  margin-left: auto;
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
@media (min-width: 1101px) {
  .network.discussing {
    padding-right: 410px;
  }
}
.selection-actions {
  position: fixed;
  z-index: 45;
  display: inline-flex;
  align-items: center;
  border-radius: 24px;
  border: 1px solid var(--ej-ink);
  background: var(--studio-lime);
  box-shadow: var(--ej-shadow);
  color: var(--ej-on-color);
  overflow: hidden;
}
.selection-actions button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: transparent;
  color: inherit;
  border: 0;
  padding: 8px 12px;
  font: 600 14px var(--ej-font);
  white-space: nowrap;
  cursor: pointer;
}
.selection-actions button + button {
  border-left: 1px solid currentColor;
}
.selection-actions button:hover {
  background: #0001;
}
.network .row .comment-button {
  margin-left: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.comment-button span {
  height: 8px;
  width: 8px;
  border-radius: 50%;
  background: var(--ej-accent);
}
.network :deep(.draft-quote) {
  cursor: pointer;
  text-decoration: underline solid var(--ej-accent) 2px;
  text-underline-offset: 4px;
  text-decoration-skip-ink: none;
}
.network :deep(.draft-quote:hover) {
  background: var(--ej-accent-soft);
}
.network :deep(.draft-quote.selected) {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.network :deep(.collab-ai-selection) {
  background: var(--ej-accent-soft);
  box-shadow: inset 0 -2px var(--studio-lime);
}
.ai-context {
  font-size: 12px;
  padding: 10px 16px;
  border-block: 1px solid var(--ej-line);
  background: var(--ej-sidebar);
  max-height: 24vh;
  flex-shrink: 0;
  overflow: auto;
}
.ai-context p {
  margin: 4px 0 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.recovery {
  margin-top: 14px;
  padding: 16px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-ink);
  border-radius: 16px;
  font-size: 14px;
}
.recovery time {
  margin-left: 10px;
  color: var(--ej-muted);
}
.recovery p {
  line-height: 1.65;
  margin: 6px 0;
}
.recovery summary {
  cursor: pointer;
  padding: 4px 0;
}
.recovery pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  overflow: auto;
  max-height: 12rem;
  padding: 12px;
  background: var(--ej-surface);
  border-radius: 8px;
  font: inherit;
  line-height: 1.7;
}
.recovery button {
  margin: 6px 8px 0 0;
  padding: 7px 14px;
  border: 1px solid var(--ej-ink);
  background: var(--ej-surface);
  color: var(--ej-ink);
  cursor: pointer;
  border-radius: 20px;
}
.recovery .restore {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font-weight: 600;
}
.online-members {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.network :deep(.peer-caret) {
  position: relative;
  border-left: 2px solid var(--peer);
  pointer-events: none;
  margin-left: -1px;
  margin-right: -1px;
}
.network :deep(.peer-caret::before) {
  position: absolute;
  content: attr(data-name);
  bottom: 100%;
  left: -2px;
  color: white;
  background: var(--peer);
  font: 600 11px/1.6 var(--ej-font);
  padding: 0 5px;
  border-radius: 5px 5px 5px 0;
  max-width: 120px;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}

.network {
  min-height: 100vh;
  padding: 12px clamp(10px, 4vw, 48px);
  box-sizing: border-box;
}
.network header,
.row,
.tools {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.network .logo {
  text-decoration: none;
}
.network .theme-mode,
.row > button {
  margin-left: auto;
}
.network header,
.network article {
  padding: 14px 24px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 40px;
  box-shadow: var(--ej-shadow);
}
.network article {
  max-width: 900px;
  margin: 32px auto 0;
  border-color: var(--ej-ink);
  border-radius: 22px;
}
.network output {
  font-size: 14px;
  font-weight: 650;
}
.network .tools {
  position: relative;
  gap: 8px;
  padding: 10px 0;
  border-block: 1px solid var(--ej-line);
  margin-top: 12px;
}
.body-wrap {
  position: relative;
  padding: 8px 0 0 52px;
}
.marks {
  display: flex;
  gap: 2px;
  flex-wrap: wrap;
}
.marks button {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  cursor: pointer;
  color: var(--ej-ink);
  border: 1px solid transparent;
  background: transparent;
  border-radius: 9px;
}
.marks button:hover {
  background: var(--ej-canvas);
}
.marks button[aria-pressed='true'] {
  border-color: var(--ej-ink);
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
@media (max-width: 767px) {
  .network article {
    padding: 12px;
  }
  .body-wrap {
    padding-left: 35px;
  }
}
.network select,
.network .row > button,
.network .tools > button:not([aria-label]) {
  cursor: pointer;
  border: 1px solid var(--ej-ink);
  border-radius: 20px;
  background: var(--ej-canvas);
  color: inherit;
  padding: 7px 14px;
}
.network .row > button {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.network :deep(.ProseMirror) {
  outline: none;
  min-height: 55vh;
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.network > p {
  text-align: center;
  color: var(--ej-muted);
  font-size: 13px;
}
.network :deep(.tableWrapper) {
  overflow: auto;
}
.network :deep(table) {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
}
.network :deep(:is(td, th)) {
  border: 1px solid var(--ej-line);
  padding: 8px;
}
.network :deep(:is(td, th) p) {
  margin: 0;
}
.network :deep(th) {
  background: var(--ej-sidebar);
}
.network :deep(.ProseMirror pre) {
  margin: 14px 0;
  padding: 16px 18px;
  border-radius: 8px;
  border: 1px solid rgba(24, 25, 28, 0.08);
  background: var(--code-bg, #17171a);
  color: var(--code-text, #e8e4da);
  font-family: var(--code-font, "JetBrains Mono", "Fira Code", Consolas, Monaco, monospace);
  font-size: 13.5px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-x: auto;
}
.network :deep(.ProseMirror pre code) {
  background: transparent;
  color: inherit;
  padding: 0;
  border-radius: 0;
  font-family: inherit;
  font-size: inherit;
}
.network :deep(.ProseMirror :not(pre) > code) {
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--ej-soft);
  color: var(--ej-ink);
  font-family: var(--code-font, "JetBrains Mono", "Fira Code", Consolas, Monaco, monospace);
  font-size: 0.88em;
}
.network :deep(.ProseMirror blockquote) {
  border-left: 3px solid var(--ej-line);
  margin: 12px 0;
  padding: 10px 16px;
  background: var(--ej-sidebar);
  color: var(--ej-body);
  border-radius: 0 6px 6px 0;
}
.network :deep(.selectedCell) {
  background: var(--ej-accent-soft);
}

.network.embedded {
  min-height: 0;
  padding: 0;
}
.network.embedded article {
  padding: 0;
  margin: 0;
  max-width: none;
  border: 0;
  border-radius: 0;
  box-shadow: none;
}
.embedded .body-wrap {
  padding: 24px 52px 80px;
}
.embedded .tools {
  position: sticky;
  top: var(--document-toolbar-top);
  z-index: 30;
  background: var(--ej-surface);
  padding: 8px 20px 8px 42px;
  margin-top: 0;
  gap: 6px;
}
.embedded .tools > button[aria-label] {
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  color: var(--ej-ink);
  border: 0;
  border-radius: 8px;
  background: none;
  cursor: pointer;
}
.embedded .tools > button[aria-label]:hover {
  background: var(--ej-canvas);
}
.embedded :deep(.ProseMirror p) {
  margin-bottom: 8px;
  line-height: 1.8;
}
.collab-actions {
  flex: 1;
  gap: 9px;
  color: var(--ej-ink);
  min-width: 0;
}
.collab-actions output {
  font-size: 13px;
  color: var(--ej-muted);
  overflow-wrap: anywhere;
}
.collab-actions > button {
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: none;
  color: var(--ej-ink);
  border: 1px solid var(--ej-line);
  padding: 8px 13px;
  border-radius: 22px;
  font: inherit;
  font-size: 13px;
}
.collab-actions > button ~ button {
  margin-left: 0;
}
.collab-actions .comment-button[aria-expanded='true'] {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
@media (max-width: 767px) {
  .embedded .body-wrap {
    padding: 12px 14px 50px 35px;
  }
  .embedded .tools {
    padding: 6px;
    gap: 3px;
  }
  .collab-actions {
    gap: 5px;
  }
  .collab-actions output {
    flex-basis: 100%;
  }
  .collab-actions > button {
    padding: 6px 9px;
    font-size: 12px;
  }
}
</style>

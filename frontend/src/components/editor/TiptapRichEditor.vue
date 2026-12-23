<template>
  <Teleport to="body" :disabled="!fullscreen">
    <section
      ref="root"
      class="article-rich-editor tiptap-editor"
      :class="{ fullscreen, split: sidePanelOpen, paper, viewing: readOnly }"
      :style="{ '--writing-ai-width': (sidePanelWidth || 424) + 'px' }"
      :role="fullscreen ? 'dialog' : undefined"
      :aria-modal="fullscreen || undefined"
      :aria-label="fullscreen ? '全屏编辑正文' : undefined"
    >
      <header v-if="fullscreen">
        <strong>专注写作</strong><slot name="fullscreen-actions" /><button
          type="button"
          @click="toggleFullscreen"
        >
          退出全屏
        </button>
      </header>
      <div
        v-show="!readOnly && (fullTools || inTable)"
        class="toolbar"
        role="toolbar"
        aria-label="正文格式"
        @mousedown="keepSelection"
      >
        <template v-if="fullTools">
          <select aria-label="段落样式" :value="heading" @change="setHeading">
            <option value="0">正文</option>
            <option v-for="n in 6" :key="n" :value="n">{{ n }} 级标题</option>
          </select>
          <button
            v-for="item in visibleTools"
            :key="item.label"
            type="button"
            :title="item.label"
            :aria-label="item.label"
            :aria-pressed="item.mark ? marks.includes(item.mark) : undefined"
            @click="item.action()"
          >
            <component v-if="item.icon" :is="item.icon" aria-hidden="true" /><span
              v-else
              :class="item.mark"
              >{{ item.text }}</span
            >
          </button>
          <button v-if="aiReference && selected" type="button" class="quote" @click="quote">
            引用给 AI
          </button>
          <button
            v-if="!fullscreen"
            aria-label="全屏写作"
            title="全屏写作"
            type="button"
            @click="toggleFullscreen"
          >
            <FullScreen />
          </button>
        </template>
        <TiptapTableTools
          v-if="editor && tableState && !readOnly"
          :editor="editor"
          :state="tableState"
        />
        <input
          ref="fileInput"
          hidden
          type="file"
          accept="image/jpeg,image/png,image/gif,image/webp"
          @change="pickFile"
        />
      </div>
      <EditorTableOfContents
        v-if="editor && (!paper || showOutline || fullscreen)"
        :editor="changes"
        :root="root"
        :document-layout="layout === 'document'"
        :fullscreen="fullscreen"
        :side-panel-open="sidePanelOpen"
      />
      <div data-tiptap-scroll class="scroll" :style="{ minHeight: height }">
        <div class="body-wrap">
          <div ref="host" />
          <TiptapBlockHandle
            v-if="editor && !readOnly"
            :editor="editor"
            :can-quote="aiReference"
            :initial-menu="initialMenu"
            @quote="(text) => emit('quoteSelection', text)"
          />
        </div>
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
      <slot name="side-panel" />
    </section>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  FullScreen,
  Picture,
  Link,
  RefreshLeft,
  RefreshRight,
  List,
  Sort,
  ChatLineSquare,
} from '@element-plus/icons-vue'
import { Editor, Extension } from '@tiptap/core'
import { EditorState, type Transaction } from '@tiptap/pm/state'
import { closeHistory } from '@tiptap/pm/history'
import { extensions, articleImage } from '@/editor/tiptap/schema'
import { importDraft } from '@/editor/tiptap/importGuard'
import { referencePlugin, createAssistantBridge } from '@/editor/tiptap/assistant'
import { isInTable } from '@tiptap/pm/tables'
import { activeCell, insertArticleTable } from '@/editor/tiptap/table'
import TiptapTableTools from './TiptapTableTools.vue'
import TiptapBlockHandle from './TiptapBlockHandle.vue'
import EditorTableOfContents from '../EditorTableOfContents.vue'
import { safeHtml } from '@/utils/safeHtml'
import { uploadFile } from '@/utils/upload'

const props = withDefaults(
  defineProps<{
    modelValue: string
    layout?: 'document' | 'contained'
    height?: string
    sidePanelOpen?: boolean
    sidePanelWidth?: number
    paper?: boolean
    readOnly?: boolean
    showOutline?: boolean
    initialMenu?: boolean
    showTools?: boolean
    allowUpload?: boolean
    aiReference?: boolean
  }>(),
  { allowUpload: true },
)
const emit = defineEmits<{
  'update:modelValue': [html: string]
  ready: [html: string]
  fullscreenChange: [value: boolean]
  quoteSelection: [text: string]
  unsupported: []
}>()
const root = ref<HTMLElement>(),
  host = ref<HTMLElement>(),
  fileInput = ref<HTMLInputElement>()
const editor = shallowRef<Editor>()
const fullscreen = ref(false),
  selected = ref(false),
  heading = ref(0),
  marks = ref<string[]>([])
const tableState = shallowRef<EditorState>()
const inTable = computed(() => !!tableState.value && isInTable(tableState.value))
const fullTools = computed(
  () => !props.paper || selected.value || fullscreen.value || props.showTools,
)
let value = props.modelValue,
  epoch = 0
const current = () => editor.value!
const changes = {
  on(_name: 'change', listener: () => void) {
    current().on('update', listener)
  },
  off(_name: 'change', listener: () => void) {
    editor.value?.off('update', listener)
  },
}
const bridge = createAssistantBridge(current, () => value)
const {
  readDocument,
  applyProposal,
  undoProposal,
  captureSnapshot,
  clearSnapshots,
  releaseSnapshot,
  markReference,
  syncReferenceMarkers,
} = bridge
function resetHistory() {
  if (editor.value) resetHistoryFor(editor.value.state.doc)
}
function resetHistoryFor(doc: Editor['state']['doc']) {
  epoch++
  pending.clear()
  clearSnapshots()
  const e = editor.value
  if (!e) return
  const { plugins } = e.state
  e.view.updateState(EditorState.create({ doc, plugins }))
  updateToolbar()
}
defineExpose({
  readDocument,
  applyProposal,
  undoProposal,
  captureSnapshot,
  clearSnapshots,
  releaseSnapshot,
  markReference,
  syncReferenceMarkers,
  resetHistory,
  findText(term: string) {
    const e = current()
    const hits: number[] = []
    e.state.doc.descendants((node, pos) => {
      if (!node.isText) return
      let at = node.text!.indexOf(term)
      while (at >= 0 && term) {
        hits.push(pos + at)
        at = node.text!.indexOf(term, at + term.length)
      }
    })
    if (!hits.length) return false
    const from = hits.find((p) => p >= e.state.selection.to) ?? hits[0]
    e.chain()
      .setTextSelection({ from, to: from + term.length })
      .scrollIntoView()
      .run()
    e.view.focus()
    return true
  },
  toggleFullscreen,
  addParagraph: () => {
    const e = current()
    if (e.isEditable)
      e.chain()
        .focus()
        .insertContentAt(e.state.doc.content.size, { type: 'paragraph' })
        .focus('end')
        .run()
  },
  focusStart: () => editor.value?.commands.focus('start'),
})
const commands = [
  { key: 'h1', label: '一级标题' },
  { key: 'h2', label: '二级标题' },
  { key: 'h3', label: '三级标题' },
  { key: 'ul', label: '无序列表' },
  { key: 'ol', label: '有序列表' },
  { key: 'quote', label: '引用' },
  { key: 'code', label: '代码块' },
  { key: 'hr', label: '分割线' },
  { key: 'table', label: '表格 · 3 × 3' },
  { key: 'image', label: '插入图片' },
]
const active = ref(0)
const menu = ref<{
  query: string
  from: number
  to: number
  style: { left: string; top: string }
}>()
const filtered = computed(() =>
  commands
    .filter((item) => item.key !== 'table' || tableState.value?.selection.$from.depth === 1)
    .filter((item) => props.allowUpload !== false || item.key !== 'image')
    .filter(
      (c) => c.key.startsWith(menu.value?.query || '') || c.label.includes(menu.value?.query || ''),
    ),
)
function refreshSlash() {
  const e = editor.value
  if (!e || e.isDestroyed || !e.isEditable || e.view.composing || !e.isFocused) return
  const { empty, $from } = e.state.selection
  const text = $from.parent.textContent
  if (
    !empty ||
    $from.parent.type.name !== 'paragraph' ||
    $from.parentOffset !== text.length ||
    !/^\/[^\s/]{0,12}$/.test(text)
  ) {
    menu.value = undefined
    return
  }
  const box = e.view.coordsAtPos($from.pos)
  if (menu.value?.query !== text.slice(1)) active.value = 0
  menu.value = {
    query: text.slice(1),
    from: $from.start(),
    to: $from.pos,
    style: {
      left: Math.max(8, Math.min(innerWidth - 226, box.left)) + 'px',
      top: Math.max(8, Math.min(innerHeight - 284, box.bottom + 6)) + 'px',
    },
  }
}
function execute(key: string) {
  const e = current()
  const range = menu.value
  menu.value = undefined
  if (!range || e.state.doc.textBetween(range.from, range.to) !== '/' + range.query) return
  if (key === 'table') {
    const { empty, $from } = e.state.selection
    if (empty && $from.depth === 1 && $from.start() === range.from && $from.end() === range.to)
      insertArticleTable(e, 3, 3, true)
    return
  }
  const chain = e
    .chain()
    .focus()
    .command(({ tr }) => {
      closeHistory(tr)
      return true
    })
    .deleteRange({ from: range.from, to: range.to })
  if (key.startsWith('h') && key !== 'hr') chain.setHeading({ level: Number(key[1]) as 1 | 2 | 3 })
  if (key === 'ul') chain.toggleBulletList()
  if (key === 'ol') chain.toggleOrderedList()
  if (key === 'quote') chain.toggleBlockquote()
  if (key === 'code') chain.toggleCodeBlock()
  if (key === 'hr') chain.setHorizontalRule()
  chain.run()
  e.view.dispatch(closeHistory(e.state.tr))
  if (key === 'image' && props.allowUpload !== false) fileInput.value?.click()
}
function slashKeys(ev: KeyboardEvent) {
  if (!menu.value || ev.isComposing || ev.keyCode === 229) return false
  const items = filtered.value
  if (ev.key === 'Escape') {
    menu.value = undefined
    ev.stopPropagation()
    return true
  }
  if (!items.length) return false
  if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
    active.value = (active.value + (ev.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
    nextTick(() =>
      root.value
        ?.querySelector('.slash [aria-selected=true]')
        ?.scrollIntoView({ block: 'nearest' }),
    )
    return true
  }
  if (ev.key === 'Enter') {
    execute(items[active.value].key)
    return true
  }
  return false
}
function setHeading(event: Event) {
  const level = Number((event.target as HTMLSelectElement).value) as 0 | 1 | 2 | 3 | 4 | 5 | 6
  const chain = current().chain().focus()
  if (level) chain.setHeading({ level }).run()
  else chain.setParagraph().run()
}
function keepSelection(ev: MouseEvent) {
  if ((ev.target as Element).closest('button')) ev.preventDefault()
}
function quote() {
  const text = readDocument().selection
  if (text.length > 12000) return ElMessage.info('请将选区缩小到 12000 字以内')
  if (text) emit('quoteSelection', text)
}
async function link() {
  const e = current(),
    id = epoch
  const initial = e.state.doc
  try {
    const { value: url } = await ElMessageBox.prompt('输入链接地址，留空可取消链接', '编辑链接', {
      inputValue: e.getAttributes('link').href ?? '',
      inputPattern: /^(?:https?:\/\/\S+|mailto:\S+|\/(?!\/)\S*)?$/i,
      inputErrorMessage: '请使用网站地址、邮件地址或站内路径',
    })
    if (e.isDestroyed || id !== epoch || initial !== e.state.doc) return
    const chain = e.chain().focus().extendMarkRange('link')
    if (url) chain.setLink({ href: url }).run()
    else chain.unsetLink().run()
  } catch {
    /* Cancelled dialog */
  }
}
const tools = [
  {
    label: '加粗',
    mark: 'bold',
    text: 'B',
    action: () => current().chain().focus().toggleBold().run(),
  },
  {
    label: '斜体',
    mark: 'italic',
    text: 'I',
    action: () => current().chain().focus().toggleItalic().run(),
  },
  {
    label: '下划线',
    mark: 'underline',
    text: 'U',
    action: () => current().chain().focus().toggleUnderline().run(),
  },
  { label: '链接', mark: 'link', icon: Link, action: link },
  {
    label: '无序列表',
    mark: 'bulletList',
    icon: List,
    action: () => current().chain().focus().toggleBulletList().run(),
  },
  {
    label: '有序列表',
    mark: 'orderedList',
    icon: Sort,
    action: () => current().chain().focus().toggleOrderedList().run(),
  },
  {
    label: '引用',
    mark: 'blockquote',
    icon: ChatLineSquare,
    action: () => current().chain().focus().toggleBlockquote().run(),
  },
  {
    label: '代码块',
    mark: 'codeBlock',
    text: '</>',
    action: () => current().chain().focus().toggleCodeBlock().run(),
  },
  { label: '上传图片', icon: Picture, action: () => fileInput.value?.click() },
  { label: '撤销', icon: RefreshLeft, action: () => current().chain().focus().undo().run() },
  { label: '重做', icon: RefreshRight, action: () => current().chain().focus().redo().run() },
]
const visibleTools = computed(() =>
  tools.filter((item) => item.icon !== Picture || props.allowUpload !== false),
)
function updateToolbar() {
  const e = current()
  tableState.value = e.state
  selected.value =
    !e.state.selection.empty &&
    !!e.state.selection.$from.sameParent(e.state.selection.$to) &&
    !!e.state.doc.textBetween(e.state.selection.from, e.state.selection.to).trim()
  heading.value = e.getAttributes('heading').level ?? 0
  marks.value = tools.flatMap((item) => (item.mark && e.isActive(item.mark) ? [item.mark] : []))
}
const pending = new Map<symbol, number>()
async function upload(file: File, pos: number) {
  if (props.allowUpload === false) return ElMessage.info('请在登录后的写文章页上传图片')
  if (!/^image\/(png|jpeg|gif|webp)$/i.test(file.type) || file.size > 15 * 1024 * 1024)
    return ElMessage.warning('请选择不超过 15 MB 的 PNG、JPEG、GIF 或 WebP 图片')
  const id = Symbol(),
    e = current()
  pending.set(id, pos)
  try {
    const result = await uploadFile({ file, url: '/file/upload-article-image' })
    const at = pending.get(id)
    if (at === undefined || e.isDestroyed || !e.isEditable || root.value?.closest('[inert]')) return
    const src = result.data?.url
    if (result.code !== 200 || !articleImage(src)) throw Error('图片上传失败或返回地址不受支持')
    if (
      !e.commands.insertContentAt(
        at,
        { type: 'image', attrs: { src, alt: file.name } },
        { updateSelection: false },
      )
    )
      throw Error('无法在这里插入图片')
  } catch (error) {
    if (pending.has(id)) ElMessage.error(error instanceof Error ? error.message : '图片上传失败')
  } finally {
    pending.delete(id)
  }
}
function pickFile() {
  const input = fileInput.value!,
    file = input.files?.[0]
  input.value = ''
  if (file) void upload(file, current().state.selection.from)
}
function changed(tr: Transaction) {
  bridge.changed(tr)
  for (const [id, pos] of pending) {
    const mapped = tr.mapping.mapResult(pos)
    if (mapped.deleted) pending.delete(id)
    else pending.set(id, mapped.pos)
  }
  updateToolbar()
  if (tr.docChanged || tr.selectionSet) nextTick(refreshSlash)
}
function load(html: string) {
  value = html
  let doc
  try {
    doc = importDraft(html)
  } catch {
    doc = null
  }
  if (!doc) {
    emit('unsupported')
    return false
  }
  const e = current()
  resetHistoryFor(e.schema.nodeFromJSON(doc.toJSON()))
  e.emit('update', { editor: e, transaction: e.state.tr, appendedTransactions: [] })
  return true
}
watch(
  () => props.modelValue,
  (html) => {
    if (editor.value && html !== value) load(html)
  },
)
watch(
  () => props.readOnly,
  (flag) => {
    editor.value?.setEditable(!flag, false)
    menu.value = undefined
  },
)
let releaseScreen: (() => void) | undefined
function toggleFullscreen() {
  fullscreen.value = !fullscreen.value
  emit('fullscreenChange', fullscreen.value)
  if (!fullscreen.value) releaseScreen?.()
  nextTick(() => {
    if (!editor.value || editor.value.isDestroyed) return
    if (fullscreen.value && !releaseScreen) {
      const app = document.getElementById('app')
      const previous = app?.inert
      if (app) app.inert = true
      const overflow = document.body.style.overflow
      document.body.style.overflow = 'hidden'
      document.addEventListener('keydown', escape, true)
      releaseScreen = () => {
        document.removeEventListener('keydown', escape, true)
        document.body.style.overflow = overflow
        if (app) app.inert = !!previous
        releaseScreen = undefined
      }
    }
    editor.value.view.focus()
  })
}
function escape(ev: KeyboardEvent) {
  if (
    ev.key !== 'Escape' ||
    ev.isComposing ||
    ev.defaultPrevented ||
    menu.value ||
    props.sidePanelOpen ||
    document.querySelector('.doc-menu')
  )
    return
  if (ev.target instanceof Element && ev.target.closest('.el-overlay,select')) return
  ev.preventDefault()
  ev.stopPropagation()
  toggleFullscreen()
}
onMounted(() => {
  editor.value = new Editor({
    element: host.value!,
    editable: !props.readOnly,
    extensions: [
      ...extensions(),
      Extension.create({
        name: 'referenceMarkers',
        addProseMirrorPlugins: () => [referencePlugin()],
      }),
    ],
    editorProps: {
      attributes: {
        'data-tiptap-body': '',
        'aria-label': '文章正文',
        role: 'textbox',
        'aria-multiline': 'true',
      },
      decorations: activeCell,
      handleKeyDown: (_, ev) => slashKeys(ev),
      transformPastedHTML: (html) => safeHtml(html),
      handlePaste: (view, ev) => {
        const f = ev.clipboardData?.files[0]
        if (!f) return false
        void upload(f, view.state.selection.from)
        return true
      },
      handleDrop: (view, ev, _slice, moved) => {
        const file = ev.dataTransfer?.files[0]
        if (!file || moved) return false
        void upload(
          file,
          view.posAtCoords({ left: ev.clientX, top: ev.clientY })?.pos ?? view.state.selection.from,
        )
        return true
      },
      handleDOMEvents: {
        compositionstart: () => {
          menu.value = undefined
          return false
        },
        compositionend: () => {
          requestAnimationFrame(refreshSlash)
          return false
        },
      },
    },
    onBlur: () => {
      menu.value = undefined
    },
    onTransaction: ({ transaction }) => {
      if (editor.value) changed(transaction)
    },
    onUpdate: ({ editor: e, transaction }) => {
      if (!transaction.docChanged) return
      value = safeHtml(e.getHTML())
      emit('update:modelValue', value)
    },
  })
  if (load(props.modelValue)) emit('ready', value)
})
onBeforeUnmount(() => {
  epoch++
  pending.clear()
  if (fullscreen.value) {
    releaseScreen?.()
    emit('fullscreenChange', false)
  }
  editor.value?.destroy()
})
</script>
<style scoped>
.tiptap-editor {
  position: relative;
  min-width: 0;
  color: var(--ej-ink);
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 14px;
}
.toolbar,
header {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  padding: 8px 12px;
  border-bottom: 1px solid var(--ej-line);
  background: var(--ej-surface);
  border-radius: 14px 14px 0 0;
}
.toolbar {
  position: sticky;
  top: var(--document-toolbar-top, 134px);
  z-index: 25;
}
header {
  justify-content: space-between;
}
button,
select {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 34px;
  min-height: 34px;
  padding: 5px 8px;
  border-radius: 8px;
  color: inherit;
  cursor: pointer;
  background: transparent;
  border: 0;
  font: inherit;
  font-size: 14px;
}
select {
  border: 1px solid var(--ej-line);
  margin-right: 6px;
  background: var(--ej-surface);
}
button:hover,
[aria-pressed='true'],
.quote,
[aria-selected='true'] {
  background: var(--studio-lime, #cbff46);
  color: var(--ej-on-color, #111);
}
button:focus-visible {
  outline: 2px solid var(--ej-accent);
}
svg {
  width: 18px;
  height: 18px;
}
.bold {
  font-weight: 900;
}
.italic {
  font-family: serif;
  font-style: italic;
  font-weight: 700;
}
.underline {
  text-decoration: underline;
}
.body-wrap {
  position: relative;
}
.scroll {
  min-height: 60vh;
}
:deep(.ProseMirror) {
  padding: 24px 38px 96px 52px;
  overflow-wrap: anywhere;
  line-height: 1.85;
  font-size: 16px;
  min-height: 60vh;
  outline: none;
  scroll-margin-top: 220px;
}
:deep(.ProseMirror p) {
  margin: 0 0 0.9em;
}
:deep(.ProseMirror :is(h1, h2, h3, h4, h5, h6)) {
  line-height: 1.4;
  margin: 0.5em 0;
}
:deep(.ProseMirror img) {
  max-width: 100%;
}
:deep(.ProseMirror ul) {
  list-style: disc;
  padding-left: 1.5em;
}
:deep(.ProseMirror ol) {
  list-style: decimal;
  padding-left: 1.5em;
}
:deep(.ProseMirror blockquote) {
  border-left: 3px solid var(--ej-muted);
  margin: 12px 0;
  padding-left: 16px;
}
:deep(.ProseMirror pre) {
  padding: 16px;
  border-radius: 10px;
  background: var(--ej-canvas);
  white-space: pre-wrap;
}
:deep(.ProseMirror .tableWrapper) {
  overflow-x: auto;
  margin: 16px 0 28px;
  overscroll-behavior-x: contain;
}
:deep(.ProseMirror .selectedCell) {
  box-shadow: inset 0 0 0 2px var(--ej-accent);
  background-color: var(--ej-accent-soft);
}
:deep(.ProseMirror-focused .active-cell) {
  box-shadow: inset 0 0 0 2px var(--ej-accent);
}
:deep(.ProseMirror table) {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
}
:deep(.ProseMirror :is(td, th)) {
  border: 1px solid var(--ej-line);
  padding: 9px 12px;
  text-align: left;
  font-size: 0.93em;
}
:deep(.ProseMirror th:not(.selectedCell)) {
  background: var(--ej-canvas);
  font-weight: 700;
}
.tiptap-editor :deep(.ProseMirror :is(td, th) p:last-child) {
  margin: 0;
}
:deep(.ProseMirror a) {
  text-decoration: underline;
}
:deep(.ai-reference) {
  text-decoration: underline 2px #89ab30;
  text-underline-offset: 4px;
}
:deep(.ProseMirror-selectednode) {
  outline: 2px solid var(--ej-accent);
}
.slash {
  position: fixed;
  overflow: auto;
  max-height: min(268px, 60vh);
  width: min(210px, 90vw);
  border: 1px solid var(--ej-line);
  border-radius: 12px;
  z-index: 4200;
  background: var(--ej-surface);
  padding: 6px;
  box-shadow: var(--ej-shadow-lift);
}
.slash button {
  width: 100%;
  justify-content: space-between;
}
.slash small {
  opacity: 0.65;
}
.fullscreen {
  position: fixed;
  inset: 0;
  z-index: 4000;
  display: flex;
  flex-direction: column;
  border-radius: 0;
  border: 0;
}
.fullscreen .toolbar {
  position: relative;
  top: auto;
}
.fullscreen .scroll {
  flex: 1;
  overflow: auto;
  min-height: 0;
}
.fullscreen :deep(.ProseMirror) {
  max-width: 960px;
  margin: auto;
}
@media (min-width: 1000px) {
  .fullscreen {
    display: grid;
    grid-template-columns: 190px minmax(0, 1fr);
    grid-template-rows: auto auto minmax(0, 1fr);
  }
  .fullscreen header {
    grid-column: 1/-1;
  }
  .fullscreen .toolbar {
    grid-column: 2;
  }
  .fullscreen .editor-toc {
    grid-area: 2/1/4/2;
  }
}
@media (min-width: 1200px) {
  .fullscreen.split {
    padding-right: calc(var(--writing-ai-width) + 32px);
  }
}
@media (min-width: 1200px) and (max-width: 1599px) {
  .fullscreen.split {
    display: flex;
  }
}
@media (max-width: 767px) {
  .toolbar {
    gap: 1px;
    padding: 5px;
  }
  .toolbar button {
    min-width: 28px;
    padding: 4px;
  }
  .toolbar select {
    margin-right: 0;
  }
  :deep(.ProseMirror) {
    padding: 16px 16px 68px 35px;
  }
}

:deep(.toc-entry[aria-current]) {
  border-left-color: var(--ej-on-color);
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.paper {
  border: 0;
  border-radius: 0;
}
.paper:not(.fullscreen) .body-wrap {
  margin-left: -51px;
  padding-left: 51px;
}
.paper:not(.fullscreen) :deep(.ProseMirror) {
  padding: 0 0 80px;
  font-size: var(--body-size, 16px);
  line-height: 1.8;
  overflow-wrap: anywhere;
  min-height: 65vh;
}
.paper:not(.fullscreen) :deep(.ProseMirror p) {
  margin: 0 0 8px;
}
.paper:not(.fullscreen) :deep(.ProseMirror :is(h1, h2, h3, h4, h5, h6)) {
  margin: 24px 0 10px;
  font-weight: 750;
}
.paper:not(.fullscreen) :deep(.ProseMirror h2) {
  font-size: 23px;
}
.paper:not(.fullscreen) :deep(.ProseMirror h3) {
  font-size: 19px;
}
.paper:not(.fullscreen) .toolbar {
  position: fixed;
  top: var(--document-toolbar-top, 80px);
  left: 50%;
  transform: translateX(-50%);
  width: max-content;
  max-width: calc(100vw - 24px);
  z-index: 100;
  box-shadow: var(--ej-shadow);
  padding: 4px;
  border: 1px solid var(--ej-ink);
  border-radius: 14px;
}
@media (max-width: 767px) {
  .paper:not(.fullscreen) .toolbar {
    position: sticky;
    transform: none;
    left: auto;
    margin: 0 auto 10px -28px;
    max-width: calc(100% + 30px);
  }
  .paper:not(.fullscreen) .body-wrap {
    margin-left: -34px;
    padding-left: 34px;
  }
}
</style>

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
import { isolateLines, toggleCodeBlockLines } from '@/editor/tiptap/lineFormat'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { ElMessage } from 'element-plus'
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
import { useEditorCommands } from './useEditorCommands'
import { extensions } from '@/editor/tiptap/schema'
import { importDraft } from '@/editor/tiptap/importGuard'
import { referencePlugin, createAssistantBridge } from '@/editor/tiptap/assistant'
import { isInTable } from '@tiptap/pm/tables'
import TiptapTableTools from './TiptapTableTools.vue'
import TiptapBlockHandle from './TiptapBlockHandle.vue'
import EditorTableOfContents from '../EditorTableOfContents.vue'
import { safeHtml } from '@/utils/safeHtml'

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
let value = props.modelValue
const current = () => editor.value!
const changes = {
  on(_name: 'change', listener: () => void) {
    current().on('update', listener)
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
} = useEditorCommands(editor, tableState, root, fileInput, () => props.allowUpload !== false)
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
  resetCommands()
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
function setHeading(event: Event) {
  const level = Number((event.target as HTMLSelectElement).value) as 0 | 1 | 2 | 3 | 4 | 5 | 6
  const e = current()
  const chain = e.chain().focus().command(isolateLines)
  if (level) chain.setHeading({ level }).run()
  else if (e.isActive('codeBlock')) chain.command(toggleCodeBlockLines).run()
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
    action: () => current().chain().focus().command(isolateLines).toggleBulletList().run(),
  },
  {
    label: '有序列表',
    mark: 'orderedList',
    icon: Sort,
    action: () => current().chain().focus().command(isolateLines).toggleOrderedList().run(),
  },
  {
    label: '引用',
    mark: 'blockquote',
    icon: ChatLineSquare,
    action: () => current().chain().focus().command(isolateLines).toggleBlockquote().run(),
  },
  {
    label: '代码块',
    mark: 'codeBlock',
    text: '</>',
    action: () => current().chain().focus().command(isolateLines).command(toggleCodeBlockLines).run(),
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
function changed(tr: Transaction) {
  bridge.changed(tr)
  trackCommands(tr)
  updateToolbar()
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
      ...editorProps,
      attributes: {
        'data-tiptap-body': '',
        'aria-label': '文章正文',
        role: 'textbox',
        'aria-multiline': 'true',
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
  resetCommands()
  if (fullscreen.value) {
    releaseScreen?.()
    emit('fullscreenChange', false)
  }
  editor.value?.destroy()
})
</script>
<style scoped src="./slash.css"></style>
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
  border-left: 3px solid var(--ej-line);
  margin: 12px 0;
  padding: 10px 16px;
  background: var(--ej-sidebar);
  color: var(--ej-body);
  border-radius: 0 6px 6px 0;
}
:deep(.ProseMirror pre) {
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
:deep(.ProseMirror pre code) {
  background: transparent;
  color: inherit;
  padding: 0;
  border-radius: 0;
  font-family: inherit;
  font-size: inherit;
}
:deep(.ProseMirror :not(pre) > code) {
  padding: 2px 6px;
  border-radius: 4px;
  background: var(--ej-soft);
  color: var(--ej-ink);
  font-family: var(--code-font, "JetBrains Mono", "Fira Code", Consolas, Monaco, monospace);
  font-size: 0.88em;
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
  background: var(--ej-sidebar);
  font-weight: 600;
}
.tiptap-editor :deep(.ProseMirror :is(td, th) p:last-child) {
  margin: 0;
}
:deep(.ProseMirror a) {
  text-decoration: underline;
}
:deep(.ai-reference) {
  text-decoration: underline 2px var(--ej-accent);
  text-underline-offset: 4px;
}
:deep(.ProseMirror-selectednode) {
  outline: 2px solid var(--ej-accent);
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
  box-shadow: var(--ej-shadow-lift);
  padding: 4px;
  border: 1px solid var(--ej-line);
  border-radius: 10px;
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

<template>
  <div
    ref="panel"
    role="menu"
    aria-label="段落操作"
    class="doc-menu"
    :style="position"
    @mousedown.prevent
    @keydown="keyboard"
    @pointerdown.stop
  >
    <button
      v-if="canQuote && node.isTextblock && node.textContent.trim()"
      class="ask"
      role="menuitem"
      @click="quote"
    >
      <span class="spark"><Sparkles /></span>问 AI
    </button>
    <div class="formats">
      <button
        v-for="item in formats"
        :key="item.key"
        role="menuitemradio"
        :aria-label="item.name"
        :title="item.name"
        :aria-checked="type === item.key"
        :disabled="!convertible"
        @click="format(item.key)"
      >
        <component :is="item.icon" />
      </button>
    </div>
    <div v-if="textBlock" class="group">
      <button role="menuitem" :aria-expanded="sub === 'align'" @click="toggle('align')">
        <AlignLeft />缩进和对齐<ChevronRight class="arrow" />
      </button>
      <button role="menuitem" :aria-expanded="sub === 'color'" @click="toggle('color')">
        <Palette />颜色<ChevronRight class="arrow" />
      </button>
    </div>
    <div class="group">
      <button role="menuitem" @click="clipboard(true)"><Scissors />剪切</button>
      <button role="menuitem" @click="clipboard(false)"><Copy />复制</button>
      <button role="menuitem" @click="duplicate"><CopyPlus />创建副本</button>
      <button role="menuitem" class="danger" @click="remove"><Trash2 />删除</button>
    </div>
    <div class="group">
      <button role="menuitem" :disabled="index === 0" @click="shift(-1)">
        <ArrowUp />上移一段
      </button>
      <button
        role="menuitem"
        :disabled="index === editor.state.doc.childCount - 1"
        @click="shift(1)"
      >
        <ArrowDown />下移一段
      </button>
    </div>
    <div class="group">
      <button role="menuitem" :aria-expanded="sub === 'insert'" @click="toggle('insert')">
        <SquarePlus />在下方添加<ChevronRight class="arrow" />
      </button>
    </div>
    <div
      v-if="sub"
      role="menu"
      class="flyout"
      :class="{ left: flip }"
      :style="{ top: subTop + 'px' }"
    >
      <template v-if="sub === 'align'">
        <button
          v-for="item in alignments"
          :key="item.value"
          role="menuitem"
          @click="style('alignment', item.value)"
        >
          <component :is="item.icon" />{{ item.name }}
        </button>
        <button
          role="menuitem"
          :disabled="indent >= 256"
          @click="style('indent', indent + 32 + 'px')"
        >
          <IndentIncrease />增加缩进
        </button>
        <button
          role="menuitem"
          :disabled="!indent"
          @click="style('indent', indent > 32 ? indent - 32 + 'px' : null)"
        >
          <IndentDecrease />减少缩进
        </button>
      </template>
      <template v-if="sub === 'color'">
        <div v-for="key in ['ink', 'highlight'] as const" :key="key" class="palette">
          <small>{{ key === 'ink' ? '文字颜色' : '背景颜色' }}</small>
          <button
            v-for="color in colors"
            :key="color[0]"
            role="menuitem"
            :title="color[0]"
            :aria-label="color[0] + (key === 'ink' ? '文字' : '背景')"
            :style="{ background: key === 'highlight' ? color[2] : '', color: color[1] }"
            @click="style(key, key === 'ink' ? color[1] : color[2])"
          >
            A
          </button>
        </div>
        <button role="menuitem" @click="style('ink', null, true)"><RotateCcw />恢复默认颜色</button>
      </template>
      <template v-if="sub === 'insert'">
        <button v-for="item in formats" :key="item.key" role="menuitem" @click="insert(item.key)">
          <component :is="item.icon" />{{ item.name }}
        </button>
        <button role="menuitem" @click="insert('table')"><Table />表格</button>
        <button role="menuitem" @click="insert('horizontalRule')"><Minus />分割线</button>
      </template>
    </div>
  </div>
</template>
<script setup lang="ts">
import { isolateLines, toggleCodeBlockLines } from '@/editor/tiptap/lineFormat'
import { ref, onMounted, onBeforeUnmount, nextTick } from 'vue'
import {
  Table,
  Type,
  Heading1,
  Heading2,
  Heading3,
  ListOrdered,
  List,
  Braces,
  Quote,
  Minus,
  AlignLeft,
  AlignCenter,
  AlignRight,
  AlignJustify,
  IndentIncrease,
  IndentDecrease,
  ChevronRight,
  Palette,
  Scissors,
  Copy,
  Trash2,
  SquarePlus,
  Sparkles,
  ArrowUp,
  ArrowDown,
  CopyPlus,
  RotateCcw,
} from '@lucide/vue'
import { ElMessage } from 'element-plus'
import type { Editor } from '@tiptap/core'
import { createTable } from '@tiptap/extension-table'
import { DOMSerializer } from '@tiptap/pm/model'
import { Selection, TextSelection, type Transaction } from '@tiptap/pm/state'
import { closeHistory } from '@tiptap/pm/history'
import { moveBlock } from '@/editor/tiptap/blockMove'
const props = defineProps<{
  editor: Editor
  index: number
  anchor: HTMLElement
  canQuote: boolean
}>()
const emit = defineEmits<{ close: []; quote: [text: string] }>()
const editor = props.editor,
  doc = editor.state.doc,
  node = doc.child(props.index)
const pos = doc.content.content.slice(0, props.index).reduce((n, b) => n + b.nodeSize, 0),
  after = pos + node.nodeSize
const type = node.type.name === 'heading' ? 'h' + node.attrs.level : node.type.name
const textBlock = node.type.name === 'paragraph' || node.type.name === 'heading'
const convertible =
  textBlock ||
  type === 'codeBlock' ||
  (type === 'blockquote' && node.childCount === 1 && node.firstChild?.isTextblock)
const indent = parseInt(node.attrs.indent) || 0
const panel = ref<HTMLElement>(),
  position = ref({ top: '0px', left: '0px' }),
  sub = ref(''),
  flip = ref(false),
  subTop = ref(0)
const formats = [
  { key: 'paragraph', name: '正文', icon: Type },
  { key: 'h1', name: '一级标题', icon: Heading1 },
  { key: 'h2', name: '二级标题', icon: Heading2 },
  { key: 'h3', name: '三级标题', icon: Heading3 },
  { key: 'orderedList', name: '有序列表', icon: ListOrdered },
  { key: 'bulletList', name: '无序列表', icon: List },
  { key: 'codeBlock', name: '代码块', icon: Braces },
  { key: 'blockquote', name: '引用', icon: Quote },
]
const alignments = [
  { value: 'left', name: '左对齐', icon: AlignLeft },
  { value: 'center', name: '居中对齐', icon: AlignCenter },
  { value: 'right', name: '右对齐', icon: AlignRight },
  { value: 'justify', name: '两端对齐', icon: AlignJustify },
]
const colors = [
  ['黑色', '#1f2329', '#f2f3f5'],
  ['红色', '#d83931', '#fde2e2'],
  ['橙色', '#de7802', '#fee8cc'],
  ['绿色', '#16823e', '#d9f5df'],
  ['蓝色', '#1456f0', '#e0e9ff'],
  ['紫色', '#8040cd', '#ece2ff'],
]
function place() {
  const rect = props.anchor.getBoundingClientRect()
  const height = panel.value!.offsetHeight
  // Let the menu extend into the margin, keeping the paragraph text clear on wide screens.
  const left = Math.max(8, Math.min(rect.right, innerWidth - 8) - panel.value!.offsetWidth)
  const proposed = rect.bottom + 4
  const top =
    proposed + height < innerHeight - 8
      ? proposed
      : rect.top - height > 12
        ? rect.top - height - 4
        : innerHeight - height - 8
  position.value = { top: Math.max(8, top) + 'px', left: left + 'px' }
  flip.value = left + 445 > innerWidth && left > 195
}
function toggle(key: string) {
  sub.value = sub.value === key ? '' : key
  nextTick(() => {
    const active = panel.value?.querySelector<HTMLElement>('[aria-expanded=true]')
    const fly = panel.value?.querySelector<HTMLElement>('.flyout')
    if (active && fly)
      subTop.value = Math.max(
        0,
        Math.min(
          active.offsetTop,
          innerHeight - parseInt(position.value.top) - fly.offsetHeight - 10,
        ),
      )
  })
}
function keyboard(ev: KeyboardEvent) {
  if (ev.key === 'Escape') {
    ev.stopPropagation()
    if (sub.value) sub.value = ''
    else emit('close')
    return
  }
  if (!['ArrowDown', 'ArrowUp', 'Tab'].includes(ev.key)) return
  ev.preventDefault()
  const list = [...panel.value!.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
  const i = list.indexOf(document.activeElement as HTMLButtonElement)
  list[(i + (ev.key === 'ArrowUp' || ev.shiftKey ? -1 : 1) + list.length) % list.length].focus()
}
const abort = new AbortController()
onMounted(() => {
  place()
  const opts = { signal: abort.signal }
  document.addEventListener('keydown', escape, opts)
  window.addEventListener('resize', place, opts)
  window.addEventListener('scroll', scroll, { ...opts, capture: true })
})
function scroll(ev: Event) {
  if (!(ev.target instanceof Node && panel.value?.contains(ev.target))) emit('close')
}
function escape(ev: KeyboardEvent) {
  if (ev.key === 'Escape') emit('close')
}
onBeforeUnmount(() => abort.abort())
function valid() {
  return !editor.isDestroyed && editor.isEditable && editor.state.doc === doc
}
function commit(tr: Transaction) {
  if (!valid()) return
  editor.view.dispatch(closeHistory(tr))
  editor.view.dispatch(closeHistory(editor.state.tr))
  emit('close')
  editor.view.focus()
}
function shift(dir: number) {
  moveBlock(editor, doc, props.index, props.index + (dir < 0 ? -1 : 2))
  emit('close')
}
function targetsSelection() {
  const { from, to } = editor.state.selection
  return textBlock && from > pos && to < after
}
function style(key: string, value: string | null, reset = false) {
  if (!textBlock || !valid()) return
  const tr = editor.state.tr
  const selected = targetsSelection()
  if (selected) isolateLines({ tr })
  commit(
    tr.setNodeMarkup(selected ? tr.selection.$from.before() : pos, undefined, {
      ...node.attrs,
      [key]: value,
      ...(reset ? { highlight: null } : {}),
    }),
  )
}
function quote() {
  if (!valid()) return
  const from = pos + 1,
    to = after - 1
  if (!node.textContent.trim() || !node.isTextblock) {
    ElMessage.info('请在正文段落中选择要引用的文字')
    return
  }
  editor.view.dispatch(editor.state.tr.setSelection(TextSelection.create(doc, from, to)))
  if (to - from > 12000) {
    ElMessage.warning('请将选区缩小到 12000 字以内')
    return
  }
  emit('quote', doc.textBetween(from, to, '\n'))
  emit('close')
}
function format(key: string) {
  if (!valid() || !convertible) return
  const chain = editor.chain().command(({ tr }) => {
    closeHistory(tr)
    return true
  })
  if (targetsSelection()) chain.command(isolateLines)
  else chain.setTextSelection(pos + (type === 'blockquote' ? 2 : 1))
  if (type === 'blockquote' && key !== 'blockquote') chain.toggleBlockquote()
  if (key === 'paragraph') {
    if (type === 'codeBlock') chain.command(toggleCodeBlockLines)
    else chain.setParagraph()
  }
  if (key === 'codeBlock') chain.command(toggleCodeBlockLines)
  if (key === 'blockquote') chain.toggleBlockquote()
  if (key === 'orderedList') chain.toggleOrderedList()
  if (key === 'bulletList') chain.toggleBulletList()
  if (/^h[123]$/.test(key)) chain.setHeading({ level: Number(key[1]) as 1 | 2 | 3 })
  chain.run()
  editor.view.dispatch(closeHistory(editor.state.tr))
  emit('close')
  editor.view.focus()
}
function insert(key: string) {
  if (!valid()) return
  const n = editor.schema.nodes
  const paragraph = n.paragraph.create()
  const block =
    key === 'table'
      ? createTable(editor.schema, 3, 3, true)
      : key === 'orderedList' || key === 'bulletList'
        ? n[key].create(null, n.listItem.create(null, paragraph))
        : key === 'blockquote'
          ? n.blockquote.create(null, paragraph)
          : /^h[123]$/.test(key)
            ? n.heading.create({ level: Number(key[1]) })
            : n[key].create()
  const tr = editor.state.tr.insert(after, block)
  tr.setSelection(Selection.near(tr.doc.resolve(after + 1)))
  commit(tr.scrollIntoView())
}
function duplicate() {
  commit(editor.state.tr.insert(after, node))
}
function remove() {
  commit(editor.state.tr.delete(pos, after))
}
async function clipboard(cut: boolean) {
  try {
    const wrapper = document.createElement('div')
    wrapper.append(DOMSerializer.fromSchema(editor.schema).serializeNode(node))
    const text = node.textBetween(0, node.content.size, '\n')
    if (typeof ClipboardItem !== 'undefined' && navigator.clipboard?.write) {
      await navigator.clipboard.write([
        new ClipboardItem({
          'text/html': new Blob([wrapper.innerHTML], { type: 'text/html' }),
          'text/plain': new Blob([text], { type: 'text/plain' }),
        }),
      ])
    } else if (!cut && text) await navigator.clipboard.writeText(text)
    else throw Error()
    if (cut && valid()) remove()
    else {
      emit('close')
      ElMessage.success('已复制段落')
    }
  } catch {
    ElMessage.warning('剪贴板不可用，请检查浏览器权限')
  }
}
</script>
<style scoped>
.doc-menu,
.flyout {
  box-sizing: border-box;
  position: fixed;
  z-index: 4500;
  width: 232px;
  background: var(--ej-surface);
  border: 1.5px solid var(--ej-ink);
  border-radius: 16px;
  box-shadow:
    var(--ej-shadow-lift),
    0 8px 26px #0001;
  color: var(--ej-ink);
  font: 500 14px/1.5 var(--ej-font);
  text-align: left;
  overflow: visible;
}
.doc-menu button {
  display: flex;
  align-items: center;
  gap: 13px;
  width: 100%;
  border: 0;
  border-radius: 9px;
  background: none;
  color: inherit;
  font: inherit;
  cursor: pointer;
  padding: 0 10px;
  height: 32px;
  white-space: nowrap;
}
.doc-menu button:hover:not(:disabled),
button:focus-visible,
.doc-menu [aria-expanded='true'] {
  background: var(--ej-soft);
  outline: none;
}
.doc-menu button:disabled {
  opacity: 0.38;
  cursor: default;
}
.doc-menu button.danger:hover {
  color: var(--ej-coral-text);
  background: color-mix(in srgb, var(--studio-coral) 12%, transparent);
}
.doc-menu svg {
  width: 18px;
  height: 18px;
  flex: none;
  stroke-width: 1.85;
}
.doc-menu .ask {
  width: calc(100% - 8px);
  margin: 4px;
  height: 38px;
  font-weight: 700;
}
.spark {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--studio-violet);
  color: var(--ej-on-color);
  border: 1px solid currentColor;
}
.spark svg {
  width: 14px;
  height: 14px;
}
.formats {
  padding: 5px 8px;
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  row-gap: 5px;
}
.formats button {
  justify-content: center;
  height: 30px;
  padding: 0;
}
.formats button svg {
  width: 20px;
  height: 20px;
}
.formats button[aria-checked='true'] {
  color: var(--ej-on-color);
  background: var(--studio-lime);
  box-shadow: inset 0 0 0 1px currentColor;
}
.group,
.ask + .formats {
  border-top: 1px solid var(--ej-line);
}
.group {
  padding: 4px;
}
.arrow {
  margin-left: auto;
  color: var(--ej-muted);
}
.flyout {
  position: absolute;
  left: calc(100% + 3px);
  width: 182px;
  padding: 5px;
  max-height: calc(100vh - 20px);
  overflow: auto;
}
.flyout.left {
  left: auto;
  right: calc(100% + 3px);
}
.palette {
  padding: 5px;
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 2px;
}
.palette small {
  grid-column: 1/-1;
  color: var(--ej-muted);
  margin-bottom: 4px;
}
.palette button {
  background: #fffdf7;
  justify-content: center;
  font-weight: 600;
  height: 24px;
  padding: 0;
  border: 1px solid var(--ej-line);
}
@media (max-height: 530px) {
  .doc-menu {
    max-height: calc(100dvh - 16px);
    overflow: auto;
  }
  .flyout,
  .flyout.left {
    position: fixed;
    left: 248px;
    right: auto;
    top: 8px !important;
  }
}
@media (max-width: 480px) {
  .flyout,
  .flyout.left {
    position: fixed;
    right: 8px;
    left: auto;
    top: 25vh !important;
    max-height: 70dvh;
  }
}
</style>

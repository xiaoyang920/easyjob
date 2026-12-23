<template>
  <div class="move-layer">
    <button
      v-if="top !== null"
      ref="trigger"
      type="button"
      draggable="true"
      aria-label="移动段落"
      aria-haspopup="menu"
      :aria-expanded="open"
      title="点击打开段落菜单，拖动调整位置"
      class="grip"
      :style="{ top: top + 'px' }"
      @click="toggle"
      @dragstart="start"
      @dragend="end"
    >
      <component :is="icon" class="block-icon" /><GripVertical class="dots" />
    </button>
    <div v-if="open" class="picked" :style="highlight" aria-hidden="true" />
    <Teleport to="body">
      <TiptapBlockMenu
        v-if="open && trigger"
        :anchor="trigger"
        :index="index"
        :editor="editor"
        :can-quote="!!canQuote"
        @close="end"
        @quote="(text) => emit('quote', text)"
      />
    </Teleport>
    <div v-if="line !== null" class="guide" :style="{ top: line + 'px' }" />
  </div>
</template>
<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, computed } from 'vue'
import type { Editor } from '@tiptap/core'
import type { Node as PMNode } from '@tiptap/pm/model'
import {
  Type,
  GripVertical,
  Heading1,
  Heading2,
  Heading3,
  Heading4,
  Heading5,
  Heading6,
  Quote,
  List,
  ListOrdered,
  Braces,
  Minus,
  Table,
} from '@lucide/vue'
import { moveBlock } from '@/editor/tiptap/blockMove'
import TiptapBlockMenu from './TiptapBlockMenu.vue'
const props = defineProps<{ editor: Editor; canQuote?: boolean; initialMenu?: boolean }>()
const emit = defineEmits<{ quote: [text: string] }>()
const trigger = ref<HTMLButtonElement>()
const kind = ref('paragraph')
const icons: Record<string, typeof Type> = {
  header1: Heading1,
  header2: Heading2,
  header3: Heading3,
  header4: Heading4,
  header5: Heading5,
  header6: Heading6,
  blockquote: Quote,
  bulletList: List,
  orderedList: ListOrdered,
  codeBlock: Braces,
  horizontalRule: Minus,
  table: Table,
}
const icon = computed(() => icons[kind.value] || Type)
const highlight = ref<Record<string, string>>({})
function toggle() {
  if (open.value) return end()
  open.value = true
  const block = rows()[index.value].getBoundingClientRect()
  const wrap = props.editor.view.dom.closest<HTMLElement>('.body-wrap')!.getBoundingClientRect()
  highlight.value = {
    top: block.top - wrap.top + 'px',
    left: block.left - wrap.left - 5 + 'px',
    width: block.width + 10 + 'px',
    height: block.height + 'px',
  }
}
const index = ref(0),
  top = ref<number | null>(null),
  open = ref(false),
  line = ref<number | null>(null)
let source: PMNode | undefined,
  gap = -1
const events = new AbortController()
function end() {
  source = undefined
  gap = -1
  line.value = null
  open.value = false
  top.value = null
}
function rows() {
  const nodes: HTMLElement[] = []
  props.editor.state.doc.forEach((_n, pos) => {
    const dom = props.editor.view.nodeDOM(pos)
    if (dom instanceof HTMLElement) nodes.push(dom)
  })
  return nodes
}
function relative(y: number) {
  const root = props.editor.view.dom.closest<HTMLElement>('.body-wrap')!
  return y - root.getBoundingClientRect().top
}
function hover(ev: MouseEvent) {
  if (ev.buttons || open.value || source) return
  const root = props.editor.view.dom
  let node = ev.target as HTMLElement | null
  if (!node || !root.contains(node)) return
  while (node && node.parentElement !== root) node = node.parentElement
  if (!node) return
  const { doc } = props.editor.state
  const at = doc.resolve(props.editor.view.posAtDOM(node, 0)).index(0)
  if (at >= doc.childCount) return
  show(at, node as HTMLElement)
}
function show(at: number, node: HTMLElement) {
  index.value = at
  const block = props.editor.state.doc.child(at)
  kind.value = block.type.name === 'heading' ? 'header' + block.attrs.level : block.type.name
  top.value = relative(node.getBoundingClientRect().top)
}
function start(ev: DragEvent) {
  if (!ev.dataTransfer) return
  open.value = false
  source = props.editor.state.doc
  ev.dataTransfer.effectAllowed = 'move'
  ev.dataTransfer.setData('application/x-easyjob-block', String(index.value))
}
function destination(ev: DragEvent) {
  if (!source) return
  ev.stopPropagation()
  ev.preventDefault()
  const blocks = rows()
  if (blocks.length !== source.childCount) return end()
  gap = blocks.findIndex((el) => {
    const r = el.getBoundingClientRect()
    return ev.clientY < r.top + r.height / 2
  })
  if (gap < 0) gap = blocks.length
  line.value = relative(
    gap === blocks.length
      ? blocks[gap - 1].getBoundingClientRect().bottom
      : blocks[gap].getBoundingClientRect().top,
  )
}
function drop(ev: DragEvent) {
  if (!source) return
  destination(ev)
  if (source) moveBlock(props.editor, source, index.value, gap)
  end()
}
onMounted(() => {
  const root = props.editor.view.dom.closest<HTMLElement>('.body-wrap')!
  const opts = { capture: true, signal: events.signal }
  root.addEventListener('mousemove', hover, opts)
  root.addEventListener(
    'pointerup',
    (ev) => {
      if (ev.pointerType === 'touch') hover(ev)
    },
    opts,
  )
  root.addEventListener(
    'mouseleave',
    () => {
      if (!source && !open.value) end()
    },
    { signal: events.signal },
  )
  root.addEventListener('dragover', destination, opts)
  root.addEventListener('drop', drop, opts)
  document.addEventListener(
    'pointerdown',
    (ev) => {
      if (!(ev.target as Element).closest('.move-layer,.doc-menu')) end()
    },
    opts,
  )
  props.editor.on('update', end)
  if (props.initialMenu && innerWidth > 767)
    requestAnimationFrame(() => {
      if (!props.editor.isDestroyed && !events.signal.aborted && !props.editor.isFocused) {
        const first = rows()[0]
        if (first) {
          show(0, first)
          toggle()
        }
      }
    })
})
onBeforeUnmount(() => {
  events.abort()
  props.editor.off('update', end)
})
</script>
<style scoped>
.picked {
  position: absolute;
  pointer-events: none;
  background: color-mix(in srgb, var(--studio-lime) 22%, transparent);
  border-radius: 5px;
  z-index: 1;
}
.grip {
  position: absolute;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  left: 0;
  z-index: 3;
  height: 26px;
  width: 42px;
  padding: 0;
  border-radius: 8px;
  border: 1px solid transparent;
  cursor: grab;
  color: var(--ej-muted);
  background: var(--ej-surface, #fff);
}
.grip:hover,
.grip[aria-expanded='true'] {
  border-color: var(--ej-on-color);
  background: var(--studio-lime);
  color: var(--ej-on-color);
  box-shadow: var(--ej-shadow);
}
.grip .block-icon {
  width: 16px;
  height: 16px;
}
.grip .dots {
  width: 14px;
  height: 16px;
}
.guide {
  position: absolute;
  left: 50px;
  right: 0;
  height: 2px;
  background: var(--ej-accent);
  pointer-events: none;
}
@media (max-width: 767px) {
  .grip {
    width: 29px;
  }
  .grip .dots {
    width: 10px;
  }
}
</style>

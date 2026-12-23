<template>
  <div v-if="rect" class="table-tools" role="group" aria-label="表格操作">
    <span class="size" :title="rect.map.height + ' 行 ' + rect.map.width + ' 列'">
      <Table />{{ rect.map.height }} × {{ rect.map.width }}
    </span>
    <button
      v-for="item in actions"
      :key="item.label"
      type="button"
      :aria-label="item.label"
      :title="item.label"
      :disabled="item.disabled || !item.command(state)"
      :class="{ danger: item.command === deleteTable }"
      @click="apply(item.command)"
    >
      <component :is="item.icon" />
      <Minus v-if="item.command === deleteRow || item.command === deleteColumn" class="minus" />
    </button>
    <button type="button" title="在表格下方写正文" aria-label="在表格下方写正文" @click="exitTable">
      <CornerDownLeft />
    </button>
  </div>
  <template v-else>
    <button
      ref="trigger"
      type="button"
      aria-label="插入表格"
      title="插入表格"
      :aria-expanded="open"
      @click="toggle"
    >
      <Table />
    </button>
    <div v-if="open" ref="picker" class="picker" role="group" aria-label="选择表格大小">
      <strong>{{ rows }} 行 × {{ cols }} 列</strong>
      <span>含首行表头</span>
      <div class="cells">
        <template v-for="row in 6" :key="row">
          <button
            v-for="col in 6"
            :key="col"
            type="button"
            :aria-label="row + ' 行 ' + col + ' 列'"
            :class="{ lit: row <= rows && col <= cols }"
            @pointerenter="preview(row, col)"
            @focus="preview(row, col)"
            @click="insert(row, col)"
          />
        </template>
      </div>
    </div>
  </template>
</template>
<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import type { Editor } from '@tiptap/core'
import { Selection, type Command, type EditorState } from '@tiptap/pm/state'
import {
  isInTable,
  selectedRect,
  addRowBefore,
  addRowAfter,
  addColumnBefore,
  addColumnAfter,
  deleteRow,
  deleteColumn,
  mergeCells,
  splitCell,
  toggleHeader,
  deleteTable,
} from '@tiptap/pm/tables'
import {
  Table,
  BetweenHorizontalStart,
  BetweenHorizontalEnd,
  BetweenVerticalStart,
  BetweenVerticalEnd,
  TableCellsMerge,
  TableCellsSplit,
  PanelTop,
  Trash2,
  CornerDownLeft,
  Minus,
  Rows2,
  Columns2,
} from '@lucide/vue'
import { commitTableEdit, insertArticleTable } from '@/editor/tiptap/table'

const props = defineProps<{ editor: Editor; state: EditorState }>()
const rect = computed(() => (isInTable(props.state) ? selectedRect(props.state) : null))
const actions = computed(() => {
  const r = rect.value!
  return [
    { label: '在上方插入行', icon: BetweenHorizontalStart, command: addRowBefore },
    { label: '在下方插入行', icon: BetweenHorizontalEnd, command: addRowAfter },
    { label: '在左侧插入列', icon: BetweenVerticalStart, command: addColumnBefore },
    { label: '在右侧插入列', icon: BetweenVerticalEnd, command: addColumnAfter },
    { label: '切换首行表头', icon: PanelTop, command: toggleHeader('row') },
    { label: '合并单元格', icon: TableCellsMerge, command: mergeCells },
    { label: '拆分单元格', icon: TableCellsSplit, command: splitCell },
    {
      label: '删除选中行',
      icon: Rows2,
      command: deleteRow,
      disabled: r.bottom - r.top === r.map.height,
    },
    {
      label: '删除选中列',
      icon: Columns2,
      command: deleteColumn,
      disabled: r.right - r.left === r.map.width,
    },
    { label: '删除表格', icon: Trash2, command: deleteTable },
  ]
})
async function apply(command: Command) {
  const { editor, state } = props
  if (command === deleteTable) {
    try {
      await ElMessageBox.confirm('表格内的内容也会删除。删除后可撤销。', '删除表格？', {
        confirmButtonText: '确认删除',
        cancelButtonText: '取消',
        type: 'warning',
      })
    } catch {
      return
    }
  }
  if (
    editor.isDestroyed ||
    !editor.isEditable ||
    editor.state.doc !== state.doc ||
    !editor.state.selection.eq(state.selection)
  )
    return
  command(editor.state, (tr) => commitTableEdit(editor, tr))
}
function exitTable() {
  const { editor, state } = props
  const r = rect.value
  if (!r || editor.state.doc !== state.doc) return
  const after = r.tableStart - 1 + r.table.nodeSize
  const tr = state.tr
  if (tr.doc.resolve(after).nodeAfter?.type.name !== 'paragraph')
    tr.insert(after, editor.schema.nodes.paragraph.create())
  tr.setSelection(Selection.near(tr.doc.resolve(after + 1)))
  commitTableEdit(editor, tr)
}

const open = ref(false),
  rows = ref(3),
  cols = ref(3)
const trigger = ref<HTMLButtonElement>(),
  picker = ref<HTMLDivElement>()
function preview(row: number, col: number) {
  rows.value = row
  cols.value = col
}
function toggle() {
  preview(3, 3)
  open.value = !open.value
}
function insert(row: number, col: number) {
  open.value = false
  insertArticleTable(props.editor, row, col)
}
watch([() => props.state.doc, () => props.state.selection], () => {
  open.value = false
})
watch(open, (shown, _, cleanup) => {
  if (!shown) return
  const abort = new AbortController()
  const opts = { signal: abort.signal, capture: true }
  function outside(ev: Event) {
    if (
      ev.target instanceof Node &&
      !picker.value?.contains(ev.target) &&
      !trigger.value?.contains(ev.target)
    )
      open.value = false
  }
  document.addEventListener('pointerdown', outside, opts)
  document.addEventListener('focusin', outside, opts)
  window.addEventListener(
    'keydown',
    (ev) => {
      if (ev.key === 'Escape' && !ev.isComposing) {
        ev.stopPropagation()
        open.value = false
        props.editor.view.focus()
      }
    },
    opts,
  )
  cleanup(() => abort.abort())
})
</script>
<style scoped>
button,
.size {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--ej-ink);
  height: 34px;
  width: 34px;
  padding: 0;
  flex: none;
  cursor: pointer;
}
svg {
  width: 18px;
  height: 18px;
}
.table-tools {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-wrap: wrap;
  max-width: 100%;
}
.size {
  width: auto;
  gap: 6px;
  padding: 0 9px;
  font: 600 13px var(--ej-font);
  cursor: default;
  background: var(--ej-accent-soft);
}
button:hover:not(:disabled),
button[aria-expanded='true'],
.lit {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
button:disabled {
  opacity: 0.32;
  cursor: default;
}
.table-tools button {
  position: relative;
}
.minus {
  position: absolute;
  right: 2px;
  bottom: 2px;
  border-radius: 50%;
  background: var(--studio-coral);
  color: var(--ej-on-color);
  width: 12px;
  height: 12px;
  stroke-width: 3;
}
button.danger {
  color: var(--ej-coral-text);
}
button.danger:hover {
  background: var(--studio-coral);
}
button:focus-visible {
  outline-offset: -2px;
}
.picker {
  position: absolute;
  z-index: 2;
  top: calc(100% + 5px);
  left: 50%;
  transform: translateX(-50%);
  padding: 12px;
  font: 14px var(--ej-font);
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: 16px;
  box-shadow: var(--ej-shadow-lift);
  max-height: 50dvh;
  overflow: auto;
}
.picker span {
  float: right;
  color: var(--ej-muted);
  font-size: 12px;
}
.cells {
  display: grid;
  grid-template-columns: repeat(6, 26px);
  gap: 4px;
  margin-top: 10px;
}
.cells button {
  width: 26px;
  height: 26px;
  border: 1px solid var(--ej-line);
  border-radius: 5px;
}
.cells .lit {
  border-color: currentColor;
}
@media (max-width: 520px) {
  .table-tools {
    display: grid;
    grid-template-columns: repeat(6, minmax(32px, 1fr));
    justify-items: center;
    width: 100%;
  }
  .size {
    width: 100%;
    padding: 0;
    font-size: 12px;
  }
  .size svg {
    display: none;
  }
  .table-tools button {
    width: 100%;
    height: 36px;
  }
}
</style>

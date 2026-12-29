import { closeHistory } from '@tiptap/pm/history'
import { liftListItem, sinkListItem } from '@tiptap/pm/schema-list'
import { AllSelection, TextSelection, type Transaction } from '@tiptap/pm/state'
import type { EditorView } from '@tiptap/pm/view'
import { blockIndentPixels, MAX_INDENT_PX, TAB_INDENT_PX } from '../../utils/articleTextStyle.ts'

function indentCode(tr: Transaction, backwards: boolean) {
  const { $from, $to, empty } = tr.selection
  if (empty && !backwards) return tr.insertText('  ')
  const text = $from.parent.textContent
  // Edit from the last line up so earlier offsets stay valid. A selection
  // ending at column zero doesn't include that final line.
  const first = $from.parentOffset ? text.lastIndexOf('\n', $from.parentOffset - 1) + 1 : 0
  const starts = [first]
  for (let i = first; i < $to.parentOffset - 1; i++) {
    if (text[i] === '\n') starts.push(i + 1)
  }
  for (const offset of starts.reverse()) {
    const pos = $from.start() + offset
    if (!backwards) tr.insertText('  ', pos)
    else {
      const count = text.slice(offset, offset + 2).match(/^(?: {1,2}|\t)/)?.[0].length
      if (count) tr.delete(pos, pos + count)
    }
  }
}

export function handleBlockTab(view: EditorView, event: KeyboardEvent) {
  if (
    event.key !== 'Tab' ||
    event.altKey ||
    event.metaKey ||
    event.ctrlKey ||
    !view.editable ||
    view.composing ||
    event.isComposing ||
    event.keyCode === 229
  )
    return false

  const { state } = view
  const { selection } = state
  if (!(selection instanceof TextSelection || selection instanceof AllSelection)) return false
  const { $from, $to, from, to } = selection
  // Table navigation takes priority even for lists nested inside a cell.
  for (let depth = 1; depth <= $from.depth; depth++) {
    if ($from.node(depth).type.spec.tableRole) return false
  }
  const tr = state.tr
  if ($from.parent.type.name === 'codeBlock' && $from.sameParent($to)) {
    indentCode(tr, event.shiftKey)
  } else if ($from.depth > 1 && $from.node(-1).type.name === 'listItem') {
    const command = event.shiftKey ? liftListItem : sinkListItem
    command($from.node(-1).type)(state, view.dispatch)
    // Keep focus even when the first list item has no sibling to nest under.
    return true
  } else {
    const delta = event.shiftKey ? -TAB_INDENT_PX : TAB_INDENT_PX
    state.doc.nodesBetween(from, to, (node, pos) => {
      if (node.type.spec.tableRole || node.type.name === 'listItem') return false
      if (node.type.name !== 'paragraph' && node.type.name !== 'heading') return
      const before = blockIndentPixels(node.attrs.indent || '') ?? 0
      const next = Math.max(0, Math.min(MAX_INDENT_PX, before + delta))
      if (next !== before) tr.setNodeAttribute(pos, 'indent', next ? next + 'px' : null)
      return false
    })
  }
  if (tr.docChanged) view.dispatch(closeHistory(tr).scrollIntoView())
  return true
}

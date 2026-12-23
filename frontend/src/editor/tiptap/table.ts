import type { Editor } from '@tiptap/core'
import { createTable } from '@tiptap/extension-table'
import { closeHistory } from '@tiptap/pm/history'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { CellSelection } from '@tiptap/pm/tables'
import { Selection, type EditorState, type Transaction } from '@tiptap/pm/state'

// This decoration only lives in the editor view. Multi-cell selection has its
// own decorations supplied by prosemirror-tables.
export function activeCell({ selection, doc }: EditorState) {
  if (selection instanceof CellSelection) return null
  const { $head } = selection
  for (let depth = $head.depth; depth > 0; depth--) {
    const role = $head.node(depth).type.spec.tableRole
    if (role === 'cell' || role === 'header_cell') {
      return DecorationSet.create(doc, [
        Decoration.node($head.before(depth), $head.after(depth), { class: 'active-cell' }),
      ])
    }
  }
  return null
}

// Structural actions get their own undo group, separate from typing before and after.
export function commitTableEdit(editor: Editor, tr: Transaction) {
  if (
    editor.isDestroyed ||
    !editor.isEditable ||
    editor.view.composing ||
    tr.before !== editor.state.doc
  )
    return
  editor.view.dispatch(closeHistory(tr).scrollIntoView())
  editor.view.dispatch(closeHistory(editor.state.tr))
  editor.view.focus()
}

// Replace only the empty paragraph or the validated slash command. When text
// is selected, insert after its top-level block without dropping that text.
export function insertArticleTable(editor: Editor, rows = 3, cols = 3, slash = false) {
  const { state } = editor
  const { $to, empty } = state.selection
  if (!$to.depth || $to.node(1).type.name === 'table') return
  const replace =
    empty &&
    $to.depth === 1 &&
    $to.parent.type.name === 'paragraph' &&
    (slash || !$to.parent.content.size)
  const end = $to.after(1)
  const start = replace ? $to.before(1) : end
  const table = createTable(editor.schema, rows, cols, true)
  const tr = state.tr.replaceWith(start, end, table)
  tr.setSelection(Selection.near(tr.doc.resolve(start + 1)))
  commitTableEdit(editor, tr)
}

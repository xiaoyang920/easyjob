import type { Editor } from '@tiptap/core'
import { closeHistory } from '@tiptap/pm/history'
import { Selection } from '@tiptap/pm/state'
import type { Node } from '@tiptap/pm/model'

// All coordinates refer to the same starting document. Never resolve an old
// index against a newer document if an edit occurred during the drag.
export function moveBlock(editor: Editor, doc: Node, index: number, gap: number) {
  if (
    editor.isDestroyed ||
    !editor.isEditable ||
    editor.state.doc !== doc ||
    index < 0 ||
    index >= doc.childCount ||
    gap < 0 ||
    gap > doc.childCount ||
    gap === index ||
    gap === index + 1
  )
    return false
  const block = doc.child(index)
  const positions: number[] = []
  doc.forEach((_node, pos) => positions.push(pos))
  positions.push(doc.content.size)
  const target = positions[gap] - (gap > index ? block.nodeSize : 0)
  const tr = closeHistory(editor.state.tr)
  tr.delete(positions[index], positions[index + 1]).insert(target, block)
  tr.setSelection(Selection.near(tr.doc.resolve(target + 1)))
  editor.view.dispatch(tr.scrollIntoView())
  editor.view.dispatch(closeHistory(editor.state.tr))
  editor.view.focus()
  return true
}

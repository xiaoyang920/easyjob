import { Fragment, Slice, type ResolvedPos } from '@tiptap/pm/model'
import { TextSelection, type Transaction } from '@tiptap/pm/state'
import { canSplit } from '@tiptap/pm/transform'
import { closeHistory } from '@tiptap/pm/history'

// Shift+Enter creates an inline hardBreak. A heading or alignment lives on
// the parent block, so only promote the breaks bordering the selected lines.
// Leave the text in place: peer cursors and comment anchors map through both steps.
function boundary(at: ResolvedPos, before: boolean) {
  const parent = at.parent
  if (parent.type.name !== 'paragraph' && parent.type.name !== 'heading') return
  let found: number | undefined
  parent.forEach((child, offset) => {
    if (child.type.name !== 'hardBreak') return
    if (before ? offset < at.parentOffset : offset >= at.parentOffset && found === undefined)
      found = at.start() + offset
  })
  return found
}

export function isolateLines({ tr }: { tr: Transaction }) {
  const sel = tr.selection
  if (!(sel instanceof TextSelection)) return true
  const { $from, $to } = sel
  // Dragging to the start of the next line includes the line break.
  let end = $to
  if (!sel.empty && $to.nodeBefore?.type.name === 'hardBreak') {
    end = tr.doc.resolve(sel.to - 1)
  } else if (!sel.empty && $to.depth && !$to.parentOffset && !$from.sameParent($to)) {
    const previous = TextSelection.findFrom(tr.doc.resolve($to.before()), -1, true)
    if (previous && previous.from >= sel.from && previous.from < sel.to) end = previous.$from
  }
  if (end !== $to) {
    const forward = sel.anchor === sel.from
    tr.setSelection(
      TextSelection.create(tr.doc, forward ? sel.from : end.pos, forward ? end.pos : sel.from),
    )
  }
  const right = boundary(end, false)
  const left = boundary($from, true)
  for (const pos of [right, left]) {
    if (pos === undefined || !canSplit(tr.doc, pos)) continue
    const block = tr.doc.resolve(pos).parent.copy()
    closeHistory(tr)
    tr.replace(pos, pos + 1, new Slice(Fragment.fromArray([block, block]), 1, 1))
  }
  return true
}

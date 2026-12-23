import { TableMap } from '@tiptap/pm/tables'
import type { Node, Slice } from '@tiptap/pm/model'
import { Plugin, PluginKey, type Transaction } from '@tiptap/pm/state'
import { isHistoryTransaction } from '@tiptap/pm/history'
import {
  AddMarkStep,
  RemoveMarkStep,
  ReplaceStep,
  type StepMap,
  type Step,
} from '@tiptap/pm/transform'

// A schema-valid result may still have holes or overlapping spans. Do this at
// batch boundaries: adding a column updates the rows in separate steps.
export function checkStructure(doc: Node) {
  doc.check()
  doc.descendants((node) => {
    if (node.type.spec.tableRole === 'table' && TableMap.get(node).problems?.length)
      throw Error('Invalid table geometry. Keep local copy.')
  })
}

function removed(doc: Node, step: Step) {
  const slices: Slice[] = []
  step.getMap().forEach((from, to) => {
    if (from !== to) slices.push(doc.slice(from, to))
  })
  return slices
}

function textOnly(doc: Node, from: number, to: number) {
  const start = doc.resolve(from)
  if (!start.parent.isTextblock || !start.sameParent(doc.resolve(to))) return false
  return doc.textBetween(from, to).length === to - from
}

function plainDelete(step: Step, doc: Node): step is ReplaceStep {
  return step instanceof ReplaceStep && !step.slice.size && textOnly(doc, step.from, step.to)
}

// receiveTransaction first undoes local steps in reverse, then applies the
// remote batch and replays surviving edits. Mirror pairs identify each replay
// even when a preceding mark or delete disappeared during transformation.
export function checkRebase(
  before: Node,
  original: readonly Step[],
  tr: Transaction,
  remoteCount: number,
) {
  const n = original.length
  const textDeletionBatch = tr.steps
    .slice(n, n + remoteCount)
    .every(
      (step, i) =>
        plainDelete(step, tr.docs[n + i]) ||
        step instanceof AddMarkStep ||
        step instanceof RemoveMarkStep,
    )
  let replay = n + remoteCount
  for (const [i, step] of original.entries()) {
    const mirror = tr.mapping.getMirror(n - 1 - i)
    const plain = plainDelete(step, before)
    const mark = step instanceof AddMarkStep || step instanceof RemoveMarkStep
    if (mirror === undefined) {
      // A vanished step is safe only when its entire text target is gone.
      if (!textDeletionBatch || !(plain || mark) || !textOnly(before, step.from, step.to))
        throw Error('Rebase lost an edit. Keep local copy.')
      const mapping = tr.mapping.slice(n - i, replay)
      if (mapping.map(step.from, 1) < mapping.map(step.to, -1))
        throw Error('Rebase lost an edit. Keep local copy.')
    } else {
      if (mirror !== replay++) throw Error('Unexpected replay order')
      const mapped = tr.steps[mirror],
        after = tr.docs[mirror]
      const oldSlices = removed(before, step),
        newSlices = removed(after, mapped)
      const matches =
        oldSlices.length === newSlices.length && oldSlices.every((s, j) => s.eq(newSlices[j]))
      if (!matches) {
        // Ignore marks on the same removed text. Never treat an expanded
        // delete, block boundary, embedded object or replacement as a no-op.
        const benign =
          plain &&
          plainDelete(mapped, after) &&
          ((textDeletionBatch && mapped.from === mapped.to) ||
            before.textBetween(step.from, step.to) === after.textBetween(mapped.from, mapped.to))
        if (!benign) throw Error('Rebase would overwrite an updated range. Keep local copy.')
      }
    }
    const left = step.apply(before).doc
    if (!left) throw Error('Cannot replay pending changes.')
    before = left
  }
  if (replay !== tr.steps.length) throw Error('Unexpected replay count')
  checkStructure(tr.doc)
}

// Track ranges introduced by peers in the current document. This covers
// history actions after the remote batch has already been acknowledged, when
// there are no longer any pending steps to compare in checkRebase.
type Span = { from: number; to: number }
export const peerChanges = new PluginKey<Span[]>('peerChanges')
type RemoteBatch = { offset: number; count: number }

// Map only surviving content. If I type inside a peer's paragraph the
// inserted range must stay mine, otherwise I can no longer undo my own text.
function mapSpans(spans: Span[], map: StepMap) {
  let next = spans
    .map(({ from, to }) => ({ from: map.map(from, 1), to: map.map(to, -1) }))
    .filter((s) => s.from < s.to)
  map.forEach((_a, _b, start, end) => {
    if (start === end) return
    next = next.flatMap(({ from, to }) => {
      if (to <= start || from >= end) return [{ from, to }]
      const parts: Span[] = []
      if (from < start) parts.push({ from, to: start })
      if (end < to) parts.push({ from: end, to })
      return parts
    })
  })
  return next
}

export function protectPeerHistory(notify: () => void) {
  return new Plugin<Span[]>({
    key: peerChanges,
    state: {
      init: () => [],
      apply(tr, previous) {
        if (!tr.docChanged) return previous
        let spans = previous
        const batch: RemoteBatch | undefined = tr.getMeta(peerChanges)
        // receiveTransaction rolls back pending steps, applies the peer's
        // steps, then replays local steps. Only the middle segment is remote.
        for (const [i, step] of tr.steps.entries()) {
          const map = step.getMap()
          spans = mapSpans(spans, map)
          if (!batch || i < batch.offset || i >= batch.offset + batch.count) continue
          map.forEach((_from, _to, from, to) => {
            if (to > from) spans.push({ from, to })
          })
          if (step instanceof AddMarkStep || step instanceof RemoveMarkStep)
            spans.push({ from: step.from, to: step.to })
        }
        const merged: Span[] = []
        for (const span of spans.sort((a, b) => a.from - b.from)) {
          const last = merged.at(-1)
          if (last && span.from <= last.to) last.to = Math.max(last.to, span.to)
          else merged.push(span)
        }
        return merged
      },
    },
    filterTransaction(tr, state) {
      if (!isHistoryTransaction(tr)) return true
      let spans = peerChanges.getState(state) ?? []
      for (const step of tr.steps) {
        const map = step.getMap()
        let conflict = false
        map.forEach((from, to) => {
          if (from < to && spans.some((s) => s.from < to && s.to > from)) conflict = true
        })
        if (conflict) {
          notify()
          return false
        }
        spans = mapSpans(spans, map)
      }
      return true
    },
  })
}

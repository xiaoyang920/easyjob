import type { Node } from '@tiptap/pm/model'
import { Step, type StepMap } from '@tiptap/pm/transform'
import { schema } from '../editor/tiptap/schema.ts'

export type Span = { from: number; to: number }
export type Anchor = Span & { id: string; version: number }

// Exclude insertions right at either boundary. A removed range stays detached,
// even if a later edit retypes the same words in exactly the same location.
export function moveRange(range: Span, map: StepMap): Span {
  if (range.from < 0) return range
  let removed = false
  map.forEach((left, right) => {
    if (left <= range.from && right >= range.to) removed = true
  })
  if (removed) return { from: -1, to: -1 }
  const from = map.map(range.from, 1)
  const to = map.map(range.to, -1)
  return from < to ? { from, to } : { from: -1, to: -1 }
}

export function selectedText(doc: Node, { from, to }: Span) {
  if (
    !Number.isSafeInteger(from) ||
    !Number.isSafeInteger(to) ||
    from < 1 ||
    from >= to ||
    to > doc.content.size ||
    to - from > 1000
  )
    return ''
  const start = doc.resolve(from)
  if (!start.parent.isTextblock || !start.sameParent(doc.resolve(to))) return ''
  const text = doc.textBetween(from, to)
  return text.length === to - from && text.trim() && !/[\uD800-\uDFFF]/u.test(text) ? text : ''
}

// Runs in the loopback engine, on the accepted log (never on queued requests).
export function projectComments(anchors: Anchor[], base: number, steps: unknown[]) {
  if (!Array.isArray(anchors) || anchors.length > 100 || !steps.length) throw Error()
  const maps = steps.map((step) => Step.fromJSON(schema, step).getMap())
  const version = base + maps.length
  return anchors.map((anchor) => {
    if (anchor.version >= version) return anchor
    if (anchor.from < 0) return { ...anchor, version }
    if (anchor.version < base) throw Error()
    let range: Span = anchor
    for (let i = anchor.version - base; i < maps.length; i++) range = moveRange(range, maps[i]!)
    return { ...anchor, ...range, version }
  })
}

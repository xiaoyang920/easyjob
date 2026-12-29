import { Plugin, PluginKey, type EditorState } from '@tiptap/pm/state'
import { DecorationSet, Decoration } from '@tiptap/pm/view'
import type { StepMap } from '@tiptap/pm/transform'
import { getVersion, sendableSteps } from 'prosemirror-collab'
import { moveRange, type Span, type Anchor } from './commentRange.ts'

type Positions = {
  ranges: Map<string, Span>
  openIds: Set<string>
  active: string
  recent: StepMap[]
}
export const commentsKey = new PluginKey<Positions | null>('draft-comments')
export const composingId = 'new'
type Update = {
  open?: boolean
  maps?: StepMap[]
  ranges?: Map<string, Span>
  openIds?: Set<string>
  active?: string
  composing?: Span | null
}
function moveAll(ranges: Map<string, Span>, maps: StepMap[]) {
  const next = new Map<string, Span>()
  for (const [id, range] of ranges)
    next.set(
      id,
      maps.reduce((p, map) => moveRange(p, map), range),
    )
  return next
}

// Project the HTTP snapshot across any commits received while the GET was in flight.
export function catchUp(state: EditorState, version: number, anchors: Anchor[]) {
  const current = commentsKey.getState(state)
  const count = getVersion(state) - version
  if (!current || count < 0 || count > current.recent.length) return null
  const ranges = new Map(anchors.map((a) => [a.id, a]))
  return moveAll(ranges, current.recent.slice(current.recent.length - count))
}

// Always keep confirmed coordinates. Pending steps are overlaid only for display.
// Rebase rollback/replay and lost ACKs therefore cannot move the same range twice.
export function visibleRanges(state: EditorState) {
  const current = commentsKey.getState(state)
  if (!current) return new Map<string, Span>()
  const pending = sendableSteps(state)
  return pending
    ? moveAll(
        current.ranges,
        pending.steps.map((step) => step.getMap()),
      )
    : current.ranges
}
export function commentPlugin() {
  return new Plugin<Positions | null>({
    key: commentsKey,
    state: {
      init: () => null,
      apply(tr, previous) {
        const update: Update | undefined = tr.getMeta(commentsKey)
        if (!update) return previous
        if (update.open === false) return null
        const next = previous ?? {
          ranges: new Map<string, Span>(),
          openIds: new Set<string>(),
          active: '',
          recent: [],
        }
        if (update.maps)
          return {
            ...next,
            ranges: moveAll(next.ranges, update.maps),
            recent: next.recent.concat(update.maps).slice(-1024),
          }
        const ranges = new Map(update.ranges ?? next.ranges)
        const draft =
          update.composing === undefined ? next.ranges.get(composingId) : update.composing
        if (draft) ranges.set(composingId, draft)
        else ranges.delete(composingId)
        return {
          ...next,
          ranges,
          openIds: update.openIds ?? next.openIds,
          active: update.active ?? next.active,
        }
      },
    },
    props: {
      decorations(state) {
        const current = commentsKey.getState(state)
        if (!current?.ranges.size) return null
        const marks: Decoration[] = []
        for (const [id, range] of visibleRanges(state)) {
          if (!current.openIds.has(id) && id !== composingId && id !== current.active) continue
          if (range.from < 1 || range.to > state.doc.content.size) continue
          marks.push(
            Decoration.inline(range.from, range.to, {
              class: id === current.active ? 'draft-quote selected' : 'draft-quote',
              'data-comment-id': id,
            }),
          )
        }
        return DecorationSet.create(state.doc, marks)
      },
    },
  })
}

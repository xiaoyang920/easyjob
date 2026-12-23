import type { Editor } from '@tiptap/core'
import { Plugin, PluginKey, type Transaction } from '@tiptap/pm/state'
import type { Slice } from '@tiptap/pm/model'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { closeHistory } from '@tiptap/pm/history'
import { editorReplacementHtml, type EditorProposal, type EditOutcome } from '@/utils/editorTools'
import { readHTML } from './schema'

type BoundSelection = { from: number; to: number; original: Slice }
type Snapshot = { html: string | null; range: BoundSelection | null }
const markerKey = new PluginKey<DecorationSet>('writing-references')

export function referencePlugin() {
  return new Plugin<DecorationSet>({
    key: markerKey,
    state: {
      init: () => DecorationSet.empty,
      apply(tr, previous) {
        const next = tr.getMeta(markerKey) as DecorationSet | undefined
        return next ?? previous.map(tr.mapping, tr.doc)
      },
    },
    props: { decorations: (state) => markerKey.getState(state) },
  })
}
export function createAssistantBridge(current: () => Editor, html: () => string) {
  const snapshots = new Map<string, Snapshot>()
  let lastEdit: string | undefined
  function changed(tr: Transaction) {
    if (!tr.docChanged) return
    lastEdit = undefined
    for (const snapshot of snapshots.values()) {
      const r = snapshot.range
      if (!r) continue
      const start = tr.mapping.mapResult(r.from, 1),
        end = tr.mapping.mapResult(r.to, -1)
      if (
        start.deleted ||
        end.deleted ||
        end.pos <= start.pos ||
        !tr.doc.slice(start.pos, end.pos).eq(r.original)
      ) {
        snapshot.range = null
      } else {
        r.from = start.pos
        r.to = end.pos
      }
    }
  }
  function readDocument() {
    const e = current()
    const { from, to } = e.state.selection
    return {
      range: null,
      html: html(),
      text: e.getText(),
      selection: e.state.doc.textBetween(from, to, '\n'),
    }
  }
  function captureSnapshot(id: string, source: { html: string; selection: string }) {
    const {
      doc,
      selection: { from, to, $from, $to },
    } = current().state
    const valid =
      source.selection.length > 0 &&
      source.selection.length <= 12000 &&
      $from.sameParent($to) &&
      $from.parent.isTextblock &&
      doc.textBetween(from, to, '\n') === source.selection
    const original = valid ? doc.slice(from, to) : null
    snapshots.set(id, {
      html: source.html.length <= 32000 ? source.html : null,
      range: original && JSON.stringify(original).length <= 128000 ? { from, to, original } : null,
    })
    if (snapshots.size > 8) snapshots.delete(snapshots.keys().next().value!)
  }
  function applyProposal(proposal: EditorProposal, id: string): EditOutcome {
    const e = current(),
      snap = snapshots.get(id)
    const conflict = { ok: false, message: '原文或格式已变化，请重新选择并生成建议' }
    if (!snap || !e.isEditable) return conflict
    const tr = closeHistory(e.state.tr)
    if (proposal.target === 'selection') {
      const r = snap.range
      if (
        !r ||
        !tr.doc.slice(r.from, r.to).eq(r.original) ||
        tr.doc.textBetween(r.from, r.to) !== proposal.before
      )
        return conflict
      tr.insertText(proposal.after, r.from, r.to)
    } else if (proposal.target === 'body') {
      if (snap.html === null || snap.html !== html() || proposal.before !== snap.html)
        return conflict
      const content = readHTML(editorReplacementHtml(proposal.after, proposal.citations), document)
      const node = e.schema.nodeFromJSON(content.toJSON())
      tr.replaceWith(0, tr.doc.content.size, node.content)
    } else return conflict
    if (!tr.docChanged || tr.doc.eq(e.state.doc)) return { ok: false, message: '正文没有变化' }
    e.view.dispatch(tr)
    e.view.dispatch(closeHistory(e.state.tr))
    lastEdit = proposal.id
    return { ok: true, message: '已应用到正文' }
  }
  function undoProposal(id: string): EditOutcome {
    const e = current()
    if (id !== lastEdit || !e.isEditable || !e.commands.undo())
      return { ok: false, message: '正文已继续修改，请用工具栏逐步撤销' }
    return { ok: true, message: '已撤销本次正文修改' }
  }
  function markReference(id: string, text: string) {
    const e = current(),
      {
        doc,
        selection: { from, to },
      } = e.state
    if (from === to || doc.textBetween(from, to, '\n') !== text) return
    const items = (markerKey.getState(e.state)?.find() ?? [])
      .filter((v) => v.spec.id !== id)
      .slice(-31)
    items.push(Decoration.inline(from, to, { class: 'ai-reference' }, { id }))
    e.view.dispatch(e.state.tr.setMeta(markerKey, DecorationSet.create(doc, items)))
  }
  function syncReferenceMarkers(ids: string[]) {
    const e = current(),
      set = markerKey.getState(e.state)
    if (set)
      e.view.dispatch(
        e.state.tr.setMeta(
          markerKey,
          set.remove(set.find().filter((v) => !ids.includes(v.spec.id))),
        ),
      )
  }
  function clearSnapshots() {
    snapshots.clear()
    lastEdit = undefined
  }
  return {
    changed,
    readDocument,
    captureSnapshot,
    clearSnapshots,
    releaseSnapshot: (id: string) => snapshots.delete(id),
    applyProposal,
    undoProposal,
    markReference,
    syncReferenceMarkers,
  }
}

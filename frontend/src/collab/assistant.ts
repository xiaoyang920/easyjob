import type { Editor } from '@tiptap/core'
import type { Node, Slice } from '@tiptap/pm/model'
import { Plugin, PluginKey, TextSelection, type Transaction } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { closeHistory } from '@tiptap/pm/history'
import { getVersion, sendableSteps } from 'prosemirror-collab'
import type { EditorProposal, EditorSnapshot, EditOutcome } from '../utils/editorTools'
import type { Confirmed } from './client'
import { validateDocument } from './validate'
import { bindDraftSession } from './session'

type Anchor = {
  from: number
  to: number
  original: Slice
  parents: Node[]
  conflict: boolean
}
const key = new PluginKey<Anchor | null>('collab-selection')
function inCodeBlock(doc: Node, from: number) {
  return doc.resolve(from).parent.type.spec.code === true
}

function matches(doc: Node, a: Anchor) {
  const start = doc.resolve(a.from)
  return (
    start.sameParent(doc.resolve(a.to)) &&
    start.depth === a.parents.length &&
    a.parents.every((node, i) => node.sameMarkup(start.node(i + 1))) &&
    doc.slice(a.from, a.to).eq(a.original)
  )
}

// Inspect intermediate documents too. A delete followed by retyping the same
// words is a new passage, even when the final text and marks compare equal.
function mapAnchor(anchor: Anchor, tr: Transaction) {
  const next = { ...anchor }
  for (const [i, step] of tr.steps.entries()) {
    const map = step.getMap()
    const { from, to } = next
    map.forEach((left, right) => {
      if (left < to && right > from) next.conflict = true
    })
    const start = map.mapResult(from, 1)
    const end = map.mapResult(to, -1)
    if (start.deleted || end.deleted || start.pos >= end.pos) {
      next.conflict = true
      next.from = map.map(from, -1)
      next.to = map.map(to, 1)
    } else {
      next.from = start.pos
      next.to = end.pos
    }
    if (!next.conflict && !matches(tr.docs[i + 1] ?? tr.doc, next)) next.conflict = true
  }
  return next
}

export function selectionPlugin() {
  return new Plugin<Anchor | null>({
    key,
    state: {
      init: () => null,
      apply(tr, active) {
        const replacement = tr.getMeta(key)
        if (replacement !== undefined) return replacement
        return active && tr.docChanged ? mapAnchor(active, tr) : active
      },
    },
    props: {
      decorations(state) {
        const a = key.getState(state)
        if (!a || a.conflict) return null
        return DecorationSet.create(state.doc, [
          Decoration.inline(a.from, a.to, { class: 'collab-ai-selection' }),
        ])
      },
    },
  })
}

export function createCollabAssistant(
  session: string,
  editor: Editor,
  head: () => Confirmed | null,
) {
  const sessionToken = bindDraftSession()
  const snapshots = new Map<string, number>()
  let lastEdit: string | null = null
  const unavailable = '请等待作者端同步完成后再试'
  function ready() {
    const current = head()
    return current?.role === 'OWNER' &&
      current.user === localStorage.getItem('userId') &&
      sessionToken() &&
      !editor.isDestroyed &&
      editor.isEditable &&
      !editor.view.composing &&
      !sendableSteps(editor.state) &&
      current.version === getVersion(editor.state)
      ? current
      : null
  }
  function anchor() {
    return key.getState(editor.state)
  }
  function select() {
    if (!ready()) return unavailable
    const { doc, selection } = editor.state
    const { from, to, $from, $to } = selection
    if (
      !(selection instanceof TextSelection) ||
      selection.empty ||
      !$from.sameParent($to) ||
      !$from.parent.isTextblock ||
      !doc.textBetween(from, to).trim()
    )
      return '请在同一段内选中要改写的文字'
    if (to - from > 12000) return '请将选区缩小到 12000 字以内'
    const original = doc.slice(from, to)
    if (original.content.childCount !== 1 || !original.content.firstChild?.isText)
      return '请只选择格式一致的连续文字，避开图片和换行'
    const active = anchor()
    if (active && !active.conflict && active.from === from && active.to === to) return ''
    const parents = Array.from({ length: $from.depth }, (_, i) => $from.node(i + 1))
    snapshots.clear()
    editor.view.dispatch(
      editor.state.tr.setMeta(key, { from, to, original, parents, conflict: false }),
    )
    return ''
  }
  function read(): EditorSnapshot {
    const current = ready(),
      a = anchor()
    if (!current) throw new Error(unavailable)
    if (!a || a.conflict || !matches(editor.state.doc, a)) throw new Error('选区已变化，请重新引用')
    const id = crypto.randomUUID()
    snapshots.set(id, current.version)
    if (snapshots.size > 8) snapshots.delete(snapshots.keys().next().value!)
    return {
      document_id: session,
      snapshot_id: id,
      title: '',
      summary: '',
      content: '',
      content_format: 'text',
      content_complete: false,
      body_replaceable: false,
      selection: a.original.content.firstChild!.text!,
      collaboration: {
        version: current.version,
        hash: current.hash,
        code_block: inCodeBlock(editor.state.doc, a.from),
      },
    }
  }
  function apply(proposal: EditorProposal): EditOutcome {
    const current = ready(),
      a = anchor(),
      version = snapshots.get(proposal.snapshotId)
    if (!current) return { ok: false, retryable: true, message: unavailable }
    if (
      !a ||
      version === undefined ||
      version > current.version ||
      proposal.documentId !== session ||
      proposal.target !== 'selection' ||
      proposal.format !== 'text' ||
      proposal.before !== a.original.content.firstChild!.text
    )
      return { ok: false, message: '建议与当前选区不匹配，请重新引用并生成建议' }
    if (a.conflict || !matches(editor.state.doc, a))
      return { ok: false, message: '选区原文或格式已变化，已保留最新内容。请重新引用后生成建议' }
    if (
      !proposal.after.trim() ||
      proposal.after.length > 16000 ||
      proposal.after === proposal.before ||
      (/[\r\n]/.test(proposal.after) && !inCodeBlock(editor.state.doc, a.from))
    )
      return { ok: false, message: '请生成有效的单段替换文字' }
    const tr = closeHistory(editor.state.tr)
    try {
      tr.replaceWith(
        a.from,
        a.to,
        editor.schema.text(proposal.after, a.original.content.firstChild!.marks),
      )
      validateDocument(tr.doc)
      const encoder = new TextEncoder()
      if (
        encoder.encode(JSON.stringify(tr.steps)).length > 131072 - 512 ||
        encoder.encode(JSON.stringify(tr.doc)).length > 1000000
      )
        throw Error()
    } catch {
      return { ok: false, message: '建议超出协作文档限制，未修改正文' }
    }
    editor.view.dispatch(tr.setMeta(key, null))
    if (!editor.state.doc.eq(tr.doc)) return { ok: false, message: '未能应用，请核对最新正文' }
    editor.view.dispatch(closeHistory(editor.state.tr))
    snapshots.clear()
    lastEdit = proposal.id
    return { ok: true, message: '已应用到协作正文，请留意同步状态' }
  }
  editor.on('transaction', ({ transaction }) => {
    if (transaction.docChanged) lastEdit = null
  })
  function undo(proposal: EditorProposal): EditOutcome {
    if (!ready()) return { ok: false, message: unavailable }
    const before = editor.state.doc
    if (proposal.id !== lastEdit || !editor.commands.undo() || before.eq(editor.state.doc))
      return { ok: false, message: '正文已继续修改，请核对最新内容并用工具栏撤销' }
    return { ok: true, message: '已撤销本次修改' }
  }
  return { select, read, apply, undo, anchor, ready }
}

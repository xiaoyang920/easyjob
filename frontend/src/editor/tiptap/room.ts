// In-memory P0 authority. No persistence, authentication or network transport.
import { Editor, Extension } from '@tiptap/core'
import { Plugin, PluginKey } from '@tiptap/pm/state'
import { closeHistory } from '@tiptap/pm/history'
import { applySteps, receiveBatch } from './receiveBatch.ts'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { collab, getVersion, sendableSteps } from 'prosemirror-collab'
import { extensions, readHTML, schema } from './schema.ts'
import { checkStructure, protectPeerHistory } from './rebaseGuard.ts'
import type { Slice } from '@tiptap/pm/model'

type Target = { from: number; to: number; original: Slice }
const targetKey = new PluginKey<Target | null>('proposal')
function targetPlugin() {
  return new Plugin<Target | null>({
    key: targetKey,
    state: {
      init: () => null,
      apply(tr, target) {
        const next = tr.getMeta(targetKey)
        if (next !== undefined) return next
        if (!target || !tr.docChanged) return target
        const start = tr.mapping.mapResult(target.from, 1)
        const end = tr.mapping.mapResult(target.to, -1)
        if (start.deleted || end.deleted || start.pos >= end.pos) return null
        const { original } = target
        if (!tr.doc.slice(start.pos, end.pos).eq(original)) return null
        return { from: start.pos, to: end.pos, original }
      },
    },
    props: {
      decorations(state) {
        const t = targetKey.getState(state)
        return t
          ? DecorationSet.create(state.doc, [Decoration.inline(t.from, t.to, { class: 'target' })])
          : null
      },
    },
  })
}
export function capture(editor: Editor) {
  const { state } = editor
  const { from, to, $from, $to } = state.selection
  if (sendableSteps(state) || from === to || !$from.sameParent($to) || !$from.parent.isTextblock)
    return false
  editor.view.dispatch(
    state.tr.setMeta(targetKey, { from, to, original: state.doc.slice(from, to) }),
  )
  return true
}
export function applySuggestion(editor: Editor, replacement: string) {
  const { state } = editor
  const t = targetKey.getState(state)
  if (!t || !replacement || sendableSteps(state) || !state.doc.slice(t.from, t.to).eq(t.original))
    return false
  editor.view.dispatch(
    closeHistory(state.tr).insertText(replacement, t.from, t.to).setMeta(targetKey, null),
  )
  editor.view.dispatch(closeHistory(editor.state.tr))
  return true
}

type Commit = { base: number; id: string; steps: unknown[] }
export function createRoom(
  content: string | Record<string, unknown>,
  hosts: HTMLElement[],
  onUnsafeUndo: () => void = () => {},
) {
  let confirmed =
    typeof content === 'string' ? readHTML(content, document) : schema.nodeFromJSON(content)
  checkStructure(confirmed)
  let version = 0
  const commits: Commit[] = []
  const editors = hosts.map(
    (element, i) =>
      new Editor({
        element,
        content: confirmed.toJSON(),
        extensions: [
          ...extensions(),
          Extension.create({
            name: 'easyjobProbe',
            addProseMirrorPlugins: () => [
              collab({ clientID: 'tab-' + i }),
              targetPlugin(),
              protectPeerHistory(onUnsafeUndo),
            ],
          }),
        ],
      }),
  )
  // Each client has a separate schema instance. Exchange JSON, never live Step objects.
  const confirmedByClient = new Map(editors.map((e) => [e, confirmed]))
  function deliver(e: Editor) {
    let base = confirmedByClient.get(e)!
    for (const entry of commits) {
      const at = getVersion(e.state)
      if (entry.base < at) continue
      if (at !== entry.base) throw Error('Missing commit')
      const { doc, tr } = receiveBatch(e, base, entry.steps, entry.id)
      base = doc
      e.view.dispatch(tr)
      confirmedByClient.set(e, base)
    }
    if (!sendableSteps(e.state) && JSON.stringify(e.getJSON()) !== JSON.stringify(base.toJSON()))
      throw Error('Document mismatch')
  }
  function submit(e: Editor) {
    const batch = sendableSteps(e.state)
    if (!batch) return 'idle'
    if (batch.version !== version) {
      deliver(e)
      return 'rebase'
    }
    const steps = batch.steps.map((s) => s.toJSON())
    const next = applySteps(confirmed, steps)
    commits.push({ base: version, id: String(batch.clientID), steps })
    confirmed = next
    version += steps.length
    deliver(e)
    return 'commit'
  }
  function sync() {
    if (editors.some((e) => e.view.composing)) return false
    for (const e of editors) {
      if (submit(e) === 'rebase') submit(e)
    }
    editors.forEach(deliver)
    return true
  }
  return {
    editors,
    submit,
    deliver,
    sync,
    get version() {
      return version
    },
    get doc() {
      return confirmed.toJSON()
    },
    destroy() {
      editors.forEach((e) => e.destroy())
    },
  }
}

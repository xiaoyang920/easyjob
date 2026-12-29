import type { Editor } from '@tiptap/core'
import type { Node } from '@tiptap/pm/model'
import { Step } from '@tiptap/pm/transform'
import { receiveTransaction, sendableSteps } from 'prosemirror-collab'
import { checkStructure, checkRebase, peerChanges } from './rebaseGuard.ts'

export function applySteps(base: Node, steps: unknown[]) {
  let doc = base
  for (const json of steps) {
    const result = Step.fromJSON(base.type.schema, json).apply(doc)
    if (!result.doc) throw Error('Invalid step')
    doc = result.doc
  }
  checkStructure(doc)
  return doc
}

export function receiveBatch(e: Editor, base: Node, batch: unknown[], id: string) {
  const local = sendableSteps(e.state)
  const own = local?.clientID === id
  if (
    own &&
    JSON.stringify(local.steps.slice(0, batch.length).map((s) => s.toJSON())) !==
      JSON.stringify(batch)
  )
    throw Error('ACK mismatch')
  const steps = batch.map((s) => Step.fromJSON(e.schema, s))
  const tr = receiveTransaction(
    e.state,
    steps,
    steps.map(() => id),
  )
  if (!own) tr.setMeta(peerChanges, { offset: local?.steps.length ?? 0, count: steps.length })
  const doc = applySteps(base, batch)
  if (local && !own) {
    const { transactions } = e.state.applyTransaction(tr)
    if (transactions[0] !== tr || transactions.slice(1).some((extra) => extra.docChanged))
      throw Error('Automatic repair during rebase. Keep local copy.')
    checkRebase(e.schema.nodeFromJSON(base.toJSON()), local.steps, tr, steps.length)
  }
  return { doc, tr, steps }
}

import { Step } from '@tiptap/pm/transform'
import type { EditorState, Transaction } from '@tiptap/pm/state'
import { getVersion, sendableSteps } from 'prosemirror-collab'
import { schema, schemaVersion } from '../editor/tiptap/schema.ts'
import { applyBatch, validateDocument } from './validate.ts'
import { batchPrefix } from './batch.ts'

export type Pending = { client: string; op: string; base: number; steps: unknown[] }
export type Backup = {
  savedAt: number
  base: number
  hash: string
  doc: string
  batches: unknown[][]
  flight?: { client: string; op: string }
}

export function backupKey(session: string, user: string) {
  return `easyjob:collab:${schemaVersion}:${encodeURIComponent(user)}:${encodeURIComponent(session)}`
}

// Preserve the exact in-flight prefix separately from later edits. The server may
// still accept that operation after this tab reloads.
export function capture(state: EditorState, hash: string, pending?: Pending): Backup | null {
  const local = sendableSteps(state)
  if (!local) return null
  const batches = pending ? [pending.steps] : []
  let offset = pending?.steps.length ?? 0
  while (offset < local.steps.length) {
    const batch = batchPrefix(local, offset)
    if (!batch.length) {
      // Too large for a submit. Keep the document for export only.
      batches.length = 0
      break
    }
    batches.push(batch)
    offset += batch.length
  }
  return {
    savedAt: Date.now(),
    base: local.version,
    hash,
    doc: JSON.stringify(state.doc.toJSON()),
    batches,
    flight: pending && { client: pending.client, op: pending.op },
  }
}

export function readBackup(raw: string | null) {
  if (raw === null) return null
  const saved: Backup = JSON.parse(raw)
  if (
    !saved ||
    !Number.isSafeInteger(saved.savedAt) ||
    !Number.isSafeInteger(saved.base) ||
    saved.base < 0 ||
    typeof saved.hash !== 'string' ||
    !/^[a-f0-9]{64}$/.test(saved.hash) ||
    !Array.isArray(saved.batches)
  )
    throw Error('Invalid backup')
  const doc = schema.nodeFromJSON(JSON.parse(saved.doc))
  validateDocument(doc)
  if (JSON.stringify(doc.toJSON()) !== saved.doc) throw Error('Invalid document')
  return { ...saved, preview: doc.textBetween(0, doc.content.size, '\n', '［图片］') }
}

export function recoveryBlock(backup: Backup, role: string, version: number, hash: string) {
  if (role !== 'EDITOR' && role !== 'OWNER') return '当前只有阅读权限'
  if (version !== backup.base || hash !== backup.hash) return '服务器正文已有更新'
  if (!backup.batches.length) return '单次操作过大'
  return ''
}

// Preflight every batch before changing the visible editor. Do not replace the
// whole document: restore through the regular collab and history plugins.
export function replay(state: EditorState, saved: Backup) {
  const transactions: Transaction[] = []
  let next = state
  if (
    getVersion(state) !== saved.base ||
    !saved.batches.length ||
    saved.batches.length > 256 ||
    sendableSteps(state)
  )
    throw Error()
  const uuid = /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/i
  const flight = saved.flight
  if (flight && (!uuid.test(flight.client) || !uuid.test(flight.op))) throw Error()
  for (const batch of saved.batches) {
    if (new TextEncoder().encode(JSON.stringify(batch)).length > 131072 - 512) throw Error()
    const checked = applyBatch(next.doc.toJSON(), batch)
    const tr = next.tr
    for (const raw of batch) tr.step(Step.fromJSON(next.schema, raw))
    if (JSON.stringify(tr.steps.map((step) => step.toJSON())) !== JSON.stringify(batch))
      throw Error()
    const result = next.applyTransaction(tr)
    if (
      result.transactions.length !== 1 ||
      JSON.stringify(result.state.doc.toJSON()) !== JSON.stringify(checked)
    )
      throw Error()
    transactions.push(tr)
    next = result.state
  }
  if (JSON.stringify(next.doc.toJSON()) !== saved.doc) throw Error()
  const pending = flight && {
    client: flight.client,
    op: flight.op,
    base: saved.base,
    steps: saved.batches[0],
  }
  return { transactions, pending }
}

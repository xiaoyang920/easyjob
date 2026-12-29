import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EditorState } from '@tiptap/pm/state'
import { collab, sendableSteps } from 'prosemirror-collab'
import { schema } from '../src/editor/tiptap/schema.ts'
import { backupKey, capture, readBackup, recoveryBlock, replay } from '../src/collab/recovery.ts'
import { batchPrefix } from '../src/collab/batch.ts'

const hash = 'b'.repeat(64)
const make = () => EditorState.create({ schema, plugins: [collab({ version: 7 })] })
const insert = (state, text) => state.apply(state.tr.insertText(text, 1))
const roundTrip = (saved) => readBackup(JSON.stringify(saved))

test('recovery is scoped to the authenticated account and room', () => {
  assert.notEqual(backupKey('room', '1'), backupKey('room', '2'))
  assert.notEqual(backupKey('other', '1'), backupKey('room', '1'))
  assert.notEqual(backupKey('a:b', 'c'), backupKey('b', 'c:a'))
  assert.equal(capture(make(), hash), null)
  assert.equal(readBackup(null), null)
})

test('the in-flight operation keeps its identity and later edits remain separate', () => {
  const first = insert(make(), '你好')
  const flight = {
    client: crypto.randomUUID(),
    op: crypto.randomUUID(),
    base: 7,
    steps: batchPrefix(sendableSteps(first)),
  }
  const final = insert(first, '🌳')
  const saved = roundTrip(capture(final, hash, flight))
  const { transactions, pending } = replay(make(), saved)
  assert.deepEqual(pending, flight)
  assert.equal(transactions.length, 2)
  const result = transactions.reduce((state, tr) => state.apply(tr), make())
  assert.ok(result.doc.eq(final.doc))
  assert.equal(sendableSteps(result).steps.length, 2)
})

test('a buffered tail is batched without splitting a transaction', () => {
  let state = make()
  for (let i = 0; i < 127; i++) state = insert(state, '字')
  state = state.apply(state.tr.insertText('末', 1).insertText('尾', 2))
  const record = roundTrip(capture(state, hash))
  assert.deepEqual(
    record.batches.map((b) => b.length),
    [127, 2],
  )
  assert.ok(replay(make(), record).transactions.at(-1).doc.eq(state.doc))
})

test('stale version, changed hash, read-only and oversized edits are export-only', () => {
  const record = capture(insert(make(), '文本'), hash)
  assert.equal(recoveryBlock(record, 'OWNER', 7, hash), '')
  assert.equal(recoveryBlock(record, 'EDITOR', 7, hash), '')
  assert.ok(recoveryBlock(record, 'VIEWER', 7, hash))
  assert.ok(recoveryBlock(record, 'EDITOR', 8, hash))
  assert.ok(recoveryBlock(record, 'EDITOR', 7, 'a'.repeat(64)))
  const huge = roundTrip(capture(insert(make(), '字'.repeat(50000)), hash))
  assert.ok(recoveryBlock(huge, 'EDITOR', 7, hash))
  assert.throws(() => replay(make(), huge))
})

test('invalid or mismatched backup data cannot be replayed', () => {
  const saved = capture(insert(make(), '文本'), hash)
  assert.throws(() => readBackup('{'))
  assert.throws(() => roundTrip({ ...saved, doc: '{}' }))
  assert.throws(() => replay(make(), { ...saved, doc: saved.doc.replace('文本', '其他') }))
  assert.throws(() => replay(make(), { ...saved, flight: { client: 'x', op: 'y' } }))
  assert.throws(() =>
    replay(make(), { ...saved, batches: [...saved.batches, [{ stepType: 'bogus' }]] }),
  )
})

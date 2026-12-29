import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EditorState } from '@tiptap/pm/state'
import { collab, sendableSteps } from 'prosemirror-collab'
import { schema } from '../src/editor/tiptap/schema.ts'
import { receiveBatch } from '../src/editor/tiptap/receiveBatch.ts'
import { applyBatch } from '../src/collab/validate.ts'
const doc = schema.node('doc', null, [schema.node('paragraph', null, [schema.text('甲错乙丙')])])
const make = (id, base = doc) =>
  EditorState.create({ doc: base, plugins: [collab({ clientID: id })] })
const copy = (s) => sendableSteps(s)?.steps.map((t) => t.toJSON()) ?? []
function receive(state, base, remote) {
  const tr = receiveBatch({ state, schema }, base, copy(remote), sendableSteps(remote).clientID).tr
  return state.apply(tr)
}
const cut = (tr) => tr.delete(2, 3)
const bold = (tr) => tr.addMark(2, 3, schema.mark('bold'))
for (const [name, a, b] of [
  ['same delete', cut, cut],
  ['delete then bold', cut, bold],
  ['bold then delete', bold, cut],
]) {
  test(name, () => {
    const left = make('a'),
      right = make('b')
    const first = left.apply(a(left.tr))
    const next = receive(right.apply(b(right.tr)), doc, first)
    assert.equal(next.doc.textContent, '甲乙丙')
    assert.deepEqual(
      copy(next).length ? applyBatch(first.doc.toJSON(), copy(next)) : first.doc.toJSON(),
      next.doc.toJSON(),
    )
    assert.equal(next.apply(next.tr.insertText('新', 2)).doc.textContent, '甲新乙丙')
  })
}
test('safe attribute is accepted, unknown or unsafe attributes fail closed', () => {
  const attr = (attr, value) => ({ stepType: 'attr', pos: 0, attr, value })
  assert.equal(
    applyBatch(doc.toJSON(), [attr('alignment', 'right')]).content[0].attrs.alignment,
    'right',
  )
  assert.throws(() => applyBatch(doc.toJSON(), [attr('alignment', 'bad')]))
  assert.throws(() => applyBatch(doc.toJSON(), [attr('unsupported', true)]))
  assert.throws(() =>
    applyBatch(doc.toJSON(), [attr('alignment', 'bad'), attr('alignment', 'left')]),
  )
})

import { batchPrefix, commitGroups } from '../src/collab/batch.ts'
test('splits long streams only at transaction boundaries and confirms each prefix', () => {
  let state = make('a')
  for (let i = 0; i < 127; i++) state = state.apply(state.tr.insertText('甲', 1))
  state = state.apply(state.tr.insertText('乙', 1).insertText('丙', 1))
  const expected = state.doc
  const prefix = batchPrefix(sendableSteps(state))
  assert.equal(prefix.length, 127)
  const { tr, doc: base } = receiveBatch({ state, schema }, doc, prefix, 'a')
  state = state.apply(tr)
  const tail = batchPrefix(sendableSteps(state))
  assert.equal(tail.length, 2)
  const result = receiveBatch({ state, schema }, base, tail, 'a')
  assert.equal(sendableSteps(state.apply(result.tr)), null)
  assert.ok(expected.eq(result.doc))
})

test('a single compound edit is never partially submitted', () => {
  let state = make('a')
  const tr = state.tr
  for (let i = 0; i < 129; i++) tr.insertText('字', 1)
  state = state.apply(tr)
  assert.deepEqual(batchPrefix(sendableSteps(state)), [])
})

test('a dropped mark does not shift the checks on the next pending edit', () => {
  const a = make('a'),
    b = make('b')
  const next = receive(b.apply(bold(b.tr).insertText('丁', 5)), doc, a.apply(cut(a.tr)))
  assert.equal(next.doc.textContent, '甲乙丙丁')
})

test('overlapping deletion never swallows new text inside the range', () => {
  const a = make('a'),
    b = make('b')
  assert.throws(
    () => receive(b.apply(b.tr.delete(1, 4)), doc, a.apply(a.tr.insertText('新', 2))),
    /overwrite/,
  )
})

test('coalesce peer typing with pending text and keep rebase and ACK boundaries', () => {
  let state = make('a')
  state = state.apply(state.tr.insertText('本', 1))
  const local = sendableSteps(state)
  const batches = ['甲', '乙', '丙'].map((text, base) => ({
    author: 'b',
    base,
    version: base + 1,
    hash: '',
    steps: JSON.stringify([state.tr.insertText(text, 1).steps[0].toJSON()]),
  }))
  const group = (parts, pending = local) => commitGroups(parts, 0, 3, 'a', pending)
  const combined = group(batches)
  assert.equal(combined.length, 1)
  const once = receiveBatch(
    { state, schema },
    doc,
    combined[0].flatMap((p) => p.steps),
    'peer',
  )
  const merged = state.apply(once.tr)
  let base = doc
  for (const part of combined[0]) {
    const step = receiveBatch({ state, schema }, base, part.steps, 'peer')
    state = state.apply(step.tr)
    base = step.doc
  }
  assert.deepEqual(merged.doc.toJSON(), state.doc.toJSON())
  assert.deepEqual(copy(merged), copy(state))
  assert.equal(sendableSteps(merged).version, 3)
  assert.equal(group(batches.map((b) => ({ ...b, author: 'a' }))).length, 3)
  assert.equal(group(batches, { steps: cut(state.tr).steps }).length, 3)
  assert.equal(
    group(batches.map((b) => ({ ...b, steps: JSON.stringify(bold(state.tr).steps) }))).length,
    3,
  )
  assert.throws(() => group([batches[0], batches[2]]), /boundary/)
})

test('grouped peer inserts match sequential delivery at varying local and remote offsets', () => {
  let seed = 917
  const pick = (limit) => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
    return seed % limit
  }
  const type = (state, text) =>
    state.apply(state.tr.insertText(text, 1 + pick(state.doc.textContent.length + 1)))
  for (let i = 0; i < 300; i++) {
    let original = make('a')
    for (let j = pick(5); j > 0; j--) original = type(original, '本')
    let remote = make('b')
    const parts = []
    for (let j = 2 + pick(7); j > 0; j--) {
      remote = type(remote, '远')
      parts.push(copy(remote).at(-1))
    }
    let state = original,
      base = doc
    for (const step of parts) {
      const one = receiveBatch({ state, schema }, base, [step], 'peer')
      state = state.apply(one.tr)
      base = one.doc
    }
    const combined = receiveBatch({ state: original, schema }, doc, parts, 'peer')
    const next = original.apply(combined.tr)
    assert.ok(next.doc.eq(state.doc))
    assert.deepEqual(copy(next), copy(state))
    assert.ok(next.selection.eq(state.selection))
  }
})

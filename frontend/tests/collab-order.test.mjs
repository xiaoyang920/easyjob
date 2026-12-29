import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { EditorState } from '@tiptap/pm/state'
import { collab, sendableSteps } from 'prosemirror-collab'
import { orderBatches } from '../../services/collab-engine/order.mjs'
import { schema } from '../src/editor/tiptap/schema.ts'
import { receiveBatch } from '../src/editor/tiptap/receiveBatch.ts'
import { commitGroups } from '../src/collab/batch.ts'

const base = schema.node('doc', null, [schema.node('paragraph', null, [schema.text('同步输入')])])
const state = () => EditorState.create({ doc: base, plugins: [collab({ clientID: 'local' })] })
function insert(pos, value) {
  return { allowMap: true, steps: [state().tr.insertText(value, pos).steps[0].toJSON()] }
}

test('40 writers including emoji agree with server ordering even when their ACK follows several peers', () => {
  const batch = Array.from({ length: 40 }, (_, i) => insert(1 + ((i * 7) % 5), '🚀' + i))
  const { doc, accepted } = orderBatches(base.toJSON(), batch)
  assert.equal(accepted.length, 40)
  const log = accepted.map((item, i) => ({
    author: String(i),
    base: i,
    version: i + 1,
    steps: JSON.stringify(item.steps),
    hash: item.hash,
  }))
  for (let i = 0; i < batch.length; i++) {
    const initial = state()
    let current = initial.apply(initial.tr.insertText('🚀' + i, 1 + ((i * 7) % 5))),
      confirmed = base
    for (const page of [log.slice(0, 8), log.slice(8)]) {
      for (const group of commitGroups(page, page[0].base, 40, String(i), sendableSteps(current))) {
        const own = group[0].batch.author === String(i)
        if (own) assert.equal(group.length, 1)
        const next = receiveBatch(
          { state: current, schema },
          confirmed,
          group.flatMap((p) => p.steps),
          own ? 'local' : 'peer',
        )
        assert.equal(
          createHash('sha256').update(JSON.stringify(next.doc.toJSON())).digest('hex'),
          group.at(-1).batch.hash,
        )
        current = current.apply(next.tr)
        confirmed = next.doc
      }
    }
    assert.equal(sendableSteps(current), null)
    assert.equal(JSON.stringify(current.doc.toJSON()), doc)
  }
})

test('a non-opted-in client, structural step or malformed edit never overwrites a valid prefix', () => {
  const first = insert(1, '甲')
  const split = {
    allowMap: true,
    steps: state()
      .tr.split(2)
      .steps.map((step) => step.toJSON()),
  }
  const disabled = { ...first, allowMap: false }
  const invalid = insert(2, '坏')
  invalid.steps[0].from = invalid.steps[0].to = 5000
  for (const next of [invalid, split, disabled]) {
    assert.equal(orderBatches(base.toJSON(), [first, next, first]).accepted.length, 1)
  }
  for (const next of [split, disabled])
    assert.equal(orderBatches(base.toJSON(), [next, first]).accepted.length, 1)
  assert.throws(() => orderBatches(base.toJSON(), [invalid]))
  assert.throws(() => orderBatches(base.toJSON(), Array(65).fill(first)))
})

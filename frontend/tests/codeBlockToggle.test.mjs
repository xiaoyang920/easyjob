import assert from 'node:assert/strict'
import test from 'node:test'
import { EditorState, TextSelection } from '@tiptap/pm/state'
import { schema } from '../src/editor/tiptap/schema.ts'
import { isolateLines, toggleCodeBlockLines } from '../src/editor/tiptap/lineFormat.ts'
import { applyBatch } from '../src/collab/validate.ts'

test('toggleCodeBlockLines merges selected paragraphs into one codeBlock and passes OT validation', () => {
  const doc = schema.node('doc', null, [
    schema.node('paragraph', null, [schema.text('1231')]),
    schema.node('paragraph', null, [schema.text('31231')]),
    schema.node('paragraph', null, [schema.text('after')]),
  ])
  let state = EditorState.create({
    doc,
    selection: TextSelection.create(doc, 1, 12),
  })
  const tr = state.tr
  isolateLines({ tr })
  assert.equal(toggleCodeBlockLines({ tr }), true)
  const steps = tr.steps.map((step) => step.toJSON())
  const validated = applyBatch(doc.toJSON(), steps)
  state = state.apply(tr)

  assert.equal(state.doc.childCount, 2)
  assert.equal(state.doc.child(0).type.name, 'codeBlock')
  assert.equal(state.doc.child(0).textContent, '1231\n31231')
  assert.equal(state.doc.child(1).type.name, 'paragraph')
  assert.equal(state.doc.child(1).textContent, 'after')
  assert.deepEqual(validated, state.doc.toJSON())

  const trOff = state.tr
  assert.equal(toggleCodeBlockLines({ tr: trOff }), true)
  const next = state.apply(trOff)
  assert.equal(next.doc.childCount, 3)
  assert.deepEqual(
    [next.doc.child(0).textContent, next.doc.child(1).textContent, next.doc.child(2).textContent],
    ['1231', '31231', 'after'],
  )
})

test('toggleCodeBlockLines converts hardBreak soft lines to newlines and excludes trailing block start', () => {
  const doc = schema.node('doc', null, [
    schema.node('paragraph', null, [
      schema.text('line1'),
      schema.node('hardBreak'),
      schema.text('line2'),
    ]),
    schema.node('paragraph', null, [schema.text('keep')]),
  ])
  const secondParaStart = doc.child(0).nodeSize + 1
  const state = EditorState.create({
    doc,
    selection: TextSelection.create(doc, 1, secondParaStart),
  })
  const tr = state.tr
  isolateLines({ tr })
  assert.equal(toggleCodeBlockLines({ tr }), true)
  const next = state.apply(tr)

  assert.equal(next.doc.childCount, 2)
  assert.equal(next.doc.child(0).type.name, 'codeBlock')
  assert.equal(next.doc.child(0).textContent, 'line1\nline2')
  assert.equal(next.doc.child(1).type.name, 'paragraph')
  assert.equal(next.doc.child(1).textContent, 'keep')
})

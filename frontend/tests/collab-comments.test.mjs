import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EditorState } from '@tiptap/pm/state'
import { collab, receiveTransaction, sendableSteps } from 'prosemirror-collab'
import { schema } from '../src/editor/tiptap/schema.ts'
import { selectedText, projectComments } from '../src/collab/commentRange.ts'
import { commentPlugin, commentsKey, catchUp, visibleRanges } from '../src/collab/comments.ts'

const doc = schema.node('doc', null, [
  schema.node('paragraph', null, [schema.text('在杭州写作')]),
  schema.node('paragraph', null, [schema.text('杭州😀')]),
])
const fresh = () =>
  EditorState.create({ doc, plugins: [collab({ clientID: 'me' }), commentPlugin()] })
const range = { from: 2, to: 4, id: 'a', version: 0 }
const steps = (tr) => tr.steps.map((s) => s.toJSON())

test('quotes use exact UTF-16 text boundaries, never a partial emoji or cross-block snippet', () => {
  assert.equal(selectedText(doc, range), '杭州')
  assert.equal(selectedText(doc, { from: 2, to: 10 }), '')
  assert.equal(selectedText(doc, { from: 10, to: 11 }), '')
  assert.equal(selectedText(doc, { from: 10, to: 12 }), '😀')
  assert.equal(selectedText(doc, { from: 1, to: 200001 }), '')
})
test('boundaries exclude adjacent inserts, include interior text and ignore mark-only changes', () => {
  const tr = fresh().tr.insertText('外', 4).insertText('前', 2).insertText('中', 4)
  tr.addMark(3, 6, schema.mark('bold'))
  const [mapped] = projectComments([range], 0, steps(tr))
  assert.equal(selectedText(tr.doc, mapped), '杭中州')
  assert.equal(mapped.version, 4)
  assert.deepEqual(projectComments([mapped], 0, steps(tr))[0], mapped)
})
test('partial deletion keeps surviving text; replacement, restore and retyping cannot retarget a note', () => {
  const tr = fresh().tr.delete(1, 3)
  assert.equal(selectedText(tr.doc, projectComments([range], 0, steps(tr))[0]), '州')
  for (const tx of [
    fresh().tr.insertText('替换', 2, 4),
    fresh().tr.delete(2, 4).insertText('杭州', 2),
    fresh().tr.replaceWith(0, doc.content.size, doc.content),
  ]) {
    const [lost] = projectComments([range], 0, steps(tx))
    assert.equal(lost.from, -1)
    assert.equal(projectComments([lost], 10, steps(tr))[0].from, -1)
  }
})
test('pending insert, peer rebase, local ACK and a late board response map the same quote exactly once', () => {
  let s = fresh()
  s = s.apply(s.tr.setMeta(commentsKey, { open: true, ranges: new Map([['a', range]]) }))
  s = s.apply(s.tr.insertText('我', 1))
  assert.equal(visibleRanges(s).get('a').from, 3)
  const apply = (steps, id) => {
    s = s.apply(
      receiveTransaction(s, steps, [id]).setMeta(commentsKey, {
        maps: steps.map((p) => p.getMap()),
      }),
    )
    assert.equal(visibleRanges(s).get('a').from, 4)
    assert.equal(selectedText(s.doc, visibleRanges(s).get('a')), '杭州')
  }
  apply(fresh().tr.insertText('他', 1).steps, 'peer')
  apply(sendableSteps(s).steps, 'me')
  assert.deepEqual(catchUp(s, 0, [range]), visibleRanges(s))
  assert.equal(catchUp(s, 3, [range]), null)
  assert.equal(sendableSteps(s), null)
  s = s.apply(s.tr.setMeta(commentsKey, { open: false }))
  assert.equal(visibleRanges(s).size, 0)
})

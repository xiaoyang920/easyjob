import test from 'node:test'
import assert from 'node:assert/strict'
import { applyBatch } from '../src/collab/validate.ts'
import { schema } from '../src/editor/tiptap/schema.ts'
const initial = schema.topNodeType.createAndFill().toJSON()
const insert = (content) => ({ stepType: 'replace', from: 1, to: 1, slice: { content: [content] } })
test('collab accepts Chinese and emoji and refuses partial or invalid operations', () => {
  const ok = insert({ type: 'text', text: '内容🌳' })
  const next = applyBatch(initial, [ok])
  assert.equal(next.content[0].content[0].text, '内容🌳')
  assert.throws(() => applyBatch(initial, [ok, { stepType: 'replace', from: 100, to: 101 }]))
  assert.throws(() => applyBatch(next, [{ stepType: 'replace', from: 4, to: 5 }]))
  assert.throws(() => applyBatch(initial, Array(129).fill(ok)))
  assert.throws(() => applyBatch(initial, []))
  assert.equal(initial.content[0].content, undefined)
})
test('collab validates link, image and paragraph attributes before committing JSON', () => {
  for (const item of [
    { type: 'image', attrs: { src: 'https://example.org/photo.jpg' } },
    {
      type: 'text',
      text: '链接',
      marks: [{ type: 'link', attrs: { href: 'javascript:void(0)' } }],
    },
  ])
    assert.throws(() => applyBatch(initial, [insert(item)]))
  const paragraph = { type: 'paragraph', attrs: { ink: 'url(https://example.org)' } }
  assert.throws(() => applyBatch(initial, [{ ...insert(paragraph), from: 0, to: 0 }]))
})
test('collab rejects invalid table geometry and unbounded spans', () => {
  const cell = { type: 'tableCell', content: [{ type: 'paragraph' }] }
  const table = (row) => ({
    type: 'table',
    content: [
      { type: 'tableRow', content: [cell, cell] },
      { type: 'tableRow', content: row },
    ],
  })
  for (const row of [[cell], [{ ...cell, attrs: { colspan: 10000000 } }]])
    assert.throws(() => applyBatch(initial, [{ ...insert(table(row)), from: 0, to: 0 }]))
  assert.equal(
    applyBatch(initial, [{ ...insert(table([cell, cell])), from: 0, to: 0 }]).content[0].type,
    'table',
  )
})

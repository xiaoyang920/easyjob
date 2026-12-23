// Offline feasibility probe, not a general OT engine. Run separately from the test suite.
const assert = require('node:assert/strict')
const { JSDOM } = require('jsdom')
const dom = new JSDOM('<div id="a"></div><div id="b"></div>', {
  pretendToBeVisual: true,
  url: 'http://localhost/',
})
const w = dom.window
for (const k of Object.getOwnPropertyNames(w)) if (!(k in globalThis)) globalThis[k] = w[k]
globalThis.window = w
globalThis.ResizeObserver = w.ResizeObserver = class {
  observe() {}
  disconnect() {}
  unobserve() {}
}
const { createEditor, SlateTransforms: T, SlateEditor: E } = require('@wangeditor/editor')
const make = (id) => createEditor({ selector: '#' + id, html: '<p>甲乙</p>' })
const a = make('a'),
  b = make('b')
const ops = [],
  apply = a.apply
a.apply = (op) => {
  if (op.type !== 'set_selection') ops.push(structuredClone(op))
  apply(op)
}
function check(label) {
  const batch = ops.splice(0)
  require('slate-history').HistoryEditor.withoutSaving(b, () =>
    E.withoutNormalizing(b, () => batch.forEach((op) => b.apply(op))),
  )
  assert.deepEqual(a.children, b.children)
  console.log(
    label,
    batch.map((o) => o.type),
    a.getHtml(),
  )
}
T.insertText(a, '中', { at: { path: [0, 0], offset: 1 } })
check('insert')
T.select(a, { anchor: { path: [0, 0], offset: 1 }, focus: { path: [0, 0], offset: 2 } })
E.addMark(a, 'bold', true)
check('bold')
T.select(a, E.end(a, [0]))
a.insertBreak()
check('break')
a.history.undos = []
b.history.undos = [] // Isolate the concurrent edits from the previous replay.
const pos = { path: [1, 0], offset: 0 }
T.insertText(a, 'A', { at: pos })
T.insertText(b, 'B', { at: pos })
// Simulate server priority A before B for this one equal-offset insertion pair.
const x = ops.pop(),
  y = structuredClone(b.operations.filter((o) => o.type === 'insert_text').at(-1))
require('slate-history').HistoryEditor.withoutSaving(a, () =>
  a.apply({ ...y, offset: y.offset + x.text.length }),
)
require('slate-history').HistoryEditor.withoutSaving(b, () => b.apply(x))
assert.deepEqual(a.children, b.children)
assert.equal(E.string(b, [1]), 'AB')
console.log('converged', b.getHtml())
console.log('B history', JSON.stringify(b.history.undos))
b.undo()
console.log('undo B:', b.getHtml(), 'selective undo correct:', E.string(b, [1]) === 'A')
process.exit(0)

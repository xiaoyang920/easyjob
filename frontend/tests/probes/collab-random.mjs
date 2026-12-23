// Deterministic in-memory delivery simulation. No Java locks or network timings.
import { strict as assert } from 'node:assert'
import { EditorState } from '@tiptap/pm/state'
import { collab, getVersion, sendableSteps } from 'prosemirror-collab'
import { schema } from '../../src/editor/tiptap/schema.ts'
import { receiveBatch } from '../../src/editor/tiptap/receiveBatch.ts'
import { applyBatch } from '../../src/collab/validate.ts'
let seed = 20261218
function random(n) {
  seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0
  return Math.floor((seed / 4294967296) * n)
}
const text = '春日观察记录'
const p = () => schema.node('paragraph', null, [schema.text(text)])
const code = schema.node('codeBlock', { language: 'java' }, [schema.text(text)])
const row = () =>
  schema.node(
    'tableRow',
    null,
    [0, 1].map(() => schema.node('tableCell', null, [p()])),
  )
const table = schema.node('table', null, [row(), row()])
const doc = schema.node('doc', null, [
  p(),
  code,
  table,
  schema.node('bulletList', null, [schema.node('listItem', null, [p()])]),
])
const locations = []
doc.descendants((n, pos) => {
  if (n.isText) locations.push(pos)
})
const clients = [0, 1, 2].map((id) =>
  EditorState.create({ doc, plugins: [collab({ clientID: String(id) })] }),
)
const count = { rounds: 10000, dropped: 0, duplicates: 0, outOfOrder: 0, replayed: 0 }
for (let round = 0; round < count.rounds; round++) {
  const same = random(locations.length)
  const editors = clients.map((state, index) => {
    const tr = state.tr
    const slot = round % 2 ? same : random(locations.length)
    const at = locations[slot] + random(text.length)
    switch (random(6)) {
      case 0:
        tr.setNodeAttribute(p().nodeSize, 'language', ['sql', 'java', 'python'][index])
        break
      case 1:
        tr.setNodeAttribute(0, 'alignment', ['center', 'left', 'right'][index])
        break
      case 2:
        if (slot !== 1) {
          tr.addMark(at, at + 1, schema.mark('bold'))
          break
        }
      case 3:
        tr.delete(at, at + 1)
        break
      default:
        tr.insertText(String(index), at)
    }
    return state.apply(tr)
  })
  const log = [],
    snapshots = new Map([[0, doc]])
  let base = doc,
    version = 0
  function deliver(index, entry) {
    const state = editors[index],
      v = getVersion(state)
    if (entry.base < v) {
      count.duplicates++
      return
    }
    if (entry.base > v) {
      count.outOfOrder++
      return
    }
    const { tr } = receiveBatch({ state, schema }, snapshots.get(v), entry.steps, entry.id)
    editors[index] = state.apply(tr)
    count.replayed++
  }
  const order = [0, 1, 2]
  while (order.length) {
    const i = order.splice(random(order.length), 1)[0]
    for (const entry of log) deliver(i, entry)
    const local = sendableSteps(editors[i])
    if (!local) continue
    assert.equal(local.version, version)
    const steps = local.steps.map((s) => s.toJSON())
    const entry = { id: local.clientID, steps, base: version }
    base = schema.nodeFromJSON(applyBatch(base.toJSON(), steps))
    version += steps.length
    snapshots.set(version, base)
    log.push(entry)
    for (let j = 0; j < 3; j++) {
      if (random(2)) deliver(j, entry)
      else count.dropped++
      if (random(3) === 0) deliver(j, log[random(log.length)])
    }
  }
  for (let i = 0; i < 3; i++) {
    for (const entry of log) deliver(i, entry)
    assert.equal(getVersion(editors[i]), version)
    assert.equal(sendableSteps(editors[i]), null)
    assert.equal(JSON.stringify(editors[i].doc.toJSON()), JSON.stringify(base.toJSON()))
  }
}
console.log(count)

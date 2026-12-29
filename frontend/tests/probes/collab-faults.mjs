import { strict as assert } from 'node:assert'
import { existsSync } from 'node:fs'
import { writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'

async function until(test, label, timeout = 45000) {
  const deadline = performance.now() + timeout
  while (!test()) {
    if (performance.now() >= deadline) throw Error('Timeout: ' + label)
    await sleep(10)
  }
}

const editor = (page) => page.locator('.ProseMirror[contenteditable="true"]')
const text = (value) => ({ type: 'text', text: value })
const paragraph = (value) => ({ type: 'paragraph', content: [text(value)] })
const item = (value) => ({ type: 'listItem', content: [paragraph(value)] })
const row = (...values) => ({
  type: 'tableRow',
  content: values.map((value) => ({ type: 'tableCell', content: [paragraph(value)] })),
})
export const fixture = [
  { type: 'table', content: [row('甲', '乙'), row('丙', '丁')] },
  { type: 'codeBlock', attrs: { language: 'js' }, content: [text('let n = 1\nreturn n')] },
  {
    type: 'paragraph',
    content: [text('示例'), { type: 'image', attrs: { src: '/uploads/pilot.png', alt: '原图' } }],
  },
  {
    type: 'bulletList',
    content: [
      {
        type: 'listItem',
        content: [paragraph('上层'), { type: 'bulletList', content: [item('下层')] }],
      },
    ],
  },
]

// One atomic transaction per user. Some transactions are invalid halfway through.
export async function edit(el, index) {
  const { state, view } = el.editor
  const tr = state.tr
  const positions = {}
  state.doc.descendants((node, pos) => {
    if (node.isText) positions[node.text] = pos
    if (['image', 'codeBlock', 'table', 'bulletList'].includes(node.type.name))
      positions[node.type.name] = pos
  })
  if (index === 0) {
    const table = state.doc.nodeAt(positions.table)
    const cell = state.schema.nodes.tableCell.createAndFill()
    // Insert a column at the right edge, from bottom to top.
    let end = positions.table + table.nodeSize - 1
    for (let i = table.childCount - 1; i >= 0; i--) {
      tr.insert(end - 1, cell)
      end -= table.child(i).nodeSize
    }
  } else if (index === 1) {
    tr.insertText('表格', positions['丙'])
  } else if (index === 2) {
    tr.setNodeAttribute(positions.codeBlock, 'language', 'ts')
    tr.insertText('// 注释\n', positions.codeBlock + 1)
  } else if (index === 3) {
    const pos = positions.image
    const image = state.doc.nodeAt(pos)
    tr.replaceWith(pos, pos + 1, image.type.create({ ...image.attrs, alt: '协作配图' }))
  } else {
    const pos = positions.bulletList
    const list = state.doc.nodeAt(pos)
    tr.insert(
      pos + list.nodeSize - 1,
      state.schema.nodeFromJSON({
        type: 'listItem',
        content: [{ type: 'paragraph', content: [{ type: 'text', text: '新增子项' }] }],
      }),
    )
  }
  view.dispatch(tr)
  return tr.steps.length
}

export function verifyRich(doc) {
  const [table, code, figure, list] = doc.content.slice(2)
  assert.equal(table.type, 'table')
  assert.deepEqual(
    table.content.map((r) => r.content.map((c) => c.content[0].content?.[0].text ?? '')),
    [
      ['甲', '乙', ''],
      ['表格丙', '丁', ''],
    ],
  )
  assert.equal(code.type, 'codeBlock')
  assert.equal(code.attrs.language, 'ts')
  assert.equal(code.content[0].text, '// 注释\nlet n = 1\nreturn n')
  assert.equal(figure.content[1].type, 'image')
  assert.equal(figure.content[1].attrs.src, '/uploads/pilot.png')
  assert.equal(figure.content[1].attrs.alt, '协作配图')
  const [parent, nested] = list.content[0].content
  assert.equal(parent.content[0].text, '上层')
  assert.equal(nested.type, 'bulletList')
  assert.deepEqual(
    nested.content.map((it) => it.content[0].content[0].text),
    ['下层', '新增子项'],
  )
}

export async function faults({ pages, synced, insert, submits, control }) {
  const owner = pages[0]
  await editor(owner).evaluate((el, blocks) => {
    const { state, view } = el.editor
    view.dispatch(
      state.tr.insert(
        state.doc.content.size,
        blocks.map((json) => state.schema.nodeFromJSON(json)),
      ),
    )
  }, fixture)
  await synced(1)
  const steps = await Promise.all(pages.map((page, i) => editor(page).evaluate(edit, i)))
  let version = 1 + steps.reduce((a, b) => a + b, 0)
  let doc = await synced(version)
  verifyRich(doc)
  await Promise.all(
    pages.map((page) =>
      editor(page)
        .locator('img[alt="协作配图"]')
        .evaluate((el) => el.decode()),
    ),
  )
  console.log('Table column + cell, code language + text, image, nested list verified', version)
  for (const service of ['blog', 'mysql']) {
    const file = (suffix) => join(control, service + '.' + suffix)
    const marker = '[' + service + ']'
    const expected = structuredClone(doc)
    expected.content[0].content[0].text = marker + expected.content[0].content[0].text
    const started = performance.now()
    await writeFile(file('request'), '')
    await until(() => existsSync(file('paused')), 'pause')
    const offset = submits.length
    await insert(owner, marker)
    const matching = () =>
      submits.slice(offset).filter((p) => JSON.stringify(p.steps).includes(marker))
    await until(() => matching().length, 'in-flight submit', 4500)
    await writeFile(file('sent'), '')
    await until(() => existsSync(file('restarted')), 'restart')
    doc = await synced(++version)
    assert.deepEqual(doc, expected)
    assert.equal(new Set(matching().map((p) => p.op)).size, 1)
    const recoveryMs = Math.round(performance.now() - started)
    const after = '[after-' + service + ']'
    await insert(pages[1], after)
    expected.content[0].content[0].text = after + expected.content[0].content[0].text
    doc = await synced(++version)
    assert.deepEqual(doc, expected)
    console.log(
      service,
      'recovery ms',
      recoveryMs,
      'submit attempts',
      matching().length,
      'post-recovery version',
      version,
    )
  }
  await Promise.all(pages.map((page) => page.reload()))
  assert.deepEqual(await synced(version), doc)
  console.log('Fresh snapshots verified on all five clients')
}

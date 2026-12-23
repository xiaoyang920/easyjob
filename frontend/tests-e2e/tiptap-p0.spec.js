import { test, expect } from '@playwright/test'
test.beforeEach(async ({ page }) => {
  await page.goto('/tests/probes/tiptap.html')
  await expect(page.locator('.ProseMirror')).toHaveCount(2)
})
async function converged(page) {
  const [left, right, doc] = await page.evaluate(() => {
    const r = window.probeRoom
    return [...r.editors.map((e) => e.getJSON()), r.doc]
  })
  expect(left).toEqual(doc)
  expect(right).toEqual(doc)
}
test('concurrent insert, stale version, selective undo and redo', async ({ page }) => {
  const result = await page.evaluate(() => {
    const r = window.probeRoom,
      [a, b] = r.editors
    a.commands.insertContentAt(7, 'A')
    b.commands.insertContentAt(7, 'B')
    const first = r.submit(a),
      stale = r.submit(b),
      retry = r.submit(b)
    r.deliver(a)
    const combined = a.getText()
    b.commands.undo()
    r.sync()
    const undone = a.getText()
    b.commands.redo()
    r.sync()
    return { first, stale, retry, combined, undone, redone: a.getText() }
  })
  expect(result).toMatchObject({ first: 'commit', stale: 'rebase', retry: 'commit' })
  expect(result.combined).toContain('A')
  expect(result.combined).toContain('B')
  expect(result.undone).toEqual(result.combined.replace('B', ''))
  expect(result.redone).toEqual(result.combined)
  await converged(page)
})
test('batched version counts steps and duplicate delivery is idle', async ({ page }) => {
  const stats = await page.evaluate(() => {
    const r = window.probeRoom,
      [a, b] = r.editors
    a.view.dispatch(a.state.tr.insertText('甲', 7).insertText('乙', 8).insertText('丙', 9))
    r.sync()
    r.deliver(b)
    r.sync()
    return [r.version, b.getText()]
  })
  expect(stats[0]).toBe(3)
  expect(stats[1]).toContain('甲乙丙')
  await converged(page)
})
for (const conflict of [false, true])
  test(
    'AI selection ' +
      (conflict ? 'rejects formatting conflict' : 'follows remote edit and can undo'),
    async ({ page }) => {
      const a = page.locator('article').first()
      await page.evaluate(() =>
        window.probeRoom.editors[0].commands.setTextSelection({ from: 7, to: 9 }),
      )
      await a.getByText('标记选区').click()
      await expect(a.locator('.target')).toHaveText('窗外')
      await page.evaluate((conflict) => {
        const r = window.probeRoom,
          b = r.editors[1]
        if (conflict) b.chain().setTextSelection({ from: 7, to: 9 }).toggleBold().run()
        else b.commands.insertContentAt(2, '早')
        r.sync()
      }, conflict)
      await a.locator('input').fill('屋外')
      await a.getByText('应用建议').click()
      await page.locator('#sync').click()
      if (conflict) {
        await expect(a.locator('strong')).toHaveText('窗外')
        await expect(a.locator('p')).not.toContainText('屋外')
      } else {
        await expect(a.locator('p')).toContainText('屋外')
        await a.getByText('撤销').click()
        await page.locator('#sync').click()
        await expect(a.locator('p')).toContainText('窗外')
        await expect(a.locator('h2')).toContainText('早')
      }
      await converged(page)
    },
  )
test('composition defers delivery until commit', async ({ page }) => {
  const b = page.locator('.ProseMirror').last()
  await b.click()
  await page.evaluate(() => window.probeRoom.editors[1].commands.setTextSelection(7))
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Input.imeSetComposition', { text: 'pin', selectionStart: 3, selectionEnd: 3 })
  expect(
    await page.evaluate(() => {
      const r = window.probeRoom
      r.editors[0].commands.insertContentAt(7, '远')
      return r.sync()
    }),
  ).toBe(false)
  await cdp.send('Input.insertText', { text: '拼' })
  await expect(b).toContainText('拼')
  await expect.poll(() => page.evaluate(() => window.probeRoom.sync())).toBe(true)
  await expect(b).toContainText('远')
  await expect(b).toContainText('拼')
  await converged(page)
})

test('deleting a paragraph cannot silently discard pending local text', async ({ page }) => {
  const result = await page.evaluate(() => {
    const r = window.probeRoom,
      [a, b] = r.editors
    b.commands.insertContentAt(8, '未确认')
    a.view.dispatch(a.state.tr.delete(6, a.state.doc.content.size))
    try {
      r.sync()
      return { saved: r.doc.content.some((n) => JSON.stringify(n).includes('未确认')) }
    } catch (err) {
      return { message: err.message, local: b.getText() }
    }
  })
  if (!result.saved) {
    expect(result.message).toContain('Rebase lost an edit')
    expect(result.local).toContain('未确认')
  } else await converged(page)
})

test('independent edits to nested list and code block rebase through the schema', async ({
  page,
}) => {
  const results = await page.evaluate(() => {
    const r = window.probeRoom,
      [a, b] = r.editors
    a.commands.insertContentAt(
      a.state.doc.content.size,
      '<ul><li>甲<ul><li>子项</li></ul></li></ul><pre><code class="language-java">int x;</code></pre>',
    )
    r.sync()
    let listPos, codePos
    a.state.doc.descendants((n, pos) => {
      if (n.text === '子项') listPos = pos
      if (n.text === 'int x;') codePos = pos
    })
    a.commands.insertContentAt(listPos, '新')
    b.commands.insertContentAt(codePos, 'final ')
    r.sync()
    return [a.getHTML(), b.getHTML()]
  })
  expect(results[0]).toEqual(results[1])
  expect(results[0]).toContain('新子项')
  expect(results[0]).toContain('final int x;')
  await converged(page)
})

test('table edits in distinct cells converge and personal undo preserves remote text', async ({
  page,
}) => {
  await page.evaluate(() => {
    const r = window.probeRoom
    r.editors[0].chain().focus('end').insertTable({ rows: 2, cols: 2, withHeaderRow: true }).run()
    r.sync()
  })
  const [a, b] = await page.locator('.ProseMirror').all()
  await a.locator('td').first().click()
  await page.keyboard.insertText('甲')
  await b.locator('td').last().click()
  await page.keyboard.insertText('乙')
  await page.locator('#sync').click()
  await converged(page)
  await expect(a.locator('td')).toHaveText(['甲', '乙'])
  await page.locator('article').last().getByText('撤销').click()
  await page.locator('#sync').click()
  await converged(page)
  await expect(a.locator('td')).toHaveText(['甲', ''])
})

async function setupTable(page) {
  await page.evaluate(() => {
    const r = window.probeRoom
    const [a] = r.editors
    a.commands.insertContentAt(
      a.state.doc.content.size,
      '<table><tr><th>标题</th><th>进度</th></tr><tr><td>初稿</td><td>待定</td></tr></table>',
    )
    r.sync()
    for (const e of r.editors) {
      let pos
      e.state.doc.descendants((node, at) => {
        if (node.text === '待定') pos = at
      })
      e.commands.setTextSelection(pos)
    }
  })
}

for (const axis of ['Row', 'Column']) {
  test(
    'inserting a table ' + axis + ' before a concurrent edit keeps its original cell',
    async ({ page }) => {
      await setupTable(page)
      const data = await page.evaluate((axis) => {
        const r = window.probeRoom,
          [a, b] = r.editors
        a.commands['add' + axis + 'Before']()
        b.commands.insertContent('仍')
        r.sync()
        return a.getText()
      }, axis)
      expect(data).toContain('仍待定')
      await expect(page.locator('.ProseMirror').first().locator('td').last()).toHaveText('仍待定')
      await converged(page)
    },
  )
  for (const deletionFirst of [true, false]) {
    test(
      'table ' +
        axis +
        ' deletion conflicts with another author typing in the same cell, deletion first ' +
        deletionFirst,
      async ({ page }) => {
        await setupTable(page)
        const data = await page.evaluate(
          ({ axis, deletionFirst }) => {
            const r = window.probeRoom
            const writer = r.editors[deletionFirst ? 1 : 0],
              other = r.editors[deletionFirst ? 0 : 1]
            writer.commands.insertContent('新增内容')
            other.commands['delete' + axis]()
            const version = r.version,
              pending = r.editors[1].getJSON()
            let conflict = false
            try {
              r.sync()
            } catch {
              conflict = true
            }
            return {
              conflict,
              writer: writer.getText(),
              confirmed: JSON.stringify(r.doc),
              pending,
              after: r.editors[1].getJSON(),
              version,
              head: r.version,
            }
          },
          { axis, deletionFirst },
        )
        expect(data.conflict).toBe(true)
        expect(data.writer).toContain('新增内容')
        expect(data.after).toEqual(data.pending)
        expect(data.head).toBeGreaterThan(data.version)
        if (!deletionFirst) expect(data.confirmed).toContain('新增内容')
      },
    )
  }
}

test('automatic sync shares a new table and preserves the peer edit across undo', async ({
  page,
}) => {
  const [left, right] = await page.locator('article').all()
  await page.getByLabel('自动同步').check()
  await left.getByRole('button', { name: '插入表格' }).click({ timeout: 3000 })
  await left.getByRole('button', { name: '3 行 2 列' }).click({ timeout: 3000 })
  await expect(right.locator('tr')).toHaveCount(3)
  await right.locator('td').first().click()
  await page.keyboard.insertText('周五')
  await expect(left.locator('td').first()).toHaveText('周五')
  await right.getByText('撤销').click()
  await expect(left.locator('td').first()).toHaveText('')
  await converged(page)
})

test('conflict freezes both copies and explicit restart uses the chosen document', async ({
  page,
}) => {
  await setupTable(page)
  await page.evaluate(() => {
    const [a, b] = window.probeRoom.editors
    a.commands.insertContent('重要文字')
    b.commands.deleteRow()
  })
  await page.locator('#sync').click()
  await expect(page.getByRole('alert')).toContainText('已暂停同步')
  await expect(page.locator('.ProseMirror[contenteditable=false]')).toHaveCount(2)
  const [left, right] = await page.locator('article').all()
  await expect(left.locator('td').last()).toHaveText('重要文字待定')
  await expect(right.locator('td')).toHaveCount(0)
  const downloading = page.waitForEvent('download', { timeout: 3000 })
  await left.getByText('导出').click()
  const file = await downloading
  expect(file.suggestedFilename()).toContain('甲')
  await left.getByText('用甲版重新开始').click()
  await expect(page.locator('.ProseMirror[contenteditable=true]')).toHaveCount(2)
  await expect(right.locator('td').last()).toHaveText('重要文字待定')
  await right.locator('td').last().click()
  await page.keyboard.insertText('恢复后')
  await page.locator('#sync').click()
  await expect(left.locator('td').last()).toContainText('恢复后')
  await converged(page)
})

test('undoing table creation cannot remove text later written by the other author', async ({
  page,
}) => {
  await setupTable(page)
  await page.evaluate(() => {
    const r = window.probeRoom
    r.editors[1].commands.insertContent('本周完成')
    r.sync()
  })
  await page.locator('article').first().getByText('撤销').click()
  await expect(page.locator('output')).toContainText('已阻止操作')
  await page.locator('#sync').click()
  await expect(page.locator('article').first().locator('td').last()).toHaveText('本周完成待定')
  await converged(page)
})

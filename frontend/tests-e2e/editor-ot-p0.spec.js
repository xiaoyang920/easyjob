// Isolated capability probe. No production hooks, OT server or live accounts.
import { test, expect } from '@playwright/test'
async function open(page, id) {
  await page.routeWebSocket('**/*', () => {})
  await page.addInitScript((id) => {
    localStorage.setItem('userId', id)
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: id, exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  }, id)
  await page.route('**/api/**', (route) =>
    route.fulfill({
      json: {
        code: 200,
        data: route.request().url().endsWith('/article/42/edit')
          ? {
              articleId: '42',
              title: '测试',
              content: '<p>甲乙</p>',
              status: 0,
              revisionId: 'r1',
              lockVersion: 1,
            }
          : [],
      },
    }),
  )
  // Expose only in the intercepted Vite response, using the same bundled Slate.
  await page.route('**/ArticleRichEditor.vue*', async (route) => {
    const r = await route.fetch(),
      s = await r.text()
    await route.fulfill({
      response: r,
      body: s.replace(
        /function handleCreated\(editor\)\s*\{/,
        (m) =>
          m +
          'window.probe={e:editor,T:SlateTransforms,E:SlateEditor,applyProposal,undoProposal,captureSnapshot};',
      ),
    })
  })
  await page.goto('/create-article?id=42')
  await expect(page.locator('[data-slate-editor]')).toContainText('甲乙')
  await page.evaluate(async () => {
    const { installTransactions } = await import('/src/editor/transactions.ts')
    window.probe.tx = installTransactions(
      window.probe.e,
      document.querySelector('[data-slate-editor]'),
    )
  })
  await page.evaluate(install)
}
function install() {
  const p = window.probe,
    { e, T, E } = p
  // One entry per UTF-16 unit. Only paragraphs, plain text and bold are supported.
  function snapshot() {
    return e.children.flatMap((n) => {
      if (n.type !== 'paragraph') throw Error(n.type)
      return [
        ...n.children.flatMap((l) => {
          if (
            typeof l.text !== 'string' ||
            Object.keys(l).some((k) => !['text', 'bold'].includes(k))
          )
            throw Error(JSON.stringify(l))
          return l.text.split('').map((c) => c + (l.bold ? 'B' : ''))
        }),
        '\n',
      ]
    })
  }
  function point(i) {
    for (const [row, n] of e.children.entries()) {
      for (const [col, l] of n.children.entries()) {
        if (i <= l.text.length) return { path: [row, col], offset: i }
        i -= l.text.length
      }
      i--
    }
    throw Error('bad offset ' + i)
  }
  const offset = (pt) =>
    e.children.slice(0, pt.path[0]).reduce((a, n, i) => a + E.string(e, [i]).length + 1, 0) +
    e.children[pt.path[0]].children.slice(0, pt.path[1]).reduce((a, l) => a + l.text.length, 0) +
    pt.offset
  const range = (i, j = i) => ({ anchor: point(i), focus: point(j) })
  const select = (i, j = i) => T.select(e, range(i, j))
  // Minimal single-span diff for this experiment, including a mark-only retain.
  function delta(a, b) {
    let i = 0,
      x = a.length,
      y = b.length
    while (i < x && i < y && a[i] === b[i]) i++
    if (i === x && i === y) return []
    while (x > i && y > i && a[x - 1] === b[y - 1]) {
      x--
      y--
    }
    const ops = i ? [{ retain: i }] : []
    const next = b.slice(i, y)
    if (
      next.length &&
      next.length === x - i &&
      next.every((v, k) => v[0] === a[i + k][0] && v.length === next[0].length)
    ) {
      ops.push({ retain: next.length, attributes: { bold: next[0].length === 2 ? true : null } })
    } else {
      if (next.length) {
        if (next.some((c) => c.length > 1)) throw Error('formatted insert unsupported')
        ops.push({ insert: next.join('') })
      }
      if (x > i) ops.push({ delete: x - i })
    }
    return ops
  }
  let base = snapshot(),
    composing = false
  const pending = []
  const root = document.querySelector('[data-slate-editor]')
  root.addEventListener('compositionstart', () => (composing = true))
  root.addEventListener('compositionend', () => (composing = false))
  function receive(ops) {
    if (composing) {
      pending.push(ops)
      return 'queued'
    }
    p.tx.run('remote', () => {
      let i = 0
      for (const op of ops) {
        if (op.insert) {
          for (const c of op.insert) {
            if (c === '\n')
              T.splitNodes(e, { at: point(i), always: true, match: (n) => n.type === 'paragraph' })
            else T.insertText(e, c, { at: point(i) })
            i += c.length
          }
        } else if (op.delete) T.delete(e, { at: range(i, i + op.delete) })
        else {
          if (op.attributes)
            T.setNodes(
              e,
              { bold: op.attributes.bold },
              {
                at: range(i, i + op.retain),
                match: (n) => typeof n.text === 'string',
                split: true,
              },
            )
          i += op.retain
        }
      }
    })
    base = snapshot()
  }
  Object.assign(p, {
    snapshot,
    select,
    receive,
    pending,

    take() {
      const now = snapshot(),
        ops = delta(base, now)
      base = now
      return ops
    },
    state() {
      return {
        doc: snapshot(),
        html: e.getHtml(),
        caret: e.selection && offset(e.selection.focus),
        undos: e.history.undos.length,
        redos: e.history.redos.length,
        composing,
      }
    },
  })
}
const state = (page) => page.evaluate(() => window.probe.state())
const send = async (page, ops) => page.evaluate((ops) => window.probe.receive(ops), ops)
const take = (page) => page.evaluate(() => window.probe.take())
async function check(a, b, label, expected) {
  const left = await state(a)
  expect(left.html).toBe(expected)
  await expect.poll(async () => (await state(b)).html).toBe(expected)
  expect((await state(b)).doc).toEqual(left.doc)
  for (const page of [a, b]) {
    expect(await take(page)).toEqual([])
    expect((await state(page)).undos).toBeLessThanOrEqual(100)
    await expect(page.locator('[data-slate-editor]')).toHaveText(
      left.doc
        .map((c) => c[0])
        .join('')
        .replaceAll('\n', ''),
    )
  }
  console.log(label, expected)
}
test('P0 two Vue editors exchange limited Deltas', async ({ browser }) => {
  const a = await browser.newPage(),
    b = await browser.newPage()
  const errors = []
  for (const page of [a, b]) page.on('pageerror', (err) => errors.push(err.message))
  try {
    await Promise.all([open(a, '7'), open(b, '8')])
    const focus = async (page, i) => {
      await page.locator('[data-slate-editor]').click()
      await page.evaluate((i) => window.probe.select(i), i)
    }
    await focus(b, 2)
    await focus(a, 1)
    await a.keyboard.insertText('中😀')
    const first = await take(a)
    expect(first).toEqual([{ retain: 1 }, { insert: '中😀' }])
    await send(b, first)
    await check(a, b, 'unicode', '<p>甲中😀乙</p>')
    expect((await state(b)).caret).toBe(5)
    await a.evaluate(() => {
      const { select, E, e } = window.probe
      select(1, 2)
      E.addMark(e, 'bold', true)
    })
    await send(b, await take(a))
    await check(a, b, 'bold', '<p>甲<strong>中</strong>😀乙</p>')
    await a.evaluate(() => {
      const { select, E, e } = window.probe
      select(1, 2)
      E.removeMark(e, 'bold')
    })
    await send(b, await take(a))
    await check(a, b, 'unbold', '<p>甲中😀乙</p>')
    await focus(b, 4)
    await b.keyboard.press('Enter')
    await send(a, await take(b))
    await check(a, b, 'split', '<p>甲中😀</p><p>乙</p>')
    await b.keyboard.press('Backspace')
    await send(a, await take(b))
    await check(a, b, 'merge', '<p>甲中😀乙</p>')

    // Real CDP composition events. Only handle a concurrent pair of plain inserts.
    const insertPair = (left, right) => {
      const pos = (op) => op[0].retain || 0
      const shift = (op, by) => {
        const value = op.at(-1).insert
        if (!value || op.length > 2) throw Error('expected one insert')
        const i = pos(op) + by
        return [...(i ? [{ retain: i }] : []), { insert: value }]
      }
      const leftFirst = pos(left) <= pos(right)
      return [
        shift(left, leftFirst ? 0 : right.at(-1).insert.length),
        shift(right, leftFirst ? left.at(-1).insert.length : 0),
      ]
    }
    await focus(a, 1)
    await a.keyboard.insertText('远')
    const remote = await take(a)
    await focus(b, 1)
    const cdp = await b.context().newCDPSession(b)
    await cdp.send('Input.imeSetComposition', { text: 'pin', selectionStart: 3, selectionEnd: 3 })
    expect((await state(b)).composing).toBe(true)
    expect(await send(b, remote)).toBe('queued')
    await cdp.send('Input.insertText', { text: '拼' })
    await expect.poll(async () => (await state(b)).composing).toBe(false)
    const local = await take(b)
    expect(local).toEqual([{ retain: 1 }, { insert: '拼' }])
    const queued = await b.evaluate(() => window.probe.pending.shift())
    const [toB, toA] = insertPair(queued, local)
    await send(b, toB)
    await send(a, toA)
    await check(a, b, 'composition plus concurrent insert', '<p>甲远拼中😀乙</p>')
    expect((await state(b)).caret).toBe(3)
    await expect
      .poll(() =>
        b.evaluate(() => {
          const s = getSelection()
          return s.focusNode.textContent.slice(0, s.focusOffset)
        }),
      )
      .toBe('甲远拼')
    await b.keyboard.press('Meta+z')
    await send(a, await take(b))
    await check(a, b, 'selective undo', '<p>甲远中😀乙</p>')
    const capture = () =>
      a.evaluate(() => {
        const { captureSnapshot, e } = window.probe
        captureSnapshot('test', {
          range: { anchor: { path: [0, 0], offset: 2 }, focus: { path: [0, 0], offset: 3 } },
          selection: '中',
          html: e.getHtml(),
        })
      })
    const proposal = () =>
      a.evaluate(() => {
        const p = window.probe
        const result = p.applyProposal(
          { target: 'selection', id: 't', before: '中', after: '改' },
          'test',
        )
        const native = p.e.history.undos.length

        return { result, native }
      })
    await capture()
    await focus(b, 0)
    await b.keyboard.insertText('前')
    await send(a, await take(b))
    const beforeAI = (await state(a)).undos
    const changed = await proposal()
    expect(changed.native).toBe(beforeAI + 1)
    expect(changed.result.ok).toBe(true)
    await send(b, await take(a))
    await check(a, b, 'AI tracked selection', '<p>前甲远改😀乙</p>')
    await a.evaluate(() => {
      const { captureSnapshot, e } = window.probe
      captureSnapshot('test', {
        range: { anchor: { path: [0, 0], offset: 3 }, focus: { path: [0, 0], offset: 4 } },
        selection: '改',
        html: e.getHtml(),
      })
    })
    await b.evaluate(() => {
      const { select, T, e } = window.probe
      select(3, 4)
      T.insertText(e, '新')
    })
    await send(a, await take(b))
    const conflict = await a.evaluate(() =>
      window.probe.applyProposal(
        { target: 'selection', id: 'u', before: '改', after: '错' },
        'test',
      ),
    )
    expect(conflict.ok).toBe(false)
    await check(a, b, 'AI conflict', '<p>前甲远新😀乙</p>')
    await focus(b, 7)
    await b.evaluate(() => {
      const data = new DataTransfer()
      data.setData('text/plain', '粘贴')
      document
        .querySelector('[data-slate-editor]')
        .dispatchEvent(
          new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }),
        )
    })
    await expect(b.locator('[data-slate-editor]')).toContainText('粘贴')
    await send(a, await take(b))
    await check(a, b, 'paste', '<p>前甲远新😀乙粘贴</p>')
    // Alternating local/remote transactions, with Vue updates in between.
    for (let n = 0; n < 100; n++) {
      const [from, to] = n % 2 ? [a, b] : [b, a]
      await from.evaluate(() => {
        const { e, T, E } = window.probe
        T.insertText(e, '字', { at: E.end(e, []) })
      })
      await send(to, await take(from))
    }
    await check(a, b, '100 alternations', '<p>前甲远新😀乙粘贴' + '字'.repeat(100) + '</p>')
    expect(errors).toEqual([])
  } finally {
    await Promise.all([a.close(), b.close()])
  }
})

test('P0 HTML to Delta to live Slate and back without native HTML normalization', async ({
  page,
}) => {
  await open(page, '7')
  const samples = [
    '<pre><code>正文</code></pre><p></p>',
    '<h2>只有标题</h2>',
    '<ul><li>仅有列表</li></ul>',
    '<pre><code>最后一行</code></pre>',
    '<h1>首页😀</h1><h2>二<strong>加粗</strong></h2><h3>三</h3><h4>四</h4><h5>五</h5><p>结束</p>',
    '<ol><li>甲</li><li>乙<ul><li>嵌套<strong>中文</strong></li><li>二</li></ul></li><li>末尾</li></ol><ul><li>项目</li></ul><p>结束</p>',
    '<pre><code class="language-java">  if (a &lt; b &amp;&amp; b &gt; c) {\n\n\treturn;\n}\n</code></pre><pre><code class="language-java">单独一块</code></pre><pre><code></code></pre><p>结束</p>',
    '<h2>示例</h2><ul><li>项目</li></ul><pre><code class="language-c++">int a = 1;\n</code></pre><p>结束</p>',
  ]
  for (const html of samples) {
    const result = await page.evaluate(async (html) => {
      const c = await import('/src/editor/blockCodec.ts')
      const { e, T, E, tx } = window.probe
      const source = c.parseBlocks(html)
      const ops = c.encodeBlocks(source)
      const nodes = c.decodeBlocks(JSON.parse(JSON.stringify(ops)))
      tx.run('init', () =>
        E.withoutNormalizing(e, () => {
          T.deselect(e)
          for (let i = e.children.length - 1; i >= 0; i--) T.removeNodes(e, { at: [i] })
          T.insertNodes(e, nodes, { at: [0] })
        }),
      )
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
      const documentBlocks = c.trackBlockDocument(source, e.children)
      const live = documentBlocks(e.children)
      const actual = c.encodeBlocks(live)
      const output = c.renderBlocks(c.decodeBlocks(actual))
      // Edit a real leaf, including code text, and check the undo and redo
      // through the same serialization path used by the round trip.
      const serialize = () =>
        c.renderBlocks(c.decodeBlocks(c.encodeBlocks(documentBlocks(e.children))))
      tx.run('local', () => T.insertText(e, '修改', { at: E.start(e, [0]) }))
      const edited = serialize()
      e.undo()
      const restored = serialize()
      e.redo()
      const redone = serialize()
      e.undo()
      return {
        edited,
        restored,
        redone,
        source,
        ops,
        actual,
        output,
        live,
        again: c.encodeBlocks(c.parseBlocks(output)),
        count: e.history.undos.length,
      }
    }, html)
    expect(result.edited).toContain('修改')
    expect(result.restored).toEqual(html)
    expect(result.redone).toEqual(result.edited)
    expect(result.live).toEqual(result.source)
    expect(result.actual).toEqual(result.ops)
    expect(result.output).toEqual(html)
    expect(result.again).toEqual(result.ops)
    expect(result.count).toBe(0)
  }
  const rejected = await page.evaluate(async () => {
    const c = await import('/src/editor/blockCodec.ts')
    return [
      '<h6>6</h6>',
      '<ol start="3"><li>x</li></ol>',
      '<pre><code class="language-go"><span>foo</span></code></pre>',
    ].map((h) => {
      try {
        c.parseBlocks(h)
        return false
      } catch {
        return true
      }
    })
  })
  expect(rejected).toEqual([true, true, true])
})
test('P0 history isolation, remote insert, multi undo, redo and branching', async ({ page }) => {
  await open(page, '7')
  const root = page.locator('[data-slate-editor]')
  await root.click()
  await page.evaluate(() => window.probe.select(1))
  await page.keyboard.insertText('A')
  await page.keyboard.insertText('B')
  await send(page, [{ insert: '远' }])
  await expect(root).toHaveText('远甲AB乙')
  expect((await state(page)).undos).toBe(2)
  await page.keyboard.press('Control+z')
  await expect(root).toHaveText('远甲A乙')
  await page.locator('.toolbar [data-menu-key="undo"]').click()
  await expect(root).toHaveText('远甲乙')
  await page.locator('.toolbar [data-menu-key="redo"]').click()
  await expect(root).toHaveText('远甲A乙')
  await root.evaluate((el) =>
    el.dispatchEvent(
      new InputEvent('beforeinput', { inputType: 'historyRedo', bubbles: true, cancelable: true }),
    ),
  )
  await expect(root).toHaveText('远甲AB乙')
  await page.evaluate(() => window.probe.e.undo())
  await page.evaluate(() => {
    const { select, T, e } = window.probe
    select(3)
    T.insertText(e, '新')
  })
  expect((await state(page)).redos).toBe(0)
  await expect(root).toHaveText('远甲A新乙')
})
test('P0 AI and slash commands each own one undo batch', async ({ page }) => {
  await open(page, '7')
  const root = page.locator('[data-slate-editor]')
  await root.click()
  const result = await page.evaluate(() => {
    const p = window.probe
    p.select(0, 1)
    p.captureSnapshot('snap', { range: p.e.selection, selection: '甲', html: p.e.getHtml() })
    const change = p.applyProposal(
      { target: 'selection', id: 'c', before: '甲', after: '新词' },
      'snap',
    )
    const size = p.e.history.undos.length
    const undo = p.undoProposal('c')
    return { change, undo, size }
  })
  expect(result).toMatchObject({ change: { ok: true }, undo: { ok: true }, size: 1 })
  await expect(root).toHaveText('甲乙')
  await page.keyboard.press('Meta+Shift+z')
  await expect(root).toHaveText('新词乙')
  await page.evaluate(() => window.probe.select(3))
  await page.keyboard.press('Enter')
  await page.keyboard.type('/h2')
  await expect(page.getByRole('listbox', { name: '插入块' })).toBeVisible()
  const before = await page.evaluate(() => window.probe.e.history.undos.length)
  await page.keyboard.press('Enter')
  await expect(root.locator('h2')).toHaveCount(1)
  expect(await page.evaluate(() => window.probe.e.history.undos.length)).toBe(before + 1)
  await page.keyboard.press('Meta+z')
  await expect(root).toContainText('/h2')
  await page.keyboard.press('Meta+Shift+z')
  await expect(root.locator('h2')).toHaveCount(1)
})

test('P0 remote rebase keeps redo and fences overlapping undo', async ({ page }) => {
  await open(page, '7')
  const root = page.locator('[data-slate-editor]')
  await root.click()
  await page.evaluate(() => window.probe.select(1))
  await page.keyboard.insertText('AB')
  await page.keyboard.press('ControlOrMeta+z')
  await send(page, [{ insert: '远' }])
  expect((await state(page)).redos).toBe(1)
  await page.keyboard.press('ControlOrMeta+Shift+z')
  await expect(root).toHaveText('远甲AB乙')
  await send(page, [{ retain: 3 }, { insert: '插' }])
  expect((await state(page)).undos).toBe(0)
  await page.keyboard.press('ControlOrMeta+z')
  await expect(root).toHaveText('远甲A插B乙')
  await page.evaluate(() => window.probe.tx.dispose())
  await page.keyboard.insertText('复')
  await expect(root).toContainText('复')
  await page.evaluate(() => window.probe.e.undo())
  await expect(root).toHaveText('远甲A插B乙')
})

test('P0 code identity survives line deletion, language changes and adjacent blocks', async ({
  page,
}) => {
  await open(page, '7')
  const result = await page.evaluate(async () => {
    const c = await import('/src/editor/blockCodec.ts')
    const line = (text, id, lang = 'java') => [
      { insert: text },
      { insert: '\n', attributes: { 'code-block': lang, blockId: id } },
    ]
    const first = line('a', 'left')
    const ops = [
      ...first,
      ...line('b', 'left'),
      ...line('c', 'right'),
      ...line('d', 'right', 'go'),
      { insert: '正文' },
      { insert: '\n' },
      ...line('末行', 'last'),
    ]
    const decoded = c.decodeBlocks(ops)
    const html = c.renderBlocks(decoded)
    const shortened = c.decodeBlocks([...first, { insert: '正文' }, { insert: '\n' }])
    const { tx, e, T } = window.probe
    tx.run('local', () =>
      T.insertNodes(
        e,
        { type: 'pre', children: [{ type: 'code', language: 'js', children: [{ text: 'x' }] }] },
        { at: [0] },
      ),
    )
    const id = e.children[0].blockId
    e.undo()
    e.redo()
    const { blockId } = e.children[0]
    tx.run('local', () => T.insertText(e, '\ny', { at: { path: [0, 0, 0], offset: 1 } }))
    return {
      id,
      blockId,
      lines: c
        .encodeBlocks([e.children[0]])
        .filter((o) => o.attributes)
        .map((o) => o.attributes.blockId),
      texts: decoded.filter((n) => n.type === 'pre').map((n) => n.children[0].children[0].text),
      short: shortened.map((b) => b.type),
      ops,
      again: c.encodeBlocks(c.parseBlocks(html)),
    }
  })
  expect(result.texts).toEqual(['a\nb', 'c', 'd', '末行'])
  expect(result.short).toEqual(['pre', 'paragraph'])
  expect(result.again).toEqual(result.ops)
  expect(result.id).toBeTruthy()
  expect(result.blockId).toBe(result.id)
  expect(result.lines).toEqual([result.id, result.id])
})

test('P0 orphaned lists project safely and retain wire indent after edits', async ({ page }) => {
  await open(page, '7')
  const result = await page.evaluate(async () => {
    const c = await import('/src/editor/blockCodec.ts')
    const { tx, e, T, E } = window.probe
    const ops = [2, 8, 1, 0, 4].flatMap((indent, i) => [
      { insert: String(i) },
      { insert: '\n', attributes: { list: i === 2 ? 'ordered' : 'bullet', indent } },
    ])
    const rows = c.decodeBlocks(ops)
    const html = c.renderBlocks(rows)
    tx.run('init', () =>
      E.withoutNormalizing(e, () => {
        T.removeNodes(e, { at: [0] })
        T.insertNodes(e, rows, { at: [0] })
      }),
    )
    tx.run('local', () => T.insertText(e, '修改', { at: E.start(e, [1]) }))
    const levels = () =>
      c
        .encodeBlocks(e.children)
        .filter((o) => o.attributes)
        .map((o) => o.attributes.indent)
    const after = levels()
    tx.run('local', () => T.setNodes(e, { level: 0 }, { at: [1] }))
    const explicit = levels()
    tx.run('local', () => T.setNodes(e, { level: 1 }, { at: [1] }))
    const returned = levels()
    e.undo()
    e.undo()
    return {
      projected: rows.map((n) => n.level),
      after,
      explicit,
      returned,
      restored: levels(),
      ops,
      again: c.encodeBlocks(c.parseBlocks(html)),
    }
  })
  expect(result.projected).toEqual([0, 1, 1, 0, 1])
  expect(result.after).toEqual([2, 8, 1, 0, 4])
  expect(result.explicit).toEqual([2, 0, 1, 0, 4])
  expect(result.returned).toEqual([2, 1, 1, 0, 4])
  expect(result.restored).toEqual(result.after)
  expect(result.again).toEqual(result.ops)
})

test('P0 nested transactions execute exactly once and expose undo/redo batches', async ({
  page,
}) => {
  await open(page, '7')
  const r = await page.evaluate(async () => {
    const { installTransactions, groupEdits } = await import('/src/editor/transactions.ts')
    const { e, T, tx } = window.probe
    tx.dispose()
    const events = []
    const controller = installTransactions(
      e,
      document.querySelector('[data-slate-editor]'),
      (direction, batch) => events.push([direction, batch.map((op) => [op.type, op.text])]),
    )
    const put = (text) => T.insertText(e, text, { at: { path: [0, 0], offset: 1 } })
    let mixed = false
    const batch = controller.run('ai', () => {
      put('A')
      groupEdits(e, 'ai', () => put('B'))
      try {
        controller.run('remote', () => put('X'))
      } catch (err) {
        mixed = err.message.includes('Conflicting')
      }
    })
    const after = e.getHtml(),
      size = e.history.undos.length
    e.undo()
    const restored = e.getHtml()
    e.undo()
    e.redo()
    return { after, size, restored, redo: e.getHtml(), events, mixed, len: batch.length }
  })
  expect(r).toMatchObject({
    after: '<p>甲BA乙</p>',
    size: 1,
    restored: '<p>甲乙</p>',
    redo: '<p>甲BA乙</p>',
    mixed: true,
    len: 2,
  })
  expect(r.events).toEqual([
    [
      'undo',
      [
        ['remove_text', 'B'],
        ['remove_text', 'A'],
      ],
    ],
    [
      'redo',
      [
        ['insert_text', 'A'],
        ['insert_text', 'B'],
      ],
    ],
  ])
})
test('P0 invalid block IDs and out-of-range list levels fail closed', async ({ page }) => {
  await open(page, '7')
  expect(
    await page.evaluate(async () => {
      const c = await import('/src/editor/blockCodec.ts')
      return [
        { list: 'bullet', indent: 9 },
        { list: 'ordered', indent: -1 },
        { 'code-block': 'java', end: true },
        { 'code-block': 'java', blockId: '' },
      ].every((attributes) => {
        try {
          c.decodeBlocks([{ insert: '\n', attributes }])
          return false
        } catch {
          return true
        }
      })
    }),
  ).toBe(true)
})

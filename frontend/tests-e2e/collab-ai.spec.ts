import { test, expect, type Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import { liveSuggestion } from '../tests/probes/collab-model.mjs'
import type { EditorProposal } from '../src/utils/editorTools'
import { schema } from '../src/editor/tiptap/schema'
import { applyBatch } from '../src/collab/validate'

type ModelReply = { reply: string; edits: EditorProposal[] }
const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
const digest = (doc: string) => createHash('sha256').update(doc).digest('hex')
const replace = (from: number, to: number, text: string) => ({
  stepType: 'replace',
  from,
  to,
  slice: { content: [{ type: 'text', text }] },
})
test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'requires the internal pilot')
test.use({ actionTimeout: 5000, viewport: { width: 1500, height: 920 } })
async function open(
  page: Page,
  role = 'OWNER',
  target = 'selection',
  codeBlock = false,
  after = '改写结果',
  original = '原文',
  question = '润色',
) {
  let doc = JSON.stringify(
    schema
      .node('doc', null, [
        schema.node('paragraph', null, schema.text('私密段落')),
        schema.node('paragraph', null, schema.text('原文')),
        codeBlock
          ? schema.node('codeBlock', null, schema.text(original))
          : schema.node('paragraph', null, schema.text(original, [schema.mark('bold')])),
      ])
      .toJSON(),
  )
  const initial = digest(doc)
  const changes: any[] = [],
    requests: any[] = []
  let head = 0,
    queued: unknown[] | undefined
  let signal!: (packet: object) => void
  let reply!: (result?: ModelReply) => void
  const gate = new Promise<ModelReply | undefined>((resolve) => {
    reply = resolve
  })
  await page.addInitScript(() => {
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 })) + '.test',
    )
    localStorage.setItem('userId', '7')
  })
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    signal = (packet) => socket.send(JSON.stringify(packet))
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      const common = { user: '7', role, schema: 3 }
      if (req.type === 'submit' || (req.type === 'pull' && queued)) {
        const own = req.type === 'submit'
        const steps = own ? req.steps : queued!
        queued = undefined
        if (own) changes.push(req)
        const base = head
        head += steps.length
        doc = JSON.stringify(applyBatch(JSON.parse(doc), steps))
        signal({
          ...common,
          type: 'commit',
          client: own ? req.client : 'peer',
          author: own ? '7' : '8',
          op: req.op,
          base,
          head,
          version: head,
          steps: JSON.stringify(steps),
          hash: digest(doc),
        })
      } else if (req.type === 'pull')
        signal({
          ...common,
          type: req.base < 0 ? 'snapshot' : 'ready',
          doc,
          head,
          hash: digest(doc),
        })
    })
  })
  await page.route('**/api/**', async (route) => {
    const req = route.request(),
      path = new URL(req.url()).pathname
    let data: any = []
    if (path.endsWith('/collab/access')) data = true
    if (path.endsWith('/collab/' + session + '/settings')) data = { title: '协作文档' }
    if (path.endsWith('/user/space/7')) data = { status: 1, role: 0 }
    if (path.endsWith('/agent/run-overview')) data = { items: [] }
    if (path.endsWith('/agent/chat/stream')) {
      const input = req.postDataJSON()
      requests.push(input)
      const answer = await gate
      const s = input.editorContext
      const proposal = {
        id: 'b'.repeat(64),
        documentId: s.document_id,
        snapshotId: s.snapshot_id,
        target,
        before: s.selection,
        after,
        format: target === 'body' ? 'markdown' : 'text',
        explanation: '修改示例',
      }
      const events = [
        '__CONV_ID__:123',
        '__RUN_ID__:ai-collab',
        '__REPLY__:' + JSON.stringify({ content: answer?.reply ?? '建议已准备好' }),
        '__EDITOR_EDITS__:' + JSON.stringify(answer?.edits ?? [proposal]),
        '[DONE]',
      ]
      return route.fulfill({
        contentType: 'text/event-stream',
        body: events.map((s) => 'data:' + s + '\n\n').join(''),
      })
    }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/collab/' + session)
  const root = page.locator('.ProseMirror')
  const panel = page.locator('#writing-ai-panel')
  const apply = panel.getByRole('button', { name: '应用修改', exact: true })
  const status = page.locator('output').first()
  await expect(status).toHaveAttribute('data-version', '0', { timeout: 15000 })
  async function start() {
    await expect(page.getByRole('button', { name: '引用给 AI' })).toHaveCount(0)
    await root.locator(codeBlock ? 'pre code' : 'strong').evaluate((el) => {
      el.closest<HTMLElement>('[contenteditable]')!.focus()
      const r = document.createRange()
      r.selectNodeContents(el)
      window.getSelection()!.removeAllRanges()
      window.getSelection()!.addRange(r)
      document.dispatchEvent(new Event('selectionchange'))
    })
    await expect(
      page
        .getByRole('toolbar', { name: '协作正文格式' })
        .getByRole('button', { name: '引用给 AI' }),
    ).toHaveCount(0)
    await page.locator('.selection-actions').getByRole('button', { name: '引用给 AI' }).click()
    await expect(root.locator('.collab-ai-selection')).toHaveText(original)
    await panel.getByRole('textbox', { name: '消息内容' }).fill(question)
    await panel.getByRole('button', { name: '发送消息', exact: true }).click()
    await expect.poll(() => requests.length).toBe(1)
    expect(requests[0].editorContext).toMatchObject({
      document_id: session,
      selection: original,
      collaboration: { version: 0, hash: initial, code_block: codeBlock },
      body_replaceable: false,
      content_complete: false,
      content: '',
    })
    expect(JSON.stringify(requests[0])).not.toContain('私密段落')
    expect(requests[0].message).toBe(question)
    return requests[0]
  }
  async function peer(steps: unknown[]) {
    queued = steps
    const version = head + steps.length
    signal({ type: 'changed' })
    await expect(status).toHaveAttribute('data-version', String(version))
  }
  return { start, peer, reply, signal, changes, root, apply, status, panel }
}

test('a heading affects only the selected soft line and syncs as one undoable edit', async ({
  page,
}) => {
  const a = await open(page)
  const lines = ['一', '二', '三', '四', '五', '第六行', '七']
  const content = lines.flatMap((text, i) => [
    ...(i ? [{ type: 'hardBreak' }] : []),
    { type: 'text', text },
  ])
  await a.peer([{ stepType: 'replace', from: 1, to: 5, slice: { content } }])
  await a.root.evaluate((el: any) => {
    el.editor.view.focus()
    el.editor.commands.setTextSelection({ from: 11, to: 14 })
  })
  await page.getByLabel('段落样式').selectOption('2')
  await expect(a.root.locator('h2')).toHaveText('第六行')
  await expect(a.root.locator('p').first()).toHaveText('一二三四五')
  await expect(a.root.locator('p').nth(1)).toHaveText('七')
  await expect(a.status).toHaveAttribute('data-version', '4')
  expect(a.changes).toHaveLength(1)
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  await expect(a.status).toHaveAttribute('data-version', '7')
  await expect(a.root.locator('h2')).toHaveCount(0)
  await expect(a.root.locator('p').first().locator('br')).toHaveCount(6)
  await expect(a.root.locator('p').first()).toHaveText(lines.join(''))
})

test('peer caret follows text changes through delayed presence and clears on departure', async ({
  page,
}) => {
  const a = await open(page)
  const peer = { user: '8', name: '同事', anchor: 3, head: 3, version: 0 }
  const caret = a.root.locator('.peer-caret[data-user="8"]')
  const position = () =>
    caret.evaluate((el) => {
      const range = document.createRange()
      range.selectNodeContents(el.closest('p')!)
      range.setEndBefore(el)
      return range.toString()
    })
  a.signal({ type: 'presence', peers: [peer] })
  await expect(caret).toHaveCount(1)
  expect(await position()).toBe('私密')
  await a.peer([replace(1, 1, '前缀')])
  await expect(caret).toHaveCount(1)
  expect(await position()).toBe('前缀私密')
  a.signal({ type: 'presence', peers: [peer, { ...peer, user: '9', version: 1 }] })
  await expect(a.root.locator('.peer-caret')).toHaveCount(2)
  expect(await position()).toBe('前缀私密')
  a.signal({ type: 'presence', peers: [] })
  await expect(a.root.locator('.peer-caret')).toHaveCount(0)
  await expect(a.status).toHaveText('已同步')
})

test('only the author can use AI; selection shifts with the peer, applies once and undoes as a new step', async ({
  page,
}) => {
  const a = await open(page)
  await a.start()
  await a.peer([replace(1, 1, '前缀'), replace(13, 13, '左'), replace(16, 16, '右')])
  await expect(a.root.locator('.collab-ai-selection')).toHaveText('原文')
  a.reply()
  await expect(a.apply).toBeVisible()
  expect(a.changes).toHaveLength(0)
  await a.apply.click()
  await expect(a.status).toHaveAttribute('data-version', '4')
  await expect(a.root.locator('p')).toHaveText(['前缀私密段落', '原文', '左改写结果右'])
  await expect(a.root.locator('strong')).toHaveText('改写结果')
  expect(a.changes).toHaveLength(1)
  expect(a.changes[0].steps).toMatchObject([{ from: 14, to: 16 }])
  await a.panel.getByRole('button', { name: '撤销本次修改' }).click()
  await expect(a.status).toHaveAttribute('data-version', '5')
  await expect(a.root.locator('p')).toHaveText(['前缀私密段落', '原文', '左原文右'])
  expect(a.changes).toHaveLength(2)
})
for (const [kind, steps] of Object.entries({
  text: [replace(12, 12, '新')],
  deleteParagraph: [{ stepType: 'replace', from: 10, to: 14 }],
  mark: [{ stepType: 'addMark', from: 11, to: 13, mark: { type: 'italic' } }],
  retyped: [
    { stepType: 'replace', from: 11, to: 13 },
    replace(11, 11, '原文'),
    { stepType: 'addMark', from: 11, to: 13, mark: { type: 'bold' } },
  ],
  style: [{ stepType: 'attr', pos: 10, attr: 'alignment', value: 'center' }],
})) {
  test('reject stale AI after peer changes ' + kind, async ({ page }) => {
    const a = await open(page)
    await a.start()
    await a.peer(steps)
    a.reply()
    await expect(a.panel).toContainText('选区已变化')
    if (kind === 'text') await expect(a.panel).toContainText('当前 · 原新文')
    await a.apply.click()
    await expect(a.panel).toContainText('已保留最新内容')
    await expect(a.root).not.toContainText('改写结果')
    expect(a.changes).toHaveLength(0)
  })
}
for (const role of ['EDITOR', 'VIEWER'])
  test('no selection sharing for ' + role, async ({ page }) => {
    await open(page, role)
    await expect(page.getByRole('button', { name: /问 AI|引用给 AI/ })).toHaveCount(0)
  })
test('a multiline response from an older agent cannot split a paragraph', async ({ page }) => {
  const a = await open(page, 'OWNER', 'selection', false, '第一段\r\n第二段')
  await a.start()
  a.reply()
  await a.apply.click()
  await expect(a.panel).toContainText('单段替换文字')
  await expect(a.root.locator('strong')).toHaveText('原文')
  expect(a.changes).toHaveLength(0)
})
test('a code selection can become multiple lines inside the same block', async ({ page }) => {
  const after = 'if ok:\n    run()'
  const a = await open(page, 'OWNER', 'selection', true, after)
  await a.start()
  a.reply()
  await a.apply.click()
  await expect(a.status).toHaveAttribute('data-version', '1')
  await expect(a.root.locator('pre code')).toHaveJSProperty('textContent', after)
  expect(a.changes).toHaveLength(1)
  await a.panel.getByRole('button', { name: '撤销本次修改' }).click()
  await expect(a.status).toHaveAttribute('data-version', '2')
  await expect(a.root.locator('pre code')).toHaveText('原文')
})
test('refuse a whole-body response', async ({ page }) => {
  const a = await open(page, 'OWNER', 'body')
  await a.start()
  a.reply()
  await a.apply.click()
  await expect(a.panel).toContainText('不匹配')
  expect(a.changes).toHaveLength(0)
})
test('do not apply during review drain', async ({ page }) => {
  const a = await open(page)
  await a.start()
  a.signal({ type: 'drain', nonce: 'waiting' })
  await expect(a.root).toHaveAttribute('contenteditable', 'false')
  a.reply()
  await a.apply.click()
  await expect(a.panel).toContainText('请等待作者端同步')
  expect(a.changes).toHaveLength(0)
  a.signal({ type: 'resume', nonce: 'waiting' })
  await expect(a.status).toHaveAttribute('data-version', '0')
  await a.apply.click()
  await expect(a.status).toHaveAttribute('data-version', '1')
  expect(a.changes).toHaveLength(1)
})
test('reopening the same selection keeps the pending suggestion', async ({ page }) => {
  const a = await open(page)
  await a.start()
  a.reply()
  await expect(a.apply).toBeVisible()
  await page.getByRole('button', { name: '收起 AI 写作助手' }).click()
  await page.locator('.tools .ask').click()
  await a.apply.click()
  await expect(a.status).toHaveAttribute('data-version', '1')
  await expect(a.root.locator('strong')).toHaveText('改写结果')
})
test('reselecting another identical passage invalidates the earlier suggestion', async ({
  page,
}) => {
  const a = await open(page)
  await a.start()
  await a.root
    .locator('p')
    .nth(1)
    .evaluate((el) => {
      el.closest<HTMLElement>('[contenteditable]')!.focus()
      const range = document.createRange()
      range.selectNodeContents(el)
      window.getSelection()!.removeAllRanges()
      window.getSelection()!.addRange(range)
      document.dispatchEvent(new Event('selectionchange'))
    })
  await page.locator('.tools .ask').click()
  await expect(a.root.locator('p').nth(1).locator('.collab-ai-selection')).toHaveText('原文')
  a.reply()
  await a.apply.click()
  await expect(a.panel).toContainText('不匹配')
  expect(a.changes).toHaveLength(0)
})

test.describe('DeepSeek live', () => {
  test.skip(process.env.EASYJOB_COLLAB_LIVE !== '1', 'requires a separate opt-in to paid requests')
  test.describe.configure({ retries: 0, timeout: 100000 })
  for (const scenario of ['paragraph', 'code', 'conflict']) {
    test(scenario, async ({ page }) => {
      const code = scenario === 'code'
      const original = code
        ? 'def total(values): return sum(values)'
        : '为了能够让大家更加方便地进行意见的收集工作，我们将会在每周五的下午统一汇总大家所提出的意见和建议，并且在下周一向大家反馈处理进度。'
      const question = code
        ? '把选中的 Python 代码改成多行，给函数加一句中文文档字符串，保留原来的行为。'
        : '润色选中文字，精简重复表达，保留时间信息。'
      const a = await open(page, 'OWNER', 'selection', code, '', original, question)
      const input = await a.start()
      const [result] = await Promise.all([
        liveSuggestion(input),
        a.peer(scenario === 'conflict' ? [replace(15, 15, '同事修改')] : [replace(1, 1, '前缀')]),
      ])
      console.log(
        JSON.stringify({
          scenario,
          model: result.model,
          calls: result.calls,
          elapsed_ms: result.elapsed_ms,
        }),
      )
      expect(result.calls).toContain('read_editor')
      expect(result.calls).toContain('propose_editor_edits')
      expect(result.edits).toHaveLength(1)
      const [edit] = result.edits
      expect(edit).toMatchObject({
        target: 'selection',
        documentId: session,
        snapshotId: input.editorContext.snapshot_id,
        before: original,
        format: 'text',
      })
      expect(edit.after).not.toBe(original)
      if (code) {
        expect(edit.after).toContain('\n')
        expect(edit.after).not.toContain('```')
      } else {
        expect(edit.after).not.toMatch(/[\r\n]/)
        expect(edit.after).toMatch(/周五/)
        expect(edit.after).toMatch(/周一/)
      }
      a.reply(result)
      await expect(a.apply).toBeVisible()
      expect(a.changes).toHaveLength(0)
      await a.apply.click()
      if (scenario === 'conflict') {
        await expect(a.panel).toContainText('已保留最新内容')
        await expect(a.root).toContainText('同事修改')
        expect(a.changes).toHaveLength(0)
        return
      }
      const target = a.root.locator(code ? 'pre code' : 'strong')
      await expect(a.status).toHaveAttribute('data-version', '2')
      await expect(target).toHaveJSProperty('textContent', edit.after)
      await a.panel.getByRole('button', { name: '撤销本次修改' }).click()
      await expect(a.status).toHaveAttribute('data-version', '3')
      await expect(target).toHaveJSProperty('textContent', original)
      await expect(a.root).toContainText('前缀私密段落')
      expect(a.changes).toHaveLength(2)
    })
  }
})

test('Tab indents a collaborative paragraph and undo submits the inverse', async ({ page }) => {
  const { root, status, changes } = await open(page)
  const paragraph = root.locator('p').first()
  await paragraph.click()
  await page.keyboard.press('Tab')
  await expect(root).toBeFocused()
  await expect(status).toHaveAttribute('data-version', '1')
  await expect(paragraph).toHaveCSS('margin-left', '32px')
  expect(changes[0].steps).toMatchObject([{ stepType: 'attr', attr: 'indent', value: '32px' }])
  await page.keyboard.press('ControlOrMeta+z')
  await expect(status).toHaveAttribute('data-version', '2')
  await expect(paragraph).toHaveCSS('margin-left', '0px')
  expect(changes[1].steps).toMatchObject([{ stepType: 'attr', attr: 'indent', value: null }])
})

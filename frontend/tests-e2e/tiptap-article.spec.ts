import { test, expect, type Page } from '@playwright/test'
const body = '<h2>春日观察</h2><p>相同文字</p><p><strong>相同文字</strong>继续记录。</p>'
test.use({ actionTimeout: 5000 })
const errors: string[] = []
test.beforeEach(() => {
  errors.length = 0
})
test.afterEach(() => expect(errors).toEqual([]))
async function open(page: Page, html = body, proposal = 'selection') {
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/uploads/**', (route) =>
    route.fulfill({
      contentType: 'image/png',
      body: Buffer.from(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aZkAAAAASUVORK5CYII=',
        'base64',
      ),
    }),
  )
  await page.routeWebSocket('**/*', () => {})
  await page.addInitScript(() => {
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 })) + '.test',
    )
    localStorage.setItem('userId', '7')
  })
  const saves: any[] = []
  let release!: () => void
  const paused = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/**', async (route) => {
    const req = route.request(),
      path = new URL(req.url()).pathname
    let data: any = []
    if (path.endsWith('/article/42/edit'))
      data = {
        articleId: '42',
        title: '观察日记',
        categoryId: 1,
        content: html,
        status: 0,
        revisionId: 'r1',
        lockVersion: 1,
      }
    if (path.endsWith('/user/space/7')) data = { role: 0, status: 1 }
    if (path.endsWith('/category/list')) data = [{ categoryId: 1, categoryName: '日记' }]
    if (path.endsWith('/file/upload-article-image')) {
      await paused
      data = { url: '/uploads/articles/7/2026/12/18/test.png' }
    }
    if (path.endsWith('/article/42') && req.method() === 'PUT') {
      saves.push(req.postDataJSON())
      data = { articleId: '42', revisionId: 'r2', lockVersion: 2 }
    }
    if (path.endsWith('/agent/chat/stream')) {
      const s = req.postDataJSON().editorContext
      const edit = {
        id: 'b'.repeat(64),
        documentId: s.document_id,
        snapshotId: s.snapshot_id,
        target: proposal,
        before: proposal === 'body' ? s.content : s.selection,
        after: proposal === 'body' ? '## 新标题\n\n新的正文' : '清晨观察',
        format: proposal === 'body' ? 'markdown' : 'text',
        explanation: '修改示例',
      }
      const events = [
        '__CONV_ID__:123',
        '__RUN_ID__:test-tip',
        '__REPLY__:{"content":"建议已准备好"}',
        '__EDITOR_EDITS__:' + JSON.stringify([edit]),
        '[DONE]',
      ]
      return route.fulfill({
        contentType: 'text/event-stream',
        body: events.map((s) => 'data:' + s + '\n\n').join(''),
      })
    }
    if (path.endsWith('/agent/run-overview')) data = { items: [] }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/create-article?id=42&engine=tiptap')
  return { root: page.locator('[data-tiptap-body]'), saves, release }
}
async function select(page: Page, selector: string) {
  await page.locator(selector).evaluate((el) => {
    const sel = window.getSelection()!,
      range = document.createRange()
    el.closest<HTMLElement>('[contenteditable]')!.focus()
    range.selectNodeContents(el)
    sel.removeAllRanges()
    sel.addRange(range)
    document.dispatchEvent(new Event('selectionchange'))
  })
  await expect(page.getByRole('button', { name: '引用给 AI' })).toBeVisible()
}
test('document toolbar, slash menu, outline, undo, fullscreen and save', async ({ page }) => {
  const { root, saves } = await open(page)
  await expect(root.locator('h2')).toHaveText('春日观察')
  await expect(page.locator('.toc-entry')).toHaveText('春日观察')
  await root.locator('p').last().click()
  await page.keyboard.press('ControlOrMeta+ArrowDown')
  await page.keyboard.press('Enter')
  await page.keyboard.type('/h3')
  await expect(page.getByRole('listbox', { name: '插入块' })).toBeVisible()
  await page.keyboard.press('Enter')
  await page.keyboard.insertText('晚间观察')
  await expect(root.locator('h3')).toHaveText('晚间观察')
  await expect(page.locator('.toc-entry')).toHaveCount(2)
  await page.getByRole('button', { name: '全屏写作' }).click()
  await expect(page.getByText('专注写作')).toBeVisible()
  await page.getByRole('button', { name: '退出全屏' }).click()
  await select(page, '[data-tiptap-body] p:first-of-type')
  await page.getByRole('button', { name: '加粗', exact: true }).click()
  await expect(root.locator('strong')).toHaveCount(2)
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  await expect(root.locator('strong')).toHaveCount(1)
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect.poll(() => saves.length).toBeGreaterThan(0)
  expect(saves.at(-1).content).toContain('<h3>晚间观察</h3>')
  expect(saves.at(-1).expectedLockVersion).toBe(1)
  await page.screenshot({ path: '../temp/tiptap-article.png' })
})
test('image upload preserves the original anchor when typing elsewhere', async ({ page }) => {
  const { root, release, saves } = await open(page)
  await root.locator('p').first().click()
  const request = page.waitForRequest('**/api/file/upload-article-image')
  await page
    .locator('.tiptap-editor input[type=file]')
    .setInputFiles({ name: 'photo.png', mimeType: 'image/png', buffer: Buffer.from('photo') })
  await request
  await root.locator('p').last().click()
  await page.keyboard.insertText('后续')
  release()
  await expect(root.locator('p').first().locator('img[src]')).toHaveAttribute('src', /test.png/)
  await expect(root.locator('p').last()).toContainText('后续')
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect.poll(() => saves.length).toBeGreaterThan(0)
  expect(saves.at(-1).content).toContain('/uploads/articles/')
})
for (const target of ['body', 'selection', 'conflict']) {
  test('AI confirmation and history ' + target, async ({ page }) => {
    const { root } = await open(page, body, target === 'body' ? 'body' : 'selection')
    await expect(root.locator('strong')).toHaveText('相同文字')
    if (target !== 'body') {
      await select(page, '[data-tiptap-body] strong')
      await page.getByRole('button', { name: '引用给 AI' }).click()
      await expect(page.locator('.pending-writing-reference')).toContainText('相同文字')
      await expect(root.locator('.ai-reference')).toHaveText('相同文字')
    } else await page.getByRole('button', { name: '问 AI', exact: true }).click()
    const panel = page.locator('#writing-ai-panel')
    await panel.getByRole('textbox', { name: '消息内容' }).fill('改写')
    await panel.getByRole('button', { name: '发送消息', exact: true }).click()
    const apply = panel.getByRole('button', { name: '应用修改', exact: true })
    await expect(apply).toBeVisible()
    await expect(root.locator('strong')).toHaveText('相同文字')
    if (target === 'conflict') {
      await select(page, '[data-tiptap-body] strong')
      await page.getByRole('button', { name: '斜体', exact: true }).click()
      await apply.click()
      await expect(root.locator('em')).toHaveText('相同文字')
      await expect(root).not.toContainText('清晨观察')
      return
    }
    if (target === 'selection') {
      await root.locator('h2').click()
      await page.keyboard.insertText('补充')
    }
    await apply.click()
    if (target === 'body') await expect(root.locator('h2')).toHaveText('新标题')
    else {
      await expect(root.locator('strong')).toHaveText('清晨观察')
      await expect(root.locator('p').first()).toHaveText('相同文字')
    }
    await panel.getByRole('button', { name: '撤销本次修改', exact: true }).click()
    await expect(root.locator('strong')).toHaveText('相同文字')
    if (target === 'selection') await expect(root.locator('h2')).toContainText('补充')
  })
}
test('unsupported historical formatting stays with wangEditor', async ({ page }) => {
  await page.clock.install()
  const { saves } = await open(page, '<p style="letter-spacing: 2px;">缩进内容</p>')
  await expect(page.locator('[data-slate-editor]')).toHaveText('缩进内容')
  await page.clock.fastForward(6000)
  expect(saves).toHaveLength(0)
  await page.locator('.title-input').fill('仅改标题')
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect.poll(() => saves.length).toBe(1)
  expect(saves[0].content).toContain('letter-spacing: 2px')
  await page.locator('[data-slate-editor] p').click()
  await page.keyboard.insertText('编辑正文')
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect.poll(() => saves.length).toBe(2)
  expect(saves[1].content).toContain('编辑正文')
})
test('small screen keeps fullscreen accessible', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 790 })
  const { root } = await open(page)
  await expect(root).toBeVisible()
  await page.getByRole('button', { name: '全屏写作' }).click()
  await expect(page.getByRole('button', { name: '退出全屏' })).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375)
  await page.keyboard.press('Escape')
  await expect(page.getByText('专注写作')).toHaveCount(0)
})

test('moves one top-level block and undoes it in one action', async ({ page }) => {
  const { root } = await open(page)
  await root.locator('p').last().hover()
  await page.getByRole('button', { name: '移动段落' }).click()
  await page.getByRole('menuitem', { name: '上移一段' }).click()
  await expect(root.locator('p').first()).toContainText('继续记录')
  await page.keyboard.press('ControlOrMeta+z')
  await expect(root.locator('p').first()).toHaveText('相同文字')
  await root.locator('p').last().hover()
  await page
    .getByRole('button', { name: '移动段落' })
    .dragTo(root.locator('h2'), { targetPosition: { x: 12, y: 1 } })
  await expect(root.locator(':scope > :first-child')).toContainText('继续记录')
})

test('soft line heading keeps marks and excludes a selected trailing break', async ({ page }) => {
  const { root, saves } = await open(page, '<p>开头<br><strong>中间</strong><br>结尾</p>')
  await root.evaluate((el: any) => {
    el.editor.view.focus()
    el.editor.commands.setTextSelection({ from: 4, to: 7 })
  })
  await page.getByLabel('段落样式').selectOption('2')
  await expect(root.locator('h2 strong')).toHaveText('中间')
  await expect(root.locator('p')).toHaveText(['开头', '结尾'])
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect
    .poll(() => saves.at(-1)?.content)
    .toContain('<p>开头</p><h2><strong>中间</strong></h2><p>结尾</p>')
})

test('block menu formats only the soft line with the caret', async ({ page }) => {
  const { root } = await open(page, '<p>开头<br>中间<br>结尾</p>')
  await root.evaluate((el: any) => {
    el.editor.view.focus()
    el.editor.commands.setTextSelection(5)
  })
  await root.locator('p').hover()
  await page.getByRole('button', { name: '移动段落' }).click()
  await page.getByText('缩进和对齐', { exact: true }).click()
  await page.getByRole('menuitem', { name: '居中对齐' }).click()
  await expect(root.locator('p')).toHaveText(['开头', '中间', '结尾'])
  await expect(root.locator('p').nth(1)).toHaveCSS('text-align', 'center')
  await expect(root.locator('p').first()).not.toHaveCSS('text-align', 'center')
})

test('block palette applies only to its paragraph and survives save', async ({ page }) => {
  const { root, saves } = await open(page)
  const p = root.locator('p').first()
  async function menu() {
    await p.hover()
    await page.getByRole('button', { name: '移动段落' }).click()
    await expect(page.locator('.picked')).toBeVisible()
  }
  await menu()
  await page.getByText('缩进和对齐', { exact: true }).click()
  await page.getByRole('menuitem', { name: '居中对齐' }).click()
  await expect(p).toHaveCSS('text-align', 'center')
  await menu()
  await page.getByRole('menuitem', { name: '颜色', exact: true }).click()
  await page.getByRole('menuitem', { name: '蓝色文字' }).click()
  await expect(p).toHaveCSS('color', 'rgb(20, 86, 240)')
  await expect(p).toHaveCSS('text-align', 'center')
  await menu()
  await page.getByRole('menuitemradio', { name: '二级标题' }).click()
  await expect(root.locator('h2')).toHaveCount(2)
  await expect(root.locator('p').last()).toContainText('继续记录')
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect.poll(() => saves.length).toBeGreaterThan(0)
  expect(saves.at(-1).content).toContain('text-align: center')
  expect(saves.at(-1).content).not.toContain('picked')
})
test('local paper preview shows block operations, reading mode and outline', async ({ page }) => {
  await page.goto('/tests/probes/tiptap-writing.html')
  const menu = page.getByRole('menu', { name: '段落操作' })
  await expect(menu).toBeVisible()
  await menu.getByText('在下方添加').click()
  await menu.getByRole('menuitem', { name: '三级标题', exact: true }).click()
  await page.keyboard.insertText('新标题')
  await expect(page.locator('.ProseMirror h3').first()).toHaveText('新标题')
  await page.getByRole('button', { name: '文档目录' }).click()
  await expect(page.locator('.toc-entry').first()).toHaveText('新标题')
  await page.getByRole('button', { name: '文档模式' }).click()
  await page.getByRole('button', { name: '阅读', exact: true }).click()
  await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'false')
})

test('writing preview follows the site theme, including the floating paragraph menu', async ({
  page,
}) => {
  await page.goto('/tests/probes/tiptap-writing.html')
  const menu = page.getByRole('menu', { name: '段落操作' })
  await expect(menu).toBeVisible()
  const surface = () =>
    page.locator('.paper-page').evaluate((el) => getComputedStyle(el).backgroundColor)
  const day = await surface()
  await expect(menu).toHaveCSS('background-color', day)
  await page.locator('.theme-mode summary').click()
  await page.getByRole('button', { name: '夜间', exact: true }).click()
  await page.reload()
  await expect(menu).toBeVisible()
  const night = await surface()
  expect(night).not.toBe(day)
  await expect(menu).toHaveCSS('background-color', night)
  await expect(menu.locator('[aria-checked=true]')).toHaveCSS(
    'background-color',
    await page.locator('.actions .primary').evaluate((el) => getComputedStyle(el).backgroundColor),
  )
  await page.setViewportSize({ width: 320, height: 700 })
  await page.reload()
  await expect(page.locator('.ProseMirror')).toBeVisible()
  await expect(menu).toBeHidden()
  await expect(page.getByRole('button', { name: '页面设置' })).toBeInViewport({ ratio: 1 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(320)
})

test('table picker keeps selected prose and groups structural commands for undo', async ({
  page,
}) => {
  const { root } = await open(page, '<p>开头</p><p>结尾</p>')
  await select(page, '[data-tiptap-body] p:first-child')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await button('插入表格').click()
  await button('2 行 3 列').click()
  await expect(root.locator('tr')).toHaveCount(2)
  await expect(root.locator('th')).toHaveCount(3)
  await expect(root.locator(':scope > p')).toHaveText(['开头', '结尾'])
  await expect(root.locator('th').first()).toHaveClass(/active-cell/)
  await page.keyboard.insertText('项目')
  await button('在下方插入行').click()
  await expect(root.locator('tr')).toHaveCount(3)
  await button('在右侧插入列').click()
  await expect(root.locator('th')).toHaveCount(4)
  await page.keyboard.press('ControlOrMeta+z')
  await expect(root.locator('th')).toHaveCount(3)
  await expect(root.locator('th').first()).toHaveText('项目')
  await expect(root.locator('tr')).toHaveCount(3)
  await button('切换首行表头').click()
  await expect(root.locator('th')).toHaveCount(0)
  await button('删除选中列').click()
  await expect(root.locator('td')).toHaveCount(6)
  await button('删除选中行').click()
  await expect(root.locator('td')).toHaveCount(4)
  await button('删除表格').click()
  await page.getByRole('dialog').getByText('取消').click()
  await expect(root.locator('table')).toHaveCount(1)
  await button('删除表格').click()
  await page.getByRole('dialog').getByText('确认删除').click()
  await expect(root.locator('table')).toHaveCount(0)
  await button('撤销').click()
  await expect(root.locator('td')).toHaveCount(4)
})

test('slash table merges cells, saves and reloads without editor decorations', async ({ page }) => {
  const { root, saves } = await open(page, '<p>记录</p>')
  await root.locator('p').click()
  await page.keyboard.press('End')
  await page.keyboard.press('Enter')
  await page.keyboard.type('/table')
  await expect(page.getByRole('option', { name: /表格/ })).toBeVisible()
  await page.keyboard.press('Enter')
  await expect(root.locator('th')).toHaveCount(3)
  await expect(root).not.toContainText('/table')
  const cells = root.locator('td')
  await cells.first().click()
  await page.keyboard.insertText('甲')
  await page.keyboard.press('Tab')
  await page.keyboard.insertText('乙')
  await cells.first().click()
  await page.keyboard.down('Shift')
  await cells.nth(1).click()
  await page.keyboard.up('Shift')
  await expect(root.locator('.selectedCell')).toHaveCount(2)
  await page.getByRole('button', { name: '合并单元格' }).click()
  await expect(cells.first()).toHaveAttribute('colspan', '2')
  await expect(cells.first()).toContainText('甲乙')
  await page.getByRole('button', { name: '在表格下方写正文' }).click()
  await page.keyboard.insertText('后记')
  await expect(root.locator(':scope > p').last()).toHaveText('后记')
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect.poll(() => saves.length).toBeGreaterThan(0)
  const saved = saves.at(-1).content
  expect(saved).toContain('colspan="2"')
  expect(saved).not.toMatch(/selectedCell|active-cell|tableWrapper|table-tools/)
  await page.route('**/article/42/edit', (route) =>
    route.fulfill({
      json: {
        code: 200,
        data: {
          articleId: '42',
          title: '观察日记',
          categoryId: 1,
          content: saved,
          status: 0,
          revisionId: 'r2',
          lockVersion: 2,
        },
      },
    }),
  )
  await page.reload()
  await expect(cells.first()).toHaveAttribute('colspan', '2')
  await cells.first().click()
  await page.getByRole('button', { name: '拆分单元格' }).click()
  await expect(cells).toHaveCount(6)
  await expect(cells.first()).toContainText('甲乙')
})

test('paper table is usable on mobile and hides tools in reading mode', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/tests/probes/tiptap-writing.html')
  await page.locator('.ProseMirror td').first().click()
  await page.getByRole('button', { name: '在右侧插入列' }).click()
  await expect(page.locator('.ProseMirror th')).toHaveCount(4)
  await expect(page.getByRole('button', { name: '在表格下方写正文' })).toBeInViewport({ ratio: 1 })
  expect(
    await page.locator('.tableWrapper').evaluate((el) => el.scrollWidth > el.clientWidth),
  ).toBe(true)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375)
  await page.getByRole('button', { name: '文档模式' }).click()
  await page.getByRole('button', { name: '阅读', exact: true }).click()
  await expect(page.getByRole('group', { name: '表格操作' })).toBeHidden()
  await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'false')
})

test('block menu inserts a table after its own paragraph', async ({ page }) => {
  await page.goto('/tests/probes/tiptap-writing.html')
  await page.getByRole('menuitem', { name: '在下方添加' }).click()
  await page.getByRole('menuitem', { name: '表格', exact: true }).click()
  await expect(page.locator('.ProseMirror > :nth-child(2) th')).toHaveCount(3)
  await page.keyboard.press('ControlOrMeta+z')
  await expect(page.locator('.ProseMirror table')).toHaveCount(1)
})

test('Tab indents the article body without moving focus into category settings', async ({
  page,
}) => {
  const { root, saves } = await open(page, '<h2>1231</h2><p>1231</p><p>1231</p>')
  const line = root.locator('p').last()
  await line.click()
  await page.keyboard.press('Tab')
  await expect(root).toBeFocused({ timeout: 1500 })
  await expect(line).toHaveCSS('margin-left', '32px')
  await page.keyboard.press('Tab')
  await expect(line).toHaveCSS('margin-left', '64px')
  await page.keyboard.press('Shift+Tab')
  await expect(line).toHaveCSS('margin-left', '32px')
  await page.keyboard.press('ControlOrMeta+z')
  await expect(line).toHaveCSS('margin-left', '64px')
  await page.keyboard.press('ControlOrMeta+a')
  await page.keyboard.press('Tab')
  await expect(root.locator('h2')).toHaveCSS('margin-left', '32px')
  await expect(line).toHaveCSS('margin-left', '96px')
  await expect(root).toBeFocused()
  await page.getByRole('button', { name: '保存草稿', exact: true }).click()
  await expect.poll(() => saves.length).toBeGreaterThan(0)
  expect(saves.at(-1).content).toContain('margin-left: 96px')
})

test('Tab indents code lines and list items, Escape then Tab leaves the body', async ({ page }) => {
  const { root } = await open(
    page,
    '<ul><li><p>甲</p></li><li><p>乙</p></li></ul><pre><code>abc\ndef</code></pre><p></p>',
  )
  await root.locator('li').last().click()
  await page.keyboard.press('Tab')
  await expect(root.locator('li li')).toHaveText('乙')
  await page.keyboard.press('Shift+Tab')
  await expect(root.locator('li li')).toHaveCount(0)
  await select(page, '[data-tiptap-body] pre code')
  await page.keyboard.press('Tab')
  await expect(root.locator('pre')).toHaveJSProperty('textContent', '  abc\n  def')
  await page.keyboard.press('Shift+Tab')
  await expect(root.locator('pre')).toHaveJSProperty('textContent', 'abc\ndef')
  const empty = root.locator('p').last()
  await empty.click()
  await page.keyboard.press('Tab')
  await expect(empty).toHaveCSS('margin-left', '32px')
  await page.keyboard.press('Escape')
  await page.keyboard.press('Tab')
  await expect(root).not.toBeFocused()
})

test('code block toolbar merges multi-line selection into one block and splits cleanly back', async ({
  page,
}) => {
  const { root } = await open(page, '<h2>标题</h2><p>1231</p><p>31231</p><p>后续段落</p>')
  await root.evaluate((el) => {
    const ps = el.querySelectorAll('p')
    const range = document.createRange()
    range.setStart(ps[0]!.firstChild!, 0)
    range.setEnd(ps[1]!.firstChild!, ps[1]!.firstChild!.textContent!.length)
    const sel = window.getSelection()!
    sel.removeAllRanges()
    sel.addRange(range)
  })
  await page.getByRole('button', { name: '代码块', exact: true }).click()
  await expect(root.locator('pre')).toHaveCount(1)
  await expect(root.locator('pre code')).toHaveJSProperty('textContent', '1231\n31231')
  await expect(root.locator('p')).toHaveText(['后续段落'])

  await page.getByRole('button', { name: '代码块', exact: true }).click()
  await expect(root.locator('pre')).toHaveCount(0)
  await expect(root.locator('p')).toHaveText(['1231', '31231', '后续段落'])

  await page.keyboard.press('ControlOrMeta+z')
  await expect(root.locator('pre')).toHaveCount(1)
  await expect(root.locator('pre code')).toHaveJSProperty('textContent', '1231\n31231')
})

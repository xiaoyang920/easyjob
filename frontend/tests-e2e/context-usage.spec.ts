import { test, expect, type Page } from '@playwright/test'

const usage = (usedTokens: number | null) => ({ scope: 'main_request', estimated: true, usedTokens,
  limitTokens: 262144, inputBudgetTokens: 245760, measuredAt: '2026-10-29T01:00:00Z' })

async function setup(page: Page) {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.addInitScript(() => {
    localStorage.setItem('token', `qa.${btoa(JSON.stringify({ sub: '7', exp: Math.floor(Date.now() / 1000) + 3600 }))}.test`)
    localStorage.setItem('userId', '7')
  })
  const state = { used: 65536, reads: 0 }
  const sentProviders: string[] = []
  const sentThinkingLevels: string[] = []
  const errors: string[] = []
  page.on('pageerror', e => errors.push(e.message))
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    let data: any = []
    if (path.endsWith('/chat/stream')) {
      state.used = 131072
      const body = route.request().postDataJSON()
      sentProviders.push(body.modelProvider)
      if (body.thinkingLevel) sentThinkingLevels.push(body.thinkingLevel)
      return route.fulfill({ contentType: 'text/event-stream', body:
        `data:__CONV_ID__:101\n\ndata:__AGENT_EVENT__:${JSON.stringify({ version: 1, kind: 'context_usage', usage: usage(state.used) })}\n\ndata:__REPLY__:{"content":"已收到"}\n\ndata:[DONE]\n\n` })
    }
    if (path.endsWith('/agent/models')) data = { defaultProvider: 'deepseek', models: [
      { provider: 'deepseek', label: 'DeepSeek', thinkingLevels: [], defaultThinkingLevel: null },
      { provider: 'gemini', label: 'Gemini 4 Hydrogen', thinkingLevels: ['low', 'medium', 'high', 'xhigh'], defaultThinkingLevel: 'low' },
      { provider: 'gemini-neon', label: 'Gemini 4 Neon', thinkingLevels: ['low', 'medium', 'high', 'xhigh'], defaultThinkingLevel: 'low' },
    ] }
    else if (path.endsWith('/context-usage')) { state.reads++; data = usage(path.includes('/conversations/') ? state.used : null) }
    else if (path.endsWith('/agent/conversations')) data = [{ conversationId: '101', title: '上下文验收', scope: 'general' }]
    else if (path.endsWith('/agent/conversations/101')) data = { conversationId: '101', title: '上下文验收', scope: 'general' }
    else if (path.endsWith('/messages')) data = [{ role: 'user', content: '测试历史' }, { role: 'assistant', content: '历史回答' }]
    else if (path.endsWith('/run')) data = { status: 'idle' }
    else if (path.endsWith('/run-overview')) data = { items: [] }
    else if (path.endsWith('/questions')) data = { items: [], hasMore: false }
    else if (path.endsWith('/unread-count')) data = 0
    await route.fulfill({ json: { code: 200, data } })
  })
  return { state, errors, sentProviders, sentThinkingLevels }
}

test('the model selector sends the chosen provider on each turn', async ({ page }) => {
  const { errors, sentProviders, sentThinkingLevels } = await setup(page)
  await page.goto('/ai-chat?conversationId=101')
  const model = page.getByRole('button', { name: '模型' })
  const message = page.getByRole('textbox', { name: '消息内容' })
  const send = page.getByRole('button', { name: '发送消息', exact: true })
  await expect(model).toContainText('DeepSeek')
  await model.click()
  const geminiRow = page.getByRole('menuitemradio', { name: /Gemini 4 Hydrogen/ })
  await expect(geminiRow).toContainText('低')
  await geminiRow.hover()
  await page.getByRole('menu', { name: '思考程度' }).getByRole('menuitemradio', { name: '高', exact: true }).click()
  await expect(model).toContainText('Gemini 4 Hydrogen')
  await expect(model).toContainText('高')
  await message.fill('用 Gemini 回答')
  await send.click()
  await expect.poll(() => sentProviders).toEqual(['gemini'])
  await expect.poll(() => sentThinkingLevels).toEqual(['high'])
  await expect(model).toBeEnabled()
  await model.click()
  const neonRow = page.getByRole('menuitemradio', { name: /Gemini 4 Neon/ })
  await neonRow.hover()
  await page.getByRole('menu', { name: '思考程度' }).getByRole('menuitemradio', { name: '极高', exact: true }).click()
  await expect(model).toContainText('Gemini 4 Neon')
  await expect(model).toContainText('极高')
  await message.fill('这次用 Neon')
  await send.click()
  await expect.poll(() => sentProviders).toEqual(['gemini', 'gemini-neon'])
  await expect(model).toBeEnabled()
  await model.click()
  await page.getByRole('menuitemradio', { name: 'DeepSeek' }).click()
  await expect(model).toContainText('DeepSeek')
  await expect(model).not.toContainText('高')
  await message.fill('这次用 DeepSeek')
  await send.click()
  await expect.poll(() => sentProviders).toEqual(['gemini', 'gemini-neon', 'deepseek'])
  await expect.poll(() => sentThinkingLevels).toEqual(['high', 'xhigh'])
  expect(errors).toEqual([])
})

for (const width of [1440, 390]) {
  test(`context meter restores measured usage and fits ${width}px`, async ({ page }) => {
    const { state, errors } = await setup(page)
    await page.setViewportSize({ width, height: 900 })
    await page.goto('/ai-chat?conversationId=101')
    const meter = page.getByRole('button', { name: '上下文已用 25%' })
    await expect(meter).toBeVisible()
    await meter.click()
    const details = page.getByTestId('context-details')
    await expect(details).toContainText('剩余 75%')
    await expect(details).toContainText('已用 64k，共 256k Token')
    await expect(details).toContainText('估算值')
    const box = await details.boundingBox()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(width)
    await expect(page.locator('.context-usage-popover')).toHaveCSS('opacity', '1')
    await page.screenshot({ path: `../temp/context-usage-${width}.png` })
    await page.keyboard.press('Escape')
    await expect(details).not.toBeVisible()
    const before = state.reads
    await page.locator('textarea').last().fill('未发送的内容不会计入')
    await expect(meter).toBeVisible()
    expect(state.reads).toBe(before)
    await page.reload()
    await expect(meter).toBeVisible()
    expect(errors).toEqual([])
  })
}

test('new chat stays unknown until streamed request usage arrives', async ({ page }) => {
  const { errors } = await setup(page)
  await page.goto('/ai-chat')
  const meter = page.getByRole('button', { name: '上下文用量：待计算' })
  await meter.hover()
  await expect(page.getByTestId('context-details')).toContainText('上下文上限 256k')
  await page.locator('textarea').last().fill('你好')
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  await expect(page.getByRole('button', { name: '上下文已用 50%' })).toBeVisible()
  await expect(page.locator('.message-item.assistant').last()).toContainText('已收到')
  await page.reload()
  await expect(page.getByRole('button', { name: '上下文已用 50%' })).toBeVisible()
  expect(errors).toEqual([])
})

test('pasted screenshots preview and send through the chat image upload', async ({ page }) => {
  await page.routeWebSocket(/\/ws\/chat/, () => {})
  await setup(page)
  const uploads: string[] = []
  const imagePaths: string[] = []
  await page.route('**/api/file/upload-ai-chat', route => {
    uploads.push(route.request().postDataBuffer()?.toString('latin1') ?? '')
    return route.fulfill({ json: { code: 200, data: { path: `ai-chat/screenshot-${uploads.length}.png` } } })
  })
  await page.route('**/api/agent/chat/stream', route => {
    imagePaths.push(...route.request().postDataJSON().imagePaths)
    return route.fulfill({ contentType: 'text/event-stream', body:
      'data:__CONV_ID__:101\n\ndata:__REPLY__:{"content":"已收到图片"}\n\ndata:[DONE]\n\n' })
  })
  await page.goto('/ai-chat')
  const composer = page.getByRole('textbox', { name: '消息内容' })
  await composer.fill('看看这两张截图')
  const textPrevented = await composer.evaluate(element => {
    const clipboard = new DataTransfer()
    clipboard.setData('text/plain', '普通文字')
    return !element.dispatchEvent(new ClipboardEvent('paste', { clipboardData: clipboard, bubbles: true, cancelable: true }))
  })
  expect(textPrevented).toBe(false)
  await composer.evaluate(element => {
    const clipboard = new DataTransfer()
    const bytes = Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aC7sAAAAASUVORK5CYII='), c => c.charCodeAt(0))
    for (const name of ['first.png', 'second.png']) {
      clipboard.items.add(new File([bytes], name, { type: 'image/png' }))
    }
    element.dispatchEvent(new ClipboardEvent('paste', { clipboardData: clipboard, bubbles: true, cancelable: true }))
  })
  await expect(page.locator('.image-preview-item:not(.uploading)')).toHaveCount(2)
  await expect(composer).toHaveValue('看看这两张截图')
  expect(uploads).toHaveLength(2)
  expect(uploads[0]).toContain('filename="first.png"')
  expect(uploads[1]).toContain('filename="second.png"')
  await page.getByRole('button', { name: '发送消息', exact: true }).click()
  await expect(page.locator('.message-item.assistant').last()).toContainText('已收到图片')
  expect(imagePaths).toEqual(['ai-chat/screenshot-1.png', 'ai-chat/screenshot-2.png'])
})

test('a late previous-conversation response cannot replace the selected context', async ({ page }) => {
  await setup(page)
  let release!: () => void
  let requested!: () => void
  const received = new Promise<void>(resolve => { requested = resolve })
  const delayed = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/agent/conversations/101/context-usage', async route => {
    requested(); await delayed
    await route.fulfill({ json: { code: 200, data: usage(200000) } }).catch(() => {})
  })
  await page.goto('/ai-chat?conversationId=101')
  await received
  await page.getByRole('button', { name: /开启新对话/ }).click()
  await expect(page.getByRole('button', { name: '上下文用量：待计算' })).toBeVisible()
  release()
  await page.getByRole('button', { name: '上下文用量：待计算' }).hover()
  await expect(page.getByTestId('context-details')).toContainText('上下文上限 256k')
  await expect(page.getByTestId('context-details')).not.toContainText('76%')
})

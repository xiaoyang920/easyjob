import { expect, test } from '@playwright/test'

test('recovers the browser pause card and resumes the same chat turn once', async ({ page }) => {
  const pause = { kind: 'browser_takeover', runId: 'browser-run', pauseId: 'pause-1',
    browserSessionId: 'session-1', target: { title: '测试表单' }, expiresAt: Date.now() + 120_000 }
  const resumes: unknown[] = []
  const focuses: unknown[] = []
  await page.addInitScript(() => {
    localStorage.setItem('token', `qa.${btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 }))}.test`)
    localStorage.setItem('userId', '7')
  })
  await page.routeWebSocket('**/*', socket => socket.close())
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    let data: unknown = []
    if (path.endsWith('/agent/conversations')) data = [{ conversationId: '101', title: '浏览器交还' }]
    else if (path.endsWith('/agent/conversations/101')) data = { conversationId: '101', title: '浏览器交还' }
    else if (path.endsWith('/messages')) data = {
      items: [{ messageId: '1', role: 'user', content: '填写测试表单' }], hasOlder: false, hasNewer: false,
    }
    else if (path.endsWith('/101/run')) data = { runId: pause.runId, status: 'awaiting_browser_resume', result: { interrupted: pause } }
    else if (path.endsWith('/agent/browser')) data = { enabled: true, state: 'paused', canResume: true,
      sessionId: pause.browserSessionId, conversationId: '101' }
    else if (path.endsWith('/agent/browser/focus')) {
      focuses.push(route.request().postDataJSON())
    } else if (path.endsWith('/agent/browser/resume/stream')) {
      resumes.push(route.request().postDataJSON())
      return route.fulfill({ contentType: 'text/event-stream', body: [
        'data:__CONV_ID__:101', 'data:__RUN_ID__:browser-run',
        'data:__REPLY__:{"content":"已交还并继续检查网页。"}', 'data:__PROGRESS__:done', 'data:[DONE]', '',
      ].join('\n\n') })
    }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/ai-chat?conversationId=101')
  const card = page.getByRole('region', { name: '浏览器任务已暂停' })
  await expect(card).toContainText('测试表单')
  await card.getByRole('button', { name: '查看任务页' }).click()
  await expect.poll(() => focuses).toEqual([{ conversationId: '101', sessionId: pause.browserSessionId }])
  const resume = card.getByRole('button', { name: '交还 AI 继续' })
  await expect(resume).toBeEnabled()
  await resume.evaluate((button: HTMLButtonElement) => {
    button.click()
    button.click()
  })
  await expect(page.getByText('已交还并继续检查网页。')).toBeVisible()
  await expect(card).toHaveCount(0)
  await expect(page.locator('.message-item.assistant')).toHaveCount(1)
  expect(resumes).toEqual([{ conversationId: '101', runId: pause.runId, pauseId: pause.pauseId }])
})

for (const outcome of ['allow', 'chrome permission', 'deny', 'extension missing', 'expired'] as const) {
  test(`recovers site authorization and continues the original run: ${outcome}`, async ({ page }) => {
    const pause = { kind: 'browser_authorization', runId: 'browser-request', pauseId: 'site-pause',
      target: { origin: 'https://task.example' }, message: '核对借期',
      expiresAt: Date.now() + (outcome === 'expired' ? -5000 : 120_000) }
    const decisions: { decision: string }[] = []
    const allow = outcome === 'allow' || outcome === 'chrome permission'
    let linked = false
    await page.addInitScript(({ missing, needsPermission }) => {
      localStorage.setItem('token', `qa.${btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 }))}.test`)
      localStorage.setItem('userId', '7')
      if (!missing) {
        const chrome = (window as Window & { chrome?: object }).chrome || {}
        Object.defineProperty(chrome, 'runtime', { configurable: true, value: {
          sendMessage: (_id: string, message: { type: string; interactive?: boolean }, reply: (value: object) => void) => {
            if (message.type === 'easyjob-browser-permission') {
              if (message.interactive) document.documentElement.dataset.browserPermissionRequested = 'true'
              reply({ accepted: Boolean(message.interactive) || !needsPermission })
              return
            }
            reply({ accepted: message.type === 'easyjob-browser-connect' &&
              (!needsPermission || document.documentElement.dataset.browserPermissionRequested === 'true') })
          },
        } })
        Object.defineProperty(window, 'chrome', { value: chrome })
      }
    }, { missing: outcome === 'extension missing', needsPermission: outcome === 'chrome permission' })
    await page.routeWebSocket('**/*', socket => socket.close())
    await page.route('**/api/**', async route => {
      const path = new URL(route.request().url()).pathname
      let data: unknown = []
      if (path.endsWith('/agent/conversations')) data = [{ conversationId: '102', title: '浏览器按需授权' }]
      else if (path.endsWith('/agent/conversations/102')) data = { conversationId: '102', title: '浏览器按需授权' }
      else if (path.endsWith('/messages')) data = { items: [{ messageId: '1', role: 'user', content: '先检索，再打开任务页' }] }
      else if (path.endsWith('/102/run')) data = { runId: pause.runId, status: 'awaiting_browser_resume', result: { interrupted: pause } }
      else if (path.endsWith('/agent/browser/authorization/ticket')) {
        linked = allow
        data = { sessionId: 'scoped-session', ticket: 'ticket', extensionId: 'a'.repeat(32) }
      } else if (path.endsWith('/agent/browser')) data = { enabled: true, extensionId: 'a'.repeat(32), state: linked ? 'connected' : 'disconnected',
        sessionId: linked ? 'scoped-session' : null, conversationId: '102', target: pause.target }
      else if (path.endsWith('/agent/browser/authorization/stream')) {
        decisions.push(route.request().postDataJSON())
        return route.fulfill({ contentType: 'text/event-stream', body: [
          'data:__CONV_ID__:102', 'data:__RUN_ID__:browser-request',
          'data:__REPLY__:{"content":"站内检索保留的结果是14天。"}', 'data:__PROGRESS__:done', 'data:[DONE]', '',
        ].join('\n\n') })
      }
      await route.fulfill({ json: { code: 200, data } })
    })
    await page.goto('/ai-chat?conversationId=102')
    if (outcome !== 'expired') {
      const card = page.getByRole('region', { name: '浏览器授权' })
      await expect(card).toContainText('https://task.example')
      await page.reload()
      await expect(card).toContainText('核对借期')
      await expect(page.getByRole('button', { name: '连接浏览器', exact: true })).toHaveCount(0)
      await expect(page.getByText('本轮使用浏览器')).toHaveCount(0)
      if (allow) {
        const button = card.getByRole('button', { name: '允许并继续' })
        await expect(button).toBeEnabled()
        await button.evaluate((button: HTMLButtonElement) => {
          button.click()
          button.click()
        })
      } else {
        if (outcome === 'extension missing') {
          await expect(card.getByRole('alert')).toContainText('无法联系 EasyJob 扩展')
        }
        await card.getByRole('button', { name: '用已有资料回答' }).click()
      }
    }
    await expect(page.getByText('站内检索保留的结果是14天。')).toBeVisible()
    expect(decisions).toEqual([{ conversationId: '102', runId: pause.runId, pauseId: pause.pauseId,
      decision: allow ? 'allow' : 'deny' }])
  })
}

test('new chats only advertise the browser while the tab has a live extension port', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', `qa.${btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 }))}.test`)
    localStorage.setItem('userId', '7')
    const chrome = (window as Window & { chrome?: { runtime?: unknown } }).chrome || {}
    Object.defineProperty(window, 'chrome', { value: chrome })
    chrome.runtime = { connect(id: string, options: { name: string }) {
      if (id !== 'a'.repeat(32) || options.name !== 'easyjob-browser-presence-v1') throw Error('wrong port')
      let ready: (message: object) => void
      return {
        onMessage: { addListener(fn: typeof ready) { ready = fn } },
        onDisconnect: { addListener(fn: () => void) { window.addEventListener('qa-offline', fn) } },
        disconnect() {},
        postMessage({ ticket }: { ticket: string }) {
          if (ticket === 't'.repeat(43)) ready({ presenceId: 'p'.repeat(43) })
        },
      }
    } }
  })
  await page.routeWebSocket('**/*', socket => socket.close())
  const sent: object[] = []
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    let data: unknown = []
    if (url.pathname.endsWith('/browser') && url.searchParams.has('probe')) {
      data = { extensionId: 'a'.repeat(32), presenceTicket: 't'.repeat(43) }
    } else if (url.pathname.endsWith('/models')) {
      data = { defaultProvider: 'deepseek', models: [{ provider: 'deepseek', label: 'DeepSeek', thinkingLevels: [] }] }
    } else if (url.pathname.endsWith('/chat/stream')) {
      sent.push(route.request().postDataJSON())
      return route.fulfill({ contentType: 'text/event-stream', body:
        'data:__CONV_ID__:101\n\ndata:__REPLY__:{"content":"收到消息"}\n\ndata:[DONE]\n\n' })
    }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/ai-chat')
  const ready = page.getByText(/浏览器助手已就绪/)
  await expect(ready).toBeVisible()
  const input = page.getByRole('textbox', { name: '消息内容' })
  await input.fill('请查看网页')
  await input.press('Enter')
  await expect.poll(() => sent.length).toBe(1)
  expect(sent[0]).toMatchObject({ browserOnDemand: true, browserPresenceId: 'p'.repeat(43) })
  await expect(page.getByText('收到消息')).toBeVisible()
  await page.evaluate(() => window.dispatchEvent(new Event('qa-offline')))
  await expect(ready).toHaveCount(0)
  await input.fill('继续')
  await input.press('Enter')
  await expect.poll(() => sent.length).toBe(2)
  expect(sent[1]).not.toHaveProperty('browserPresenceId')
  expect(sent[1]).not.toHaveProperty('browserOnDemand')
})

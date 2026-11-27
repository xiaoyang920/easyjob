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
  await card.getByRole('button', { name: '交还 AI 继续' }).evaluate((button: HTMLButtonElement) => {
    button.click()
    button.click()
  })
  await expect(page.getByText('已交还并继续检查网页。')).toBeVisible()
  await expect(card).toHaveCount(0)
  await expect(page.locator('.message-item.assistant')).toHaveCount(1)
  expect(resumes).toEqual([{ conversationId: '101', runId: pause.runId, pauseId: pause.pauseId }])
})

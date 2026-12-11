import { expect, test } from '@playwright/test'

for (const generic of [false, true]) test(`refresh restores the ${generic ? 'remote MCP' : 'GitHub'} approval and confirmation resumes once`, async ({ page }) => {
  const payload = {
    kind: 'tool_approval', runId: 'tool-write-run', approvalId: 'a'.repeat(64),
    toolLabel: generic ? '个人连接器 · update_repo' : '创建 GitHub Issue',
    targetLabel: generic ? 'tools.example.com' : 'example/project',
    operation: generic ? 'personal_repo.update_repo' : 'github.create_issue',
    arguments: { owner: 'example', repo: 'project', title: '修正文档标题', body: '第一行\n<script>第二行</script>' },
  }
  const requests: unknown[] = []
  await page.addInitScript(() => {
    localStorage.setItem('token', `qa.${btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 }))}.test`)
    localStorage.setItem('userId', '7')
  })
  await page.routeWebSocket('**/*', socket => socket.close())
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    let data: unknown = []
    if (path.endsWith('/agent/conversations')) data = [{ conversationId: '101', title: '提交 Issue' }]
    if (path.endsWith('/agent/conversations/101')) data = { conversationId: '101', title: '提交 Issue' }
    if (path.endsWith('/messages')) data = { items: [
      { messageId: '1', role: 'user', content: '帮我提一个 Issue' },
      { role: 'assistant', runId: payload.runId, content: '', interrupted: true, interruptPayload: payload, isDraft: false },
    ] }
    if (path.endsWith('/101/run')) {
      data = { runId: payload.runId, status: 'awaiting_approval', result: { interrupted: payload } }
    }
    if (path.endsWith('/chat/resume/stream')) {
      requests.push(route.request().postDataJSON())
      return route.fulfill({ contentType: 'text/event-stream', body: [
        'data:__CONV_ID__:101', 'data:__RUN_ID__:tool-write-run',
        'data:__REPLY__:{"content":"已创建 GitHub Issue。"}',
        'data:__PROGRESS__:done', 'data:[DONE]', '',
      ].join('\n\n') })
    }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/ai-chat?conversationId=101')
  const approve = page.getByRole('button', { name: '确认执行', exact: true })
  await expect(approve).toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: payload.toolLabel })).toBeVisible()
  await expect(page.getByText(payload.targetLabel, { exact: true })).toBeVisible()
  await expect(page.getByText('project', { exact: true })).toHaveCount(generic ? 1 : 0)
  await expect(page.getByText(/<script>第二行<\/script>/)).toBeVisible()
  await expect(page.getByRole('button', { name: '保存草稿' })).toHaveCount(0)
  expect(requests).toHaveLength(0)
  await approve.evaluate((button: HTMLButtonElement) => {
    button.click()
    button.click()
  })
  await expect(page.getByText('已创建 GitHub Issue。')).toBeVisible()
  expect(requests).toEqual([{ conversationId: '101', action: 'approve', runId: payload.runId,
    approvalId: payload.approvalId }])
})

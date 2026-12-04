import { expect, test } from '@playwright/test'

test('AI plugins can enable, finish authorization with the current account, and disconnect', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', `test.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))}.signature`)
    localStorage.setItem('userId', '7')
  })
  const plugin = { id: 'github', name: 'GitHub 仓库资料', description: '读取仓库资料。',
    available: true, enabled: false, connected: false }
  const base = '/api/agent/plugins'
  await page.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    let data: unknown = []
    if (path === base + '/github') plugin.enabled = request.postDataJSON().enabled
    if (path === base + '/github/oauth/start') {
      data = { authorizationUrl: 'https://github.com/login/oauth/authorize?state=fixture' }
    } else if (path === base + '/github/oauth/finish') {
      expect(request.headers().authorization).toMatch(/^Bearer test\./)
      expect(request.postDataJSON()).toEqual({ code: 'code-7', state: 'fixture' })
      expect(new URL(page.url()).search).toBe('')
      plugin.connected = true
    } else if (path === base + '/github/connection') {
      plugin.connected = false
    }
    if (path.startsWith(base) && !path.endsWith('/oauth/start')) data = [{ ...plugin }]
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.route('https://github.com/login/oauth/authorize?state=fixture', route =>
    route.fulfill({ status: 200, contentType: 'text/html', body: '<title>Simulated GitHub OAuth</title>' }))
  await page.goto('/ai-plugins')
  await page.getByRole('button', { name: '启用', exact: true }).click()
  await expect(page.getByRole('button', { name: '连接 GitHub', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '连接 GitHub', exact: true }).click()
  await expect(page).toHaveTitle('Simulated GitHub OAuth')
  await page.goto('/ai-plugins/callback?state=fixture&code=code-7')
  await expect(page.getByText('GitHub 已连接', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '解除连接' }).click()
  await expect(page.getByText('未连接 GitHub', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '连接 GitHub', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '停用', exact: true })).toBeVisible()
})

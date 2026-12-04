import { expect, test } from '@playwright/test'

test('admin publishes selected MCP tools and users can enable the new plugin', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', `test.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 }))}.signature`)
    localStorage.setItem('userId', '7')
  })
  const base = '/api/agent/admin/mcp-plugins'
  const plugin = { id: 'docs', name: '文档检索', description: '查阅产品文档', endpoint: 'https://tools.example.org/mcp',
    version: 1, published: false, toolNames: ['search-docs'] }
  let enabled = false
  await page.route('**/api/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    let data: unknown = []
    if (path === '/api/admin/me') data = { userId: '7', role: 2, permissions: [] }
    if (path === '/api/admin/overview') data = { rules: [] }
    if (path === base && plugin.published) data = [plugin]
    if (path === base + '/inspect') {
      expect(req.postDataJSON().endpoint).toBe(plugin.endpoint)
      data = { fingerprint: 'snapshot', tools: [
        { name: 'search-docs', description: 'Find docs', eligible: true },
        { name: 'write-docs', description: 'Edit docs', eligible: false, reason: '非只读工具' },
      ] }
    }
    if (path === base + '/docs') {
      expect(req.postDataJSON()).toMatchObject({ fingerprint: 'snapshot', toolNames: ['search-docs'], expectedVersion: 0 })
      plugin.published = true
      data = [plugin]
    }
    if (path === '/api/agent/plugins/docs') enabled = req.postDataJSON().enabled
    if (path === '/api/agent/plugins/docs' || path === '/api/agent/plugins') {
      data = plugin.published ? [{ ...plugin, available: true, enabled, connected: true }] : []
    }
    await route.fulfill({ json: { code: 200, data } })
  })

  await page.goto('/admin?section=mcpPlugins')
  await page.getByLabel('插件标识').fill(plugin.id)
  await page.getByLabel('名称').fill(plugin.name)
  await page.getByLabel('用途').fill(plugin.description)
  await page.getByLabel('MCP 地址').fill(plugin.endpoint)
  await page.getByRole('button', { name: '读取工具' }).click()
  await expect(page.getByRole('checkbox', { name: /write-docs/ })).toBeDisabled()
  await page.getByRole('checkbox', { name: /search-docs/ }).check()
  await page.getByRole('button', { name: '发布所选工具' }).click()
  await expect(page.getByText('插件已发布，用户可以在智能助手中启用。')).toBeVisible()
  await page.goto('/ai-plugins')
  await page.getByRole('button', { name: '启用', exact: true }).click()
  await expect(page.getByRole('button', { name: '停用', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '连接 GitHub' })).toHaveCount(0)
})

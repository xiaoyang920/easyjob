import { expect, test } from '@playwright/test'

test('admin publishes MCP tools with a workflow and users can enable the bundle', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', `test.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 }))}.signature`)
    localStorage.setItem('userId', '7')
  })
  const base = '/api/agent/admin/mcp-plugins'
  const plugin = { id: 'docs', name: '文档检索', description: '查阅产品文档', endpoint: 'https://tools.example.org/mcp',
    version: 1, published: false, toolNames: ['search-docs'] }
  const skill = { name: '文档研究', description: '整理术语和使用说明', instructions: '先查询官方文档，再按主题归纳。' }
  let enabled = false
  await page.route('**/api/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    let data: unknown = []
    if (path === '/api/admin/me') data = { userId: '7', role: 2, permissions: [] }
    if (path === '/api/admin/overview') data = { rules: [] }
    if (path === base && plugin.published) data = [{ ...plugin, skill }]
    if (path === base + '/inspect') {
      expect(req.postDataJSON().endpoint).toBe(plugin.endpoint)
      data = { fingerprint: 'snapshot', tools: [
        { name: 'search-docs', description: 'Find docs', eligible: true },
        { name: 'write-docs', description: 'Edit docs', eligible: false, reason: '非只读工具' },
      ] }
    }
    if (path === base + '/docs') {
      expect(req.postDataJSON()).toMatchObject({
        fingerprint: 'snapshot', toolNames: ['search-docs'], expectedVersion: 0, skill,
      })
      plugin.published = true
      data = [{ ...plugin, skill }]
    }
    if (path === '/api/agent/plugins/docs') enabled = req.postDataJSON().enabled
    if (path === '/api/agent/plugins/docs' || path === '/api/agent/plugins') {
      data = plugin.published ? [{ ...plugin, available: true, enabled, connected: true,
        skill: { name: skill.name, description: skill.description } }] : []
    }
    await route.fulfill({ json: { code: 200, data } })
  })

  await page.goto('/admin?section=mcpPlugins')
  await page.getByLabel('插件标识').fill(plugin.id)
  await page.getByLabel('名称').fill(plugin.name)
  await page.getByLabel('用途').fill(plugin.description)
  await page.getByLabel('MCP 地址').fill(plugin.endpoint)
  await page.getByRole('checkbox', { name: '附带工作流程（Skill）' }).check()
  await page.getByLabel('流程名称').fill(skill.name)
  await page.getByLabel('适用场景').fill(skill.description)
  await page.getByLabel('流程步骤').fill(skill.instructions)
  await page.getByRole('button', { name: '读取工具' }).click()
  await expect(page.getByRole('checkbox', { name: /write-docs/ })).toBeDisabled()
  await page.getByRole('checkbox', { name: /search-docs/ }).check()
  await page.getByRole('button', { name: '发布所选工具' }).click()
  await expect(page.getByText('插件已发布，用户可以在智能助手中启用。')).toBeVisible()
  await page.getByRole('button', { name: '编辑', exact: true }).click()
  await expect(page.getByLabel('流程步骤')).toHaveValue(skill.instructions)
  await page.goto('/ai-plugins')
  await expect(page.getByText(skill.name, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '启用', exact: true }).click()
  await expect(page.getByRole('button', { name: '停用', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '连接 GitHub' })).toHaveCount(0)
})

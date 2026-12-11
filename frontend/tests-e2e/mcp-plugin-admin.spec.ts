import { expect, test } from '@playwright/test'

test('admin publishes MCP tools with a workflow and users can enable the bundle', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', `test.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 }))}.signature`)
    localStorage.setItem('userId', '7')
  })
  const base = '/api/agent/admin/mcp-plugins'
  const plugin = { id: 'docs', name: '文档检索', description: '查阅产品文档', endpoint: 'https://tools.example.org/mcp',
    version: 1, published: true, toolNames: ['search-docs'] }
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
        fingerprint: 'snapshot', toolNames: ['search-docs'], expectedVersion: 1, skill,
      })
      plugin.published = true
      data = [{ ...plugin, skill }]
    }
    if (path === '/api/agent/plugins/docs') enabled = req.postDataJSON().enabled
    if (path === '/api/agent/plugins/skills' && plugin.published) {
      data = [{ pluginId: 'docs', pluginName: plugin.name, name: skill.name, description: skill.description, enabled: true }]
    }
    if (path === '/api/agent/plugins/docs' || path === '/api/agent/plugins') {
      data = plugin.published ? [{ ...plugin, available: true, enabled, connected: true,
        skill: { name: skill.name, description: skill.description } }] : []
    }
    await route.fulfill({ json: { code: 200, data } })
  })

  await page.goto('/admin?section=mcpPlugins')
  await page.getByRole('button', { name: '编辑', exact: true }).click()
  await page.getByLabel('名称', { exact: true }).fill(plugin.name)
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
  await page.getByRole('button', { name: '技能', exact: true }).click()
  await expect(page.getByText(skill.name, { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '已安装', exact: true }).click()
  await page.getByRole('button', { name: '启用', exact: true }).click()
  await expect(page.getByRole('button', { name: '停用', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '连接 GitHub' })).toHaveCount(0)
})

test('submit private and public plugins, review a listing, and acquire it from the shop', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', `test.${btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 }))}.signature`)
    localStorage.setItem('userId', '7')
  })
  const endpoint = 'https://tools.example.org/mcp'
  const base = '/api/agent/admin/mcp-plugins'
  const item = { id: 'docs_shop', name: '文档助手', description: '检索项目文档', endpoint,
    marketplace: { category: '开发工具', example: '查找部署说明', coinPrice: 12 } }
  let privateSubmitted = false
  let publicSubmitted = false
  let approved = false
  let acquired = false
  const registered = { ...item, submitted: true, published: false, version: 1, toolNames: ['search-docs'] }
  await page.route('**/api/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    let data: unknown = []
    if (path === '/api/admin/me') data = { userId: '7', role: 2, permissions: [] }
    if (path === '/api/admin/overview') data = { rules: [] }
    if (path === '/api/agent/plugins/submissions') {
      if (req.method() === 'POST') {
        const body = req.postDataJSON()
        if (body.name === '私人笔记') {
          expect(body.marketplace).toBeNull()
          privateSubmitted = true
        } else {
          expect(body).toMatchObject({ name: item.name, endpoint, marketplace: item.marketplace })
          publicSubmitted = true
        }
      }
      data = [
        ...(privateSubmitted ? [{ id: 'private_docs', name: '私人笔记', status: 'pending' }] : []),
        ...(publicSubmitted ? [{ ...item, status: approved ? 'approved' : 'pending' }] : []),
      ]
    }
    if (path === base + '/submissions' && publicSubmitted && !approved) data = [item]
    if (path === base + '/submissions/docs_shop/inspect') {
      expect(req.postDataJSON()).toEqual({})
      data = { fingerprint: 'snapshot', tools: [{ name: 'search-docs', description: 'Read docs', eligible: true }] }
    }
    if (path === base + '/inspect') {
      expect(req.postDataJSON()).toEqual({ endpoint })
      data = { fingerprint: 'snapshot', tools: [{ name: 'search-docs', description: 'Read docs', eligible: true }] }
    }
    if (path === base + '/submissions/docs_shop/review') {
      expect(req.postDataJSON()).toEqual({ decision: 'approve', note: '', fingerprint: 'snapshot', toolNames: ['search-docs'] })
      approved = true
      registered.published = true
    }
    if (path === base && approved) data = [registered]
    if (path === base + '/docs_shop/unpublish') {
      expect(req.postDataJSON()).toEqual({ expectedVersion: 1 })
      Object.assign(registered, { published: false, version: 2 })
      data = [registered]
    }
    if (path === base + '/docs_shop' && req.method() === 'PUT') {
      expect(req.postDataJSON()).toMatchObject({
        name: '新版文档助手', expectedVersion: 2, fingerprint: 'snapshot', toolNames: ['search-docs'],
      })
      Object.assign(registered, { name: '新版文档助手', published: true, version: 3 })
      data = [registered]
    }
    if (path === '/api/coins/plugins' && registered.published) data = [{ ...registered, ...item.marketplace, acquired }]
    if (path === '/api/coins/plugins/docs_shop/acquire') {
      expect(req.postDataJSON()).toEqual({ expectedPrice: 12 })
      acquired = true
      data = { acquired, balance: 88 }
    }
    if (path === '/api/agent/plugins' && acquired) data = [{ ...item, available: true, enabled: false, connected: true }]
    await route.fulfill({ json: { code: 200, data } })
  })

  await page.goto('/ai-plugins')
  await page.getByText('提交插件', { exact: true }).click()
  await expect(page.getByLabel('价格（硬币）')).toHaveCount(0)
  await page.getByLabel('上传 JSON 插件配置').setInputFiles({
    name: 'plugin.json', mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify({ name: '私人笔记', description: '查看我的笔记', endpoint })),
  })
  await expect(page.getByLabel('插件名称')).toHaveValue('私人笔记')
  await page.getByRole('button', { name: '提交审核' }).click()
  await expect(page.getByText('仅自己使用 · 待审核')).toBeVisible()

  await page.getByText('提交插件', { exact: true }).click()
  await page.getByLabel('插件名称').fill(item.name)
  await page.getByLabel('用途简介').fill(item.description)
  await page.getByLabel('MCP 服务地址').fill(endpoint)
  await page.getByRole('combobox', { name: /发布方式/ }).selectOption('public')
  await page.getByLabel('商城分类').fill(item.marketplace.category)
  await page.getByLabel('使用示例').fill(item.marketplace.example)
  await page.getByLabel('价格（硬币）').fill('12')
  await page.getByRole('button', { name: '提交审核' }).click()
  await expect(page.getByText('公开上架 · 待审核')).toBeVisible()

  await page.goto('/admin?section=mcpPlugins')
  await page.getByRole('button', { name: '审核', exact: true }).click()
  await expect(page.getByText('公开上架 · 开发工具 · 12 硬币')).toBeVisible()
  await page.getByRole('button', { name: '读取工具' }).click()
  await page.getByRole('checkbox', { name: /search-docs/ }).check()
  await page.getByRole('button', { name: '通过并发布所选工具' }).click()
  await expect(page.getByText('插件审核已通过。')).toBeVisible()

  await page.goto('/growth-shop?tab=plugins')
  await page.getByRole('button', { name: '用 12 硬币获取' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确定', exact: true }).click()
  await page.getByRole('link', { name: /已添加 · 管理插件/ }).click()
  await expect(page.getByRole('button', { name: '启用', exact: true })).toBeVisible()

  await page.goto('/admin?section=mcpPlugins')
  await page.getByRole('button', { name: '停用', exact: true }).click()
  await page.getByRole('button', { name: '编辑并重新发布' }).click()
  await page.getByLabel('名称').fill('新版文档助手')
  await page.getByRole('button', { name: '读取工具' }).click()
  await page.getByRole('button', { name: '发布所选工具' }).click()
  await expect(page.getByRole('heading', { name: '新版文档助手' })).toBeVisible()
})

import { expect, test } from '@playwright/test'

test('Feishu self-service starts after review and completes both official authorization steps', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'test.' + btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 })) + '.signature')
    localStorage.setItem('userId', '7')
  })
  const base = '/api/agent/plugins'
  const registrationUrl = 'https://open.feishu.cn/page/cli?user_code=fixture'
  const authorizationUrl = 'https://accounts.feishu.cn/oauth/device?code=fixture'
  const setupId = 'a'.repeat(32)
  const plugin = { id: 'feishu', name: '飞书', category: '办公协同', description: '搜索和读取飞书文档与消息。',
    authMode: 'oauth2', available: true, enabled: false, connected: false }
  let approved = false, installed = false, registered = false, authorized = false
  await page.routeWebSocket('**/ws/chat', () => {})
  await page.route('**/api/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    let data: unknown = []
    if (path === base + '/catalog') {
      data = [{ ...plugin, installed, reviewStatus: approved ? 'approved' : 'pending' }]
    } else if (path === '/api/coins/plugins/feishu/acquire') {
      expect(approved).toBe(true)
      installed = true
    } else if (path === base + '/feishu') {
      plugin.enabled = req.postDataJSON().enabled
      data = [{ ...plugin }]
    } else if (path === base + '/feishu/oauth/start') {
      expect(plugin.enabled).toBe(true)
      data = { setupId, stage: 'register', authorizationUrl: registrationUrl, retryAfterMs: 50 }
    } else if (path === base + '/feishu/oauth/status') {
      expect(req.postDataJSON()).toEqual({ setup_id: setupId })
      if (authorized) {
        plugin.connected = true
        data = { stage: 'connected' }
      } else {
        data = { setupId, stage: registered ? 'authorize' : 'register',
          authorizationUrl: registered ? authorizationUrl : registrationUrl, retryAfterMs: 50 }
      }
    } else if (path === base + '/feishu/connection') {
      expect(req.method()).toBe('DELETE')
      plugin.connected = false
      data = [{ ...plugin }]
    } else if (path === base && installed) {
      data = [{ ...plugin }]
    }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.context().route(registrationUrl, route => {
    registered = true
    return route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<title>模拟飞书登录</title>' })
  })
  await page.context().route(authorizationUrl, route => {
    authorized = true
    return route.fulfill({ contentType: 'text/html; charset=utf-8', body: '<title>模拟飞书授权</title>' })
  })
  await page.goto('/ai-plugins')
  await expect(page.getByText('没有匹配的连接器')).toBeVisible()
  await expect(page.getByRole('heading', { name: '飞书', exact: true })).toHaveCount(0)
  approved = true
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await page.getByRole('button', { name: '选择 飞书', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '连接飞书' })
  await expect(dialog.getByLabel('使用示例')).toBeVisible()
  await dialog.getByRole('button', { name: '连接飞书账号' }).click()
  const login = page.waitForEvent('popup')
  await dialog.getByRole('link', { name: '在飞书登录并确认' }).click()
  const loginPage = await login
  await expect(loginPage).toHaveTitle('模拟飞书登录')
  await loginPage.close()
  const consent = page.waitForEvent('popup')
  await dialog.getByRole('link', { name: '前往飞书确认权限' }).click()
  const consentPage = await consent
  await expect(consentPage).toHaveTitle('模拟飞书授权')
  await consentPage.close()
  await expect(page.getByText('飞书已连接', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '解除连接' }).click()
  await expect(page.getByRole('button', { name: '连接飞书', exact: true })).toBeVisible()
})

test('QQ Mail is reviewed before acquisition and connects with email and an authorization code', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'test.' + btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 })) + '.signature')
    localStorage.setItem('userId', '7')
  })
  const base = '/api/agent/plugins'
  const mail = { id: 'qq_mail', name: 'QQ 邮箱', description: '搜索和阅读邮件，经确认后发送。',
    authMode: 'mail_code', available: true, category: '办公协同' }
  let approved = false, installed = false, connected = false
  let connectionAttempts = 0
  await page.routeWebSocket('**/ws/chat', () => {})
  await page.route('**/api/**', async route => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    let data: unknown = []
    if (path === base + '/catalog') {
      data = [{ ...mail, installed, reviewStatus: approved ? 'approved' : 'pending' }]
    } else if (path === '/api/coins/plugins/qq_mail/acquire') {
      expect(approved).toBe(true)
      expect(req.postDataJSON()).toEqual({ expectedPrice: 0 })
      installed = true
    } else if (path === base || path === base + '/qq_mail/connection') {
      if (req.method() === 'PUT') {
        connectionAttempts += 1
        expect(req.postDataJSON()).toEqual({ email: 'example@qq.com', code: 'abcdefghijklmnop' })
        connected = true
      } else if (req.method() === 'DELETE') {
        connected = false
      }
      data = installed ? [{ ...mail, connected, enabled: connected }] : []
    }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/ai-plugins')
  await expect(page.getByText('没有匹配的连接器')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'QQ 邮箱', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '选择 QQ 邮箱' })).toHaveCount(0)
  approved = true
  await page.getByRole('button', { name: '刷新', exact: true }).click()
  await page.getByRole('button', { name: '选择 QQ 邮箱' }).click()
  const dialog = page.getByRole('dialog', { name: 'QQ 邮箱' })
  await expect(dialog).toBeVisible()
  expect(await dialog.evaluate(node => node.closest('.page-frame'))).toBeNull()
  await dialog.locator('.el-dialog__headerbtn').click({ trial: true })
  await dialog.getByLabel('QQ 邮箱地址').fill('example@qq.com')
  await dialog.getByLabel('邮箱授权码').fill('fake1234')
  await dialog.getByRole('button', { name: '验证并连接' }).click()
  await expect(dialog.getByRole('alert')).toHaveText('请输入 QQ 邮箱生成的 16 位授权码。')
  expect(connectionAttempts).toBe(0)
  await dialog.getByLabel('邮箱授权码').fill('abcdefghijklmnop')
  await dialog.getByRole('button', { name: '验证并连接' }).click()
  await expect(page.getByRole('button', { name: '更新凭据' })).toBeVisible()
  await page.getByRole('button', { name: '解除连接' }).click()
  await expect(page.getByRole('button', { name: '连接', exact: true })).toBeVisible()
})

test('standalone skills import markdown, await review and can be enabled after acquisition', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'test.' + btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 })) + '.signature')
    localStorage.setItem('userId', '7')
  })
  const id = 'skill_' + 'a'.repeat(24)
  const skill = { name: '项目周报', description: '梳理项目进展', instructions: '按项目罗列已完成事项。' }
  const marketplace = { category: '办公', example: '整理上周工作进展', coinPrice: 0 }
  const base = '/api/agent/plugins'
  const admin = '/api/agent/admin/mcp-plugins/submissions'
  const markdown = '---\nname: 项目周报\ndescription: 梳理项目进展\n---\n按项目罗列已完成事项。'
  let submitted = false, approved = false, acquired = false, enabled = false
  await page.routeWebSocket('**/ws/chat', () => {})
  await page.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    let data: unknown = []
    if (path === '/api/admin/me') data = { userId: '7', role: 2, permissions: [] }
    if (path === '/api/admin/overview') data = { rules: [] }
    if (path === base + '/skills/import') {
      expect(request.postDataJSON()).toEqual({ markdown })
      data = skill
    } else if (path === base + '/skill-submissions') {
      if (request.method() === 'POST') {
        expect(request.postDataJSON()).toEqual({ skill, marketplace })
        submitted = true
      } else if (submitted) {
        data = [{ id, ...skill, marketplace, status: approved ? 'approved' : 'pending' }]
      }
    } else if (path === admin && submitted && !approved) {
      data = [{ id, ...skill, skill, kind: 'skill', marketplace }]
    } else if (path === `${admin}/${id}/review`) {
      expect(request.postDataJSON()).toEqual({ decision: 'approve', note: '' })
      approved = true
    } else if (path === '/api/coins/plugins' && approved) {
      data = [{ id, ...skill, ...marketplace, acquired }]
    } else if (path === `/api/coins/plugins/${id}/acquire`) {
      expect(request.postDataJSON()).toEqual({ expectedPrice: 0 })
      acquired = true
      data = { acquired, balance: 100 }
    } else if (path === base + '/skills' && acquired) {
      data = [{ id, name: skill.name, description: skill.description, enabled, public: true }]
    } else if (path === `${base}/skills/${id}`) {
      expect(acquired).toBe(true)
      enabled = request.postDataJSON().enabled
    }
    await route.fulfill({ json: { code: 200, data } })
  })

  await page.goto('/ai-plugins?tab=skills')
  await page.getByRole('button', { name: /上传技能/ }).click()
  const dialog = page.getByRole('dialog', { name: '上传技能' })
  await expect(dialog).toBeVisible()
  expect(await dialog.evaluate(node => node.closest('.page-frame'))).toBeNull()
  await dialog.locator('.el-dialog__headerbtn').click({ trial: true })
  await expect(dialog.getByLabel('硬币价格')).toHaveCount(0)
  await dialog.getByLabel('导入 SKILL.md').setInputFiles({
    name: 'SKILL.md', mimeType: 'text/markdown', buffer: Buffer.from(markdown),
  })
  await expect(dialog.getByLabel('工作步骤', { exact: true })).toHaveValue(skill.instructions)
  await dialog.getByLabel('发布方式').selectOption('public')
  await dialog.getByLabel('分类').fill(marketplace.category)
  await dialog.getByLabel('使用示例').fill(marketplace.example)
  await dialog.getByRole('button', { name: '提交审核' }).click()
  await expect(page.getByText('待审核', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '启用技能' })).toHaveCount(0)

  await page.goto('/admin?section=mcpPlugins')
  await page.getByRole('button', { name: '审核', exact: true }).click()
  await expect(page.getByText(skill.instructions)).toBeVisible()
  await page.getByRole('button', { name: '通过审核' }).click()
  await expect(page.getByText('技能审核已通过。')).toBeVisible()

  await page.goto('/growth-shop?tab=plugins')
  await page.getByRole('button', { name: '免费添加' }).click()
  await page.getByRole('link', { name: /管理技能/ }).click()
  await expect(page).toHaveURL(/tab=skills/)
  await page.getByRole('button', { name: '启用技能' }).click()
  await expect(page.getByRole('button', { name: '停用技能' })).toBeVisible()
})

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
  await page.getByRole('button', { name: '已安装', exact: true }).click()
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

test('a preset submission displays review status and uses separate review and connection credentials', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'test.' + btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 })) + '.signature')
    localStorage.setItem('userId', '7')
  })
  let submitted = false, approved = false, connected = false
  let icon = ''
  const entry = { id: 'submitted_docs', name: 'Context7', description: '团队文档', authMode: 'bearer',
    personal: true, available: true, enabled: false }
  const endpoint = 'https://mcp.context7.com/mcp'
  const base = '/api/agent/plugins'
  await page.routeWebSocket('**/ws/chat', () => {})
  await page.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    let data: unknown = []
    if (path === base + '/catalog') {
      data = [{ ...entry, id: 'context7', endpoint, category: '开发工具', installed: approved,
        reviewStatus: submitted && !approved ? 'pending' : null }]
    } else if (path === base + '/submissions') {
      if (request.method() === 'POST') {
        expect(request.postDataJSON()).toMatchObject({ name: entry.name, endpoint,
          authMode: 'bearer', marketplace: null, reviewCredential: 'review-fixture-token' })
        icon = request.postDataJSON().icon
        expect(icon).toMatch(/^data:image\/webp;base64,/)
        expect(request.postDataJSON()).not.toHaveProperty('token')
        submitted = true
      } else if (submitted) {
        data = [{ ...entry, icon, status: approved ? 'approved' : 'pending' }]
      }
    } else if (path === base + '/submitted_docs/connection') {
      expect(approved).toBe(true)
      expect(request.postDataJSON()).toEqual({ token: 'fixture-token' })
      connected = true
    } else if (path === base && approved) data = [{ ...entry, icon, connected }]
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/ai-plugins')
  await page.getByRole('button', { name: '选择 Context7' }).click()
  await expect(page.getByLabel('MCP 服务地址')).toHaveValue(endpoint)
  const image = await page.evaluate(() => {
    const canvas = document.createElement('canvas')
    canvas.width = 64
    canvas.height = 64
    canvas.getContext('2d')!.fillRect(0, 0, 64, 64)
    return canvas.toDataURL('image/png').split(',')[1]!
  })
  await page.getByLabel('上传插件图标').setInputFiles({
    name: 'docs.png', mimeType: 'image/png', buffer: Buffer.from(image, 'base64'),
  })
  await expect(page.getByAltText('插件图标预览')).toBeVisible()
  await page.getByLabel('审核凭据').fill('review-fixture-token')
  await page.getByRole('button', { name: '提交审核' }).click()
  await expect(page.getByText('仅自己使用 · 待审核')).toBeVisible()
  await expect(page.getByRole('button', { name: '选择 Context7' })).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Context7', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '已安装', exact: true }).click()
  await expect(page.getByText('还没有添加连接器')).toBeVisible()
  approved = true
  await page.reload()
  await page.getByRole('button', { name: '已添加', exact: true }).click()
  await expect(page.locator('.uploaded-plugin-icon')).toHaveAttribute('src', icon)
  await page.getByRole('button', { name: '连接', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: entry.name })
  await dialog.getByLabel('Bearer Token').fill('fixture-token')
  await dialog.getByRole('button', { name: '验证并连接' }).click()
  await expect(page.getByText('已连接 · 个人')).toBeVisible()
})

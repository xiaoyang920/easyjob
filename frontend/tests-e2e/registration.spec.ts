import { test, expect, type Page } from '@playwright/test'

// Exercise the real forms and navigation with isolated APIs; no real users or emails are created.
async function setup(page: Page, fail = false) {
  const identity = { token: 'qa.' + Buffer.from(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 })).toString('base64url') + '.test',
    userId: '9007199254740993', nickName: '新读者', email: 'register@example.invalid', avatar: null }
  const calls: string[] = []
  const feedCalls: { page: string | null; authorization?: string }[] = []
  const submitted: any[] = []
  await page.routeWebSocket('**/ws/**', () => {})
  await page.route('**/api/**', async route => {
    const request = route.request()
    const url = new URL(request.url())
    calls.push(url.pathname)
    let data: any = []
    if (url.pathname === '/api/auth/login') {
      return route.fulfill({ json: { code: 200, status: 'success', data: identity } })
    }
    if (url.pathname === '/api/auth/register') {
      submitted.push(request.postDataJSON())
      if (fail) return route.fulfill({ json: { code: 400, status: 'error', message: '验证码错误' } })
      return route.fulfill({ headers: { 'Set-Cookie': 'easyjob_refresh=isolated-test; HttpOnly; SameSite=Strict; Path=/api/auth' },
        json: { code: 200, status: 'success', data: identity } })
    }
    if (url.pathname === '/api/auth/refresh') data = { token: identity.token, userId: identity.userId }
    else if (url.pathname.includes('/user/space/')) data = { ...identity, articleCount: 0, followerCount: 0, followingCount: 0 }
    else if (url.pathname.includes('/article/detail/')) data = { articleId: '700', title: '注册体验测试文章', content: '<p>保持当前阅读位置。</p>',
      authorId: '1', authorName: '作者', requiredLevel: 0, likeCount: 0, collectCount: 0 }
    else if (url.pathname.includes('/comment/')) data = { list: [], total: 0 }
    else if (url.pathname === '/api/recommendation/feed') {
      const authorization = request.headers()['authorization']
      feedCalls.push({ page: url.searchParams.get('page'), authorization })
      data = {
        page: Number(url.searchParams.get('page') || 1),
        size: Number(url.searchParams.get('size') || 12),
        more: true,
        sources: { article: 'elasticsearch', video: 'mysql' },
        items: [{
          kind: 'article',
          id: '701',
          reason: '近期发布',
          item: { articleId: '701', title: authorization ? '登录后个性化推荐' : '游客公开推荐',
            authorName: '作者', requiredLevel: 0, readableNow: true, publishedAt: 1798328207000 },
        }],
      }
    }
    else if (url.pathname === '/api/article/recommend') {
      const authorization = request.headers()['authorization']
      feedCalls.push({ page: url.searchParams.get('page'), authorization })
      data = { records: [{ articleId: '701', title: authorization ? '登录后个性化推荐' : '游客公开推荐',
        authorName: '作者', requiredLevel: 0, readableNow: true }], total: 13, pages: 2 }
    }
    else if (url.pathname === '/api/creations' || url.pathname === '/api/article/work' || url.pathname === '/api/article/list')
      data = { records: [], total: 0, pages: 1 }
    else if (url.pathname.endsWith('/total-unread-count') || url.pathname.endsWith('/unread-count')) data = 0
    else if (url.pathname === '/api/agent/run-overview') data = { items: [], serverTime: new Date().toISOString() }
    return route.fulfill({ json: { code: 200, status: 'success', data } })
  })
  return { identity, calls, submitted, feedCalls }
}

async function register(page: Page) {
  const form = page.locator('.register-form')
  await expect(form).toBeVisible()
  await form.getByPlaceholder('请输入昵称', { exact: true }).fill('新读者')
  await form.getByPlaceholder('请输入邮箱地址', { exact: true }).fill('register@example.invalid')
  await form.getByPlaceholder('请输入邮箱验证码', { exact: true }).fill('123456')
  await form.getByPlaceholder('请输入密码', { exact: true }).fill('test-password')
  await form.getByPlaceholder('请再次输入密码', { exact: true }).fill('test-password')
  await form.getByRole('button', { name: '注册', exact: true }).click()
}

for (const viewport of [{ name: 'desktop', width: 1440 }, { name: 'mobile', width: 390 }]) {
  test(`header auth buttons open and reopen on an already mounted homepage (${viewport.name})`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: 844 })
    await setup(page)
    await page.goto('/')
    await expect(page.locator('.home-page')).toBeVisible()
    for (const label of ['登录', '注册', '登录', '注册']) {
      await page.getByRole('banner', { name: '站点导航' }).getByRole('button', { name: label, exact: true }).click()
      const form = page.locator(label === '登录' ? '.login-form' : '.register-form')
      await expect(form).toBeVisible()
      await expect(page.getByRole('dialog')).toHaveCount(1)
      await page.getByRole('dialog').getByRole('button', { name: 'Close this dialog' }).click()
      await expect(form).toHaveCount(0)
    }
  })
}

test('login from the homepage header submits once and updates the account menu', async ({ page }) => {
  const { calls, identity, feedCalls } = await setup(page)
  await page.goto('/')
  await expect(page.getByText('游客公开推荐', { exact: true })).toBeVisible()
  await page.getByRole('banner', { name: '站点导航' }).getByRole('button', { name: '登录', exact: true }).click()
  const form = page.locator('.login-form').getByRole('tabpanel', { name: '密码登录', exact: true })
  const forgotPassword = form.getByRole('link', { name: '忘记密码？' })
  await expect(forgotPassword).toHaveAttribute('href', '/password-reset')
  await expect(forgotPassword).toHaveCSS('font-size', '13px')
  await form.getByPlaceholder('请输入邮箱', { exact: true }).fill('register@example.invalid')
  await form.getByPlaceholder('请输入密码', { exact: true }).fill('test-password')
  await form.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '账户菜单', exact: true })).toBeVisible()
  await expect(page.getByText('登录后个性化推荐', { exact: true })).toBeVisible()
  expect(feedCalls).toEqual([{ page: '1', authorization: undefined }, { page: '1', authorization: `Bearer ${identity.token}` }])
  expect(calls.filter(path => path === '/api/auth/login')).toHaveLength(1)
  expect(await page.evaluate(() => localStorage.getItem('userId'))).toBe(identity.userId)
})

test('home loads the latest articles for guests and signed-in users during a recommendation failure', async ({ page }) => {
  const { identity } = await setup(page)
  const requests: { endpoint: string; authorization?: string }[] = []
  let recommendationsAvailable = false
  await page.route(/\/api\/(recommendation\/feed|article\/list)\?/, async route => {
    const request = route.request()
    const url = new URL(request.url())
    const authorization = request.headers()['authorization']
    const endpoint = url.pathname
    requests.push({ endpoint, authorization })
    if (endpoint.endsWith('/recommendation/feed') && !recommendationsAvailable) {
      return route.fulfill({ status: 503, json: { code: 503, message: '推荐暂不可用' } })
    }
    if (endpoint.endsWith('/recommendation/feed')) {
      return route.fulfill({ json: { code: 200, data: {
        page: 1,
        size: 12,
        more: false,
        sources: { article: 'elasticsearch', video: 'mysql' },
        items: [{ kind: 'article', id: '701', reason: '推荐', item: {
          articleId: '701', title: '恢复后的个性化推荐', authorName: '作者', requiredLevel: 0, readableNow: true,
        } }],
      } } })
    }
    const title = authorization ? '登录后最新发布' : '游客最新发布'
    return route.fulfill({ json: { code: 200, data: {
      records: [{ articleId: '701', title, authorName: '作者', requiredLevel: 0, readableNow: true }],
      pages: 1,
    } } })
  })
  await page.goto('/')
  await expect(page.getByText('游客最新发布', { exact: true })).toBeVisible()
  await expect(page.getByText('推荐暂时不可用，当前显示最新发布的内容。')).toBeVisible()

  await page.getByRole('banner', { name: '站点导航' }).getByRole('button', { name: '登录', exact: true }).click()
  const form = page.locator('.login-form').getByRole('tabpanel', { name: '密码登录', exact: true })
  await form.getByPlaceholder('请输入邮箱', { exact: true }).fill('register@example.invalid')
  await form.getByPlaceholder('请输入密码', { exact: true }).fill('test-password')
  await form.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByText('登录后最新发布', { exact: true })).toBeVisible()
  await expect(page.getByText('游客最新发布', { exact: true })).toHaveCount(0)
  expect(requests).toEqual([
    { endpoint: '/api/recommendation/feed', authorization: undefined },
    { endpoint: '/api/article/list', authorization: undefined },
    { endpoint: '/api/recommendation/feed', authorization: `Bearer ${identity.token}` },
    { endpoint: '/api/article/list', authorization: `Bearer ${identity.token}` },
  ])

  recommendationsAvailable = true
  await page.getByRole('button', { name: '推荐', exact: true }).click()
  await expect(page.getByText('恢复后的个性化推荐', { exact: true })).toBeVisible()
  await expect(page.getByText('推荐暂时不可用，当前显示最新发布的内容。')).toHaveCount(0)
})

test('homepage registration logs in immediately and survives refresh without another login request', async ({ page, context }) => {
  const { calls, submitted, identity } = await setup(page)
  await page.goto('/?register=true')
  await register(page)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '账户菜单', exact: true })).toBeVisible()
  await expect(page.getByText('注册成功，已自动登录', { exact: true })).toBeVisible()
  expect(await page.evaluate(() => localStorage.getItem('userId'))).toBe(identity.userId)
  expect(submitted).toEqual([{ nickName: '新读者', email: 'register@example.invalid', code: '123456', password: 'test-password' }])
  const cookie = (await context.cookies()).find(cookie => cookie.name === 'easyjob_refresh')
  expect(cookie?.httpOnly).toBe(true)
  await page.reload()
  await expect(page.getByRole('button', { name: '账户菜单', exact: true })).toBeVisible()
  expect(calls).toContain('/api/auth/refresh')
  expect(calls.filter(path => path === '/api/auth/register')).toHaveLength(1)
  expect(calls.some(path => path === '/api/auth/login' || path === '/api/auth/login-by-email')).toBe(false)
})

test('registration resumes the page that required authentication', async ({ page }) => {
  await setup(page)
  await page.goto('/?login=true&redirect=%2Fdraft-box')
  await page.locator('.login-form').getByText('立即注册', { exact: true }).click()
  await register(page)
  await expect(page).toHaveURL(/\/draft-box$/)
  await expect(page.getByRole('button', { name: '账户菜单', exact: true })).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

test('direct registration link preserves its redirect target', async ({ page }) => {
  await setup(page)
  await page.goto('/?register=true&redirect=%2Fdraft-box')
  await register(page)
  await expect(page).toHaveURL(/\/draft-box$/)
})

test('article registration stays on the article and refreshes the authenticated details', async ({ page }) => {
  const { calls, identity } = await setup(page)
  await page.goto('/article/700')
  await expect(page.getByRole('heading', { name: '注册体验测试文章', exact: true })).toBeVisible()
  await page.locator('.like-btn').first().click()
  await page.locator('.login-form').getByText('立即注册', { exact: true }).click()
  await register(page)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(page.getByText('注册成功，已自动登录', { exact: true })).toBeVisible()
  expect(new URL(page.url()).pathname).toBe('/article/700')
  expect(await page.evaluate(() => localStorage.getItem('userId'))).toBe(identity.userId)
  await expect.poll(() => calls.filter(path => path === '/api/article/detail/700').length).toBeGreaterThanOrEqual(2)
  expect(calls).not.toContain('/api/auth/login')
})

test('registration errors keep form input and never create a local login state', async ({ page }) => {
  await setup(page, true)
  await page.goto('/?register=true')
  await register(page)
  await expect(page.getByText('验证码错误', { exact: true })).toBeVisible()
  await expect(page.locator('.register-form')).toBeVisible()
  await expect(page.locator('.register-form').getByPlaceholder('请输入昵称', { exact: true })).toHaveValue('新读者')
  expect(await page.evaluate(() => localStorage.getItem('token'))).toBeNull()
  await expect(page.getByRole('button', { name: '账户菜单', exact: true })).toHaveCount(0)
})

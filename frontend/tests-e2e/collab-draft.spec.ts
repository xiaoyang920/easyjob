import { test, expect, type Page } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'

const invite = 'a300543f-9664-4218-9b41-45b22ef6b732'

async function signIn(page: Page, userId: string) {
  await page.addInitScript((sub) => {
    localStorage.setItem('userId', sub)
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub, exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  }, userId)
}

test('author starts a saved draft, invites a reader and writes back the confirmed version', async ({
  page,
}) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
  const doc = readFileSync('tests/probes/seed.json', 'utf8').trim()
  const hash = createHash('sha256').update(doc).digest('hex')
  const errors: string[] = []
  const changes: any[] = []
  let finished = false
  const settings: any[] = []
  const roomUrl = '/collab/' + session
  let shared = false
  let added = false
  let reader = { userId: '9', name: '小周', role: 'VIEWER', viaLink: true }
  await page.context().grantPermissions(['clipboard-write', 'clipboard-read'])
  page.on('pageerror', (e) => errors.push(e.message))
  await signIn(page, '7')
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'presence') {
        socket.send(
          JSON.stringify({
            type: 'presence',
            peers: [
              { user: '8', name: '小林', version: 0, anchor: -1, head: -1 },
              { user: '9', name: '小周', version: 0, anchor: 1, head: 1 },
            ],
          }),
        )
      }
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role: 'OWNER',
            head: 0,
            user: '7',
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  await page.route('**/api/**', async (route) => {
    const req = route.request(),
      path = new URL(req.url()).pathname
    let data: any = []
    if (path.endsWith('/collab/access')) data = true
    if (path.endsWith('/user/space/7')) data = { role: 0, status: 1 }
    if (path.endsWith('/article/42/edit'))
      data = {
        articleId: '42',
        title: '测试标题',
        categoryId: 1,
        content: '<p>正文</p>',
        status: 0,
        revisionId: '5',
        lockVersion: finished ? 3 : 1,
        revisionState: 0,
      }
    if (path.endsWith('/category/list')) data = [{ categoryId: '1', categoryName: '日记' }]
    if (path.endsWith('/collab')) {
      changes.push(req.postDataJSON())
      data = { session }
    }
    if (path.endsWith('/settings')) {
      if (req.method() === 'PUT') {
        settings.push(req.postDataJSON())
        data = { lockVersion: 3 }
      } else
        data = {
          articleId: '42',
          revisionId: '5',
          lockVersion: 2,
          title: '测试标题',
          categoryId: '1',
          tagNames: ['测试'],
        }
    }
    if (path.endsWith('/sharing')) {
      if (req.method() === 'PUT') shared = req.postDataJSON().enabled
      data = { token: shared ? invite : null }
    }
    if (path.endsWith('/members')) {
      data = [{ userId: '7', name: '测试作者', role: 'OWNER' }]
      if (added) data.push({ userId: '8', name: '小林', role: 'VIEWER' })
      if ((shared || !reader.viaLink) && reader.role !== 'REVOKE') data.push(reader)
    }
    if (path.endsWith('/members/9')) {
      reader = { ...reader, role: req.postDataJSON().role, viaLink: false }
    }
    if (path.endsWith('/members/8')) {
      added = true
      changes.push(req.postDataJSON())
      data = [{ userId: '8', name: '小林', role: 'VIEWER' }]
    }
    if (path.endsWith('/finish')) {
      changes.push(req.postDataJSON())
      finished = true
      data = { articleId: '42' }
    }
    if (req.method() === 'PUT' && path.endsWith('/article/42'))
      errors.push('unexpected whole document write')
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/create-article?id=42&engine=tiptap')
  const original = page.url()
  await page.getByRole('button', { name: '分享', exact: true }).click({ timeout: 5000 })
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page).toHaveURL(original)
  await page.getByLabel('用户 ID', { exact: true }).fill('8')
  await page.getByRole('button', { name: '添加成员' }).click()
  await expect(page.getByText('小林', { exact: true })).toBeVisible()
  await page.getByText('复制成员链接').click()
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(new URL(roomUrl, original).href)
  const access = page.getByLabel('链接访问范围')
  await access.selectOption('link')
  await page.getByText('复制分享链接').click()
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(new URL(roomUrl, original).href + '/join#' + invite)
  const role = page.getByLabel('小周的权限')
  await expect(role).toHaveValue('LINK')
  await page.screenshot({ path: '../temp/collab-owner.png' })
  await page.setViewportSize({ width: 375, height: 812 })
  await expect(page.getByRole('dialog')).toBeVisible()
  expect(await page.getByRole('dialog').evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  )
  await page.screenshot({ path: '../temp/collab-sharing-mobile.png' })
  await page.getByLabel('关闭分享').click()
  await page.getByRole('button', { name: '查看在线成员 小周' }).click()
  await expect(page.getByText('在线 · ID 9', { exact: true })).toBeVisible()
  const card = page.locator('.draft-peer-popover')
  await expect(card).toBeInViewport({ ratio: 1 })
  await page.screenshot({ path: '../temp/collab-peer-mobile.png', animations: 'disabled' })
  await page.getByRole('button', { name: '管理权限' }).click()
  await expect(role).toBeFocused()
  await expect(role).toHaveValue('LINK')
  await role.selectOption('EDITOR')
  await expect(role).toHaveValue('EDITOR')
  await access.selectOption('private')
  await expect(access).toHaveValue('private')
  await expect(role).toHaveValue('EDITOR')
  await role.selectOption('VIEWER')
  await expect(role).toHaveValue('VIEWER')
  await page.getByLabel('移除小周').click()
  await expect(role).toHaveCount(0)
  await page.getByLabel('关闭分享').click()
  await page.setViewportSize({ width: 1280, height: 720 })
  const lin = page.getByRole('button', { name: '查看在线成员 小林' })
  await lin.press('Enter')
  await expect(page.getByRole('button', { name: '定位光标' })).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(lin).toBeFocused()
  await expect(card).toBeHidden()
  await lin.click()
  await page.getByRole('button', { name: '定位光标' }).click()
  await expect(page.getByText('对方当前没有可定位的光标')).toBeVisible()
  await expect(page.getByLabel('文章标题')).toHaveValue('测试标题')
  await expect(page.getByText('文章设置', { exact: true })).toBeVisible()
  await page.getByLabel('文章标题').fill('标题更新')
  await expect.poll(() => settings.length).toBe(1)
  expect(settings[0]).toMatchObject({
    title: '标题更新',
    tagNames: ['测试'],
    expectedRevisionId: '5',
    expectedLockVersion: 2,
  })
  expect(settings[0]).not.toHaveProperty('content')
  await page.screenshot({ path: '../temp/collab-inline.png' })
  await page.getByRole('button', { name: '结束协作' }).click()
  await page.getByRole('button', { name: '写回草稿' }).click()
  await expect(page.getByRole('button', { name: '保存草稿', exact: true })).toBeVisible()
  await expect(page).toHaveURL(original)
  expect(changes).toEqual([
    { articleId: '42', revisionId: '5', lockVersion: 1 },
    { role: 'VIEWER' },
    { version: 0, hash, settingsVersion: 3 },
  ])
  expect(errors).toEqual([])
})

test('invite keeps its secret out of login redirects and grants read access only after join', async ({
  page,
}) => {
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  const url = '/collab/' + session
  const doc = readFileSync('tests/probes/seed.json', 'utf8').trim()
  const hash = createHash('sha256').update(doc).digest('hex')
  const token =
    'qa.' +
    Buffer.from(JSON.stringify({ sub: '9', exp: Date.now() / 1000 + 3600 })).toString('base64url') +
    '.test'
  let accepted = false,
    sockets = 0
  const requests: string[] = []
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    sockets++
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role: 'VIEWER',
            user: '9',
            head: 0,
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    requests.push(req.url())
    let data: any = []
    if (new URL(req.url()).pathname.endsWith('/collab/access')) data = true
    if (req.url().endsWith('/settings')) data = { title: '受邀文章' }
    if (req.url().endsWith('/auth/login')) data = { userId: '9', token }
    if (req.url().endsWith('/join')) {
      expect(req.headers().authorization).toBe('Bearer ' + token)
      expect(req.postDataJSON()).toEqual({ token: invite })
      if (accepted) return route.fulfill({ json: { code: 403, message: '分享链接已失效' } })
      accepted = true
    }
    return route.fulfill({ json: { code: 200, data } })
  })
  await page.goto(url + '/join#' + invite)
  await page.locator('.login-form input[name=email]:visible').fill('test@example.invalid')
  expect(sockets).toBe(0)
  expect(accepted).toBe(false)
  await page.locator('.login-form input[name=password]').fill('Test123456')
  await page.locator('.login-form button[type=submit]:visible').click()
  await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'false')
  expect(accepted).toBe(true)
  await expect(page.getByLabel('文章标题')).toHaveValue('受邀文章')
  await expect(page.getByLabel('文章标题')).not.toBeEditable()
  await expect(page.locator('.editor-sidebar')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '提交审核', exact: true })).toHaveCount(0)
  expect(new URL(page.url()).hash).toBe('')
  await expect(page.getByRole('button', { name: '分享', exact: true })).toHaveCount(0)
  await page.goto(url + '/join#' + invite)
  await expect(page.getByText('分享链接已失效')).toBeVisible()
  expect(sockets).toBe(1)
  expect(requests.every((s) => !s.includes(invite))).toBe(true)
})

test('a document-only editor can enter through the invitation without a global grant', async ({
  page,
}) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  await signIn(page, '9')
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
  const room = '/collab/' + session
  const doc = readFileSync('tests/probes/seed.json', 'utf8').trim()
  const hash = createHash('sha256').update(doc).digest('hex')
  let joins = 0
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const { pathname, searchParams } = new URL(req.url())
    if (pathname === '/api/collab/access')
      return route.fulfill({ json: { code: 200, data: searchParams.get('session') === session } })
    if (pathname === '/api' + room + '/join') {
      expect(req.postDataJSON()).toEqual({ token: invite })
      joins++
    }
    return route.fulfill({
      json: { code: 200, data: pathname.endsWith('/settings') ? { title: '单篇授权' } : [] },
    })
  })
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'presence') {
        const peers = Array.from({ length: 7 }, (_, i) => ({
          user: String(i + 1),
          name: '伙伴' + (i + 1),
          head: 1,
          anchor: 1,
          version: 0,
        }))
        socket.send(JSON.stringify({ type: 'presence', peers }))
      }
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role: 'EDITOR',
            user: '9',
            head: 0,
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  await page.goto(room + '/join#' + invite)
  await expect(page).toHaveURL(room)
  await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'true')
  await expect(page.getByLabel('文章标题')).not.toBeEditable()
  expect(joins).toBe(1)
  await page.getByRole('button', { name: '查看其余 2 位在线成员' }).click()
  await expect(page.getByText('在线 · ID 7')).toBeVisible()
  await expect(page.getByRole('button', { name: '管理权限' })).toHaveCount(0)
  await page.getByRole('button', { name: '定位光标' }).last().click()
  await expect(page.getByText('在线 · ID 7')).toBeHidden()
  await expect(page.getByText('对方当前没有可定位的光标')).toHaveCount(0)
})

test('ordinary authors keep the original editor and cannot enter via forwarded links', async ({
  page,
}) => {
  const trial = process.env.VITE_COLLAB_ENABLED === 'true'
  const calls: string[] = []
  let checks = 0
  await signIn(page, '4')
  await page.routeWebSocket('**/*', (socket) => {
    if (socket.url().endsWith('/ws/draft')) calls.push('socket')
  })
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/collab/access') {
      checks++
      return route.fulfill({ json: { code: 200, data: false } })
    }
    if (path.startsWith('/api/collab')) calls.push(path)
    return route.fulfill({ json: { code: 200, data: [] } })
  })
  await page.goto('/create-article')
  const editor = page.locator('[data-slate-editor]')
  await expect(editor).toBeVisible()
  await editor.click()
  await page.keyboard.insertText('普通写作')
  await expect(editor).toContainText('普通写作')
  await expect(page.getByRole('button', { name: '分享', exact: true })).toHaveCount(0)
  const room = '/collab/5ad68162-8958-432b-97e0-e0a56303ed37'
  for (const url of [room + '/join#' + invite, room]) {
    await page.goto(url)
    await expect(page.getByText(trial ? /当前无法参与协作/ : '页面不存在')).toBeVisible()
    await expect(page.locator('.ProseMirror')).toHaveCount(0)
  }
  expect(checks).toBe(trial ? 3 : 0)
  expect(calls).toEqual([])
})

test('a failed pilot check leaves normal writing available and bound drafts protected', async ({
  page,
}) => {
  const trial = process.env.VITE_COLLAB_ENABLED === 'true'
  let checks = 0
  const writes: string[] = []
  await signIn(page, '7')
  await page.routeWebSocket('**/*', (socket) => {
    if (socket.url().endsWith('/ws/draft')) writes.push('socket')
  })
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (path === '/api/collab/access') {
      checks++
      return route.fulfill({ status: 503, json: { code: 503, message: '暂不可用' } })
    }
    if (
      path.startsWith('/api/collab') ||
      (path.startsWith('/api/article/') && req.method() !== 'GET')
    )
      writes.push(path)
    let data: any = []
    if (path.endsWith('/article/42/edit'))
      data = { articleId: '42', collabSessionId: '5ad68162-8958-432b-97e0-e0a56303ed37' }
    await route.fulfill({ json: { code: 200, data } })
  })
  const pilotCheck = () => page.waitForResponse((response) =>
    new URL(response.url()).pathname === '/api/collab/access' && response.status() === 503,
  )
  const normalDraftCheck = trial ? pilotCheck() : undefined
  await page.goto('/create-article')
  await normalDraftCheck
  await expect(page.locator('[data-slate-editor]')).toBeVisible()
  await expect(page.getByRole('button', { name: '分享', exact: true })).toHaveCount(0)
  const boundDraftCheck = trial ? pilotCheck() : undefined
  await page.goto('/create-article?id=42')
  await boundDraftCheck
  await expect(page).toHaveURL(/\/draft-box$/)
  // The draft box may also check access to its collaboration directory.
  if (trial) expect(checks).toBeGreaterThanOrEqual(2)
  else expect(checks).toBe(0)
  expect(writes).toEqual([])
})

test('review requires confirmation, unlocks on failure and ends in the draft box', async ({
  page,
}) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
  const doc = readFileSync('tests/probes/seed.json', 'utf8').trim()
  const hash = createHash('sha256').update(doc).digest('hex')
  const bodies: unknown[] = []
  const acks: unknown[] = []
  let notify: (type: string, nonce: string) => void
  await signIn(page, '7')
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    notify = (type, nonce) => socket.send(JSON.stringify({ type, nonce }))
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'drain_ack') acks.push(req)
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role: 'OWNER',
            user: '7',
            head: 8,
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    if (new URL(req.url()).pathname.endsWith('/collab/access'))
      return route.fulfill({ json: { code: 200, data: true } })
    if (req.url().endsWith('/settings'))
      return route.fulfill({
        json: { code: 200, data: { title: '送审标题', revisionId: '5', lockVersion: 2 } },
      })
    if (req.url().endsWith('/collab/' + session + '/submit')) {
      bodies.push(req.postDataJSON())
      const nonce = String(bodies.length)
      notify('drain', nonce)
      await expect.poll(() => acks.length).toBe(bodies.length)
      await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'false')
      expect(acks.at(-1)).toMatchObject({ session, nonce, version: 8, hash, ok: true })
      if (bodies.length === 1) {
        notify('resume', nonce)
        return route.fulfill({ json: { code: 409, message: '编辑端未完成同步' } })
      }
      notify('closed', nonce)
      return route.fulfill({ json: { code: 200, data: { articleId: '42' } } })
    }
    await route.fulfill({ json: { code: 200, data: [] } })
  })
  await page.goto('/collab/' + session)
  const submit = page.getByRole('button', { name: '提交审核', exact: true })
  await submit.click()
  await page.getByRole('button', { name: '继续协作' }).click()
  expect(bodies).toHaveLength(0)
  await submit.click()
  await page.getByRole('button', { name: '确认送审' }).click()
  await expect(page.getByText('编辑端未完成同步')).toBeVisible()
  await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'true')
  await submit.click()
  await page.getByRole('button', { name: '确认送审' }).click()
  await expect(page).toHaveURL(/\/draft-box$/)
  expect(bodies).toEqual([
    { version: 8, hash, settingsVersion: 2 },
    { version: 8, hash, settingsVersion: 2 },
  ])
})

test('room retries a temporary access outage, then respects an explicit denial', async ({
  page,
}) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  await signIn(page, '7')
  const checks: string[] = []
  const writes: string[] = []
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (path.startsWith('/api/collab/') && req.method() !== 'GET') writes.push(path)
    if (path === '/api/collab/access') {
      checks.push(req.method())
      if (checks.length === 1) return route.fulfill({ status: 503, json: { code: 503 } })
      return route.fulfill({ status: 403, json: { code: 403 } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })
  await page.goto('/collab/5ad68162-8958-432b-97e0-e0a56303ed37')
  await expect(page.locator('main.access')).toContainText('正在重新检查权限')
  await expect(page.locator('main.access')).toContainText('请确认登录的是内测账号')
  await expect(page.locator('main.access')).toContainText('当前账号 ID · 7')
  await expect(page.getByRole('button', { name: '重新检查权限' })).toBeVisible()
  await page.waitForTimeout(2200)
  expect(checks).toEqual(['GET', 'GET'])
  expect(writes).toEqual([])
  await expect(page.locator('.ProseMirror')).toHaveCount(0)
})

test('invite access outage requires an explicit retry and never auto-joins', async ({ page }) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  await signIn(page, '7')
  let checks = 0
  let joins = 0
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path === '/api/collab/access') {
      if (++checks === 1) return route.fulfill({ status: 503, json: { code: 503 } })
      return route.fulfill({ json: { code: 200, data: false } })
    }
    if (path.endsWith('/join')) joins++
    return route.fulfill({ json: { code: 200, data: [] } })
  })
  await page.goto('/collab/5ad68162-8958-432b-97e0-e0a56303ed37/join#' + invite)
  await expect(page.locator('main.invite')).toContainText('协作服务暂时不可用')
  await page.getByRole('button', { name: '重新尝试' }).click()
  await expect(page.locator('main.invite')).toContainText('请切换到受邀账号')
  expect(checks).toBe(2)
  expect(joins).toBe(0)
})

test('room opens only after the access service recovers', async ({ page }) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  await signIn(page, '7')
  const doc = readFileSync('tests/probes/seed.json', 'utf8').trim()
  const hash = createHash('sha256').update(doc).digest('hex')
  const order: string[] = []
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    order.push('socket')
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role: 'VIEWER',
            head: 12,
            user: '7',
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    if (new URL(req.url()).pathname.endsWith('/collab/access')) {
      expect(new URL(req.url()).searchParams.get('session')).toBe(
        '5ad68162-8958-432b-97e0-e0a56303ed37',
      )
      order.push(req.method())
      if (order.length === 1) return route.fulfill({ status: 503, json: { code: 503 } })
      return route.fulfill({ json: { code: 200, data: true } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })
  await page.goto('/collab/5ad68162-8958-432b-97e0-e0a56303ed37')
  await expect(page.locator('output').first()).toHaveText('只读')
  await expect(page.locator('output').first()).toHaveAttribute('data-version', '12')
  await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'false')
  expect(order).toEqual(['GET', 'GET', 'socket'])
})

test('draft directory lists only live grants and supports returning to a shared document', async ({
  page,
}) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'opt-in directory')
  await signIn(page, '8')
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
  const doc = readFileSync('tests/probes/seed.json', 'utf8').trim()
  const hash = createHash('sha256').update(doc).digest('hex')
  const rooms = [
    { session, title: '杭州游记', ownerName: '林小雨', role: 'VIEWER', updatedAt: Date.now() },
    {
      session: 'be120c35-cd21-4ca5-a23e-0bc08622bc99',
      title: '协作编辑笔记',
      ownerName: '陈一',
      role: 'EDITOR',
      updatedAt: Date.now(),
    },
    {
      session: 'ce120c35-cd21-4ca5-a23e-0bc08622bc99',
      title: '我的新文章',
      ownerName: '自己',
      role: 'OWNER',
      updatedAt: Date.now(),
    },
  ]
  let revoked = false,
    unavailable = false
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role: 'VIEWER',
            head: 0,
            user: '8',
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url())
    let data: any = []
    if (url.pathname.endsWith('/access')) data = true
    if (url.pathname.endsWith('/creations') || url.pathname.endsWith('/article/work')) data = { records: [], total: 0, pages: 0 }
    if (url.pathname.endsWith('/collab/documents')) {
      if (unavailable) return route.fulfill({ json: { code: 503, message: '暂不可用' } })
      const scope = url.searchParams.get('scope'),
        search = url.searchParams.get('search') || ''
      data = {
        records: rooms.filter(
          (d) =>
            (!revoked || d.session !== session) &&
            d.title.includes(search) &&
            (scope === 'all' || (scope === 'owned') === (d.role === 'OWNER')),
        ),
        hasMore: false,
      }
    }
    return route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/draft-box')
  await page.getByRole('link', { name: '多人协作', exact: true }).click()
  const panel = page.getByRole('region', { name: '协作文档' })
  await expect(panel.getByRole('link')).toHaveCount(3)
  await panel.getByRole('button', { name: '我发起的' }).click()
  await expect(panel.getByRole('link')).toHaveCount(1)
  await expect(panel.getByRole('link')).toContainText('我的新文章')
  await panel.getByRole('button', { name: '分享给我的' }).click()
  await expect(panel.getByRole('link')).toHaveCount(2)
  await panel.getByRole('searchbox').fill('杭州')
  await panel.getByRole('searchbox').press('Enter')
  await expect(panel.getByRole('link')).toHaveCount(1)
  await expect(panel.getByRole('link')).toContainText('可阅读')
  await page.setViewportSize({ width: 390, height: 844 })
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBeTruthy()
  await panel.getByRole('link').click()
  await expect(page).toHaveURL('/collab/' + session)
  await expect(page.locator('.ProseMirror')).toHaveAttribute('contenteditable', 'false')
  revoked = true
  await page.getByRole('link', { name: '协作文档', exact: true }).click()
  await expect(panel.getByRole('link')).toHaveCount(2)
  await expect(panel).not.toContainText('杭州游记')
  unavailable = true
  await panel.getByRole('button', { name: '刷新列表' }).click()
  await expect(panel.getByRole('alert')).toBeVisible()
  unavailable = false
  await panel.getByRole('button', { name: '重新加载' }).click()
  await expect(panel.getByRole('link')).toHaveCount(2)
  await page.evaluate(() => {
    localStorage.removeItem('token')
    window.dispatchEvent(new StorageEvent('storage', { key: 'token' }))
  })
  await expect(panel).toHaveCount(0)
  await page.evaluate(() => {
    const token =
      'qa.' + btoa(JSON.stringify({ sub: '8', exp: Date.now() / 1000 + 3600 })) + '.test'
    localStorage.setItem('token', token)
    window.dispatchEvent(new StorageEvent('storage', { key: 'token', newValue: token }))
  })
  await expect(panel.getByRole('link')).toHaveCount(2)
})

test('direct draft directory links cannot trigger a list request outside the pilot', async ({
  page,
}) => {
  await signIn(page, '9')
  let calls = 0
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/collab/documents')) calls++
    return route.fulfill({
      json: {
        code: 200,
        data: path.endsWith('/access') ? false : { records: [], total: 0, pages: 0 },
      },
    })
  })
  await page.goto('/draft-box?tab=collab')
  await expect(
    page.getByText(
      process.env.VITE_COLLAB_ENABLED === 'true' ? '当前账号没有协作内测权限' : '还没有创作版本',
    ),
  ).toBeVisible()
  await expect(page.getByRole('link', { name: '多人协作', exact: true })).toHaveCount(0)
  expect(calls).toBe(0)
})

test('comments stay separate from text and the mobile viewer cannot write', async ({ page }) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'opt-in comments')
  await signIn(page, '8')
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
  const seed = JSON.parse(readFileSync('tests/probes/seed.json', 'utf8'))
  seed.content[0].content = [{ type: 'text', text: '今天去杭州看雨' }]
  const doc = JSON.stringify(seed)
  const hash = createHash('sha256').update(doc).digest('hex')
  let role = 'EDITOR'
  let note: any
  const calls: string[] = []
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'submit') calls.push('submit')
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role,
            head: 2,
            user: '8',
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  await page.route('**/api/**', (route) => {
    const req = route.request()
    let data: any = []
    if (new URL(req.url()).pathname.endsWith('/access')) data = true
    if (new URL(req.url()).pathname.endsWith('/comments')) {
      if (req.method() === 'POST') {
        note = req.postDataJSON()
        calls.push('comment')
      }
      data = {
        version: 2,
        members: [{ user: '9', name: '林小雨' }],
        entries:
          note && !req.url().includes('anchorsOnly=true')
            ? [
                {
                  ...note,
                  author: '8',
                  name: '编辑',
                  mentionName: '林小雨',
                  createdAt: Date.now(),
                  quote: note.selection.quote,
                  resolved: false,
                },
              ]
            : [],
        anchors: note ? [{ id: note.id, from: 4, to: 6, version: 2 }] : [],
      }
    }
    return route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/collab/' + session)
  const body = page.locator('.ProseMirror')
  await expect(body).toHaveAttribute('contenteditable', 'true')
  await body.locator('p').click({ position: { x: 1, y: 10 } })
  await body.focus()
  await expect(body).toBeFocused()
  for (let i = 0; i < 3; i++) await page.keyboard.press('ArrowRight')
  await page.keyboard.press('Shift+ArrowRight')
  await page.keyboard.press('Shift+ArrowRight')
  await expect.poll(() => page.evaluate(() => window.getSelection()?.toString())).toBe('杭州')
  await page.getByRole('button', { name: '批注所选文字' }).click({ timeout: 5000 })
  const panel = page.getByRole('complementary', { name: '文档批注' })
  await panel.getByLabel('批注内容').fill('这句很生动')
  await panel.getByLabel('提及成员').selectOption('9')
  await panel.getByRole('button', { name: '发表批注' }).click()
  await expect(panel).toContainText('这句很生动')
  expect(note.selection).toEqual({ version: 2, hash, from: 4, to: 6, quote: '杭州' })
  expect(note.mention).toBe('9')
  await expect(body.locator('.draft-quote')).toHaveText('杭州')
  await expect(body).toHaveText('今天去杭州看雨')
  await panel.getByRole('button', { name: '关闭批注' }).click()
  const mark = body.locator('.draft-quote')
  await expect(mark).toHaveText('杭州')
  await expect(mark).toHaveCSS('text-decoration-line', 'underline')
  await mark.click()
  await expect(panel).toContainText('这句很生动')
  await expect(panel.getByLabel('批注内容')).toHaveCount(0)
  role = 'VIEWER'
  await page.setViewportSize({ width: 390, height: 844 })
  await page.reload()
  await expect(body).toHaveAttribute('contenteditable', 'false')
  await expect(mark).toHaveText('杭州')
  await mark.click()
  await expect(panel).toContainText('这句很生动')
  await expect(
    panel
      .getByRole('button', { name: /回复|添加批注|解决$/, exact: true })
      .filter({ hasNotText: '已解决' }),
  ).toHaveCount(0)
  expect(await panel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBeTruthy()
  expect(calls).toEqual(['comment'])
})

test('share a new article before choosing a category, then reload on its original route', async ({
  page,
}) => {
  test.skip(process.env.VITE_COLLAB_ENABLED !== 'true', 'run against the opt-in dev build')
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
  const doc = readFileSync('tests/probes/seed.json', 'utf8').trim()
  const hash = createHash('sha256').update(doc).digest('hex')
  const writes: string[] = []
  await signIn(page, '7')
  await page.routeWebSocket('**/*', (socket) => {
    if (!socket.url().endsWith('/ws/draft')) return
    socket.onMessage((raw) => {
      const req = JSON.parse(raw.toString())
      if (req.type === 'pull')
        socket.send(
          JSON.stringify({
            type: req.base < 0 ? 'snapshot' : 'ready',
            role: 'OWNER',
            head: 0,
            user: '7',
            schema: 3,
            doc,
            hash,
          }),
        )
    })
  })
  const record = {
    articleId: '42',
    revisionId: '5',
    lockVersion: 1,
    title: '未分类的分享',
    status: 0,
  }
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (req.method() !== 'GET' && path !== '/api/auth/refresh') writes.push(path)
    let data: any = []
    if (path.endsWith('/collab/access')) data = true
    if (path.endsWith('/article/create')) data = record
    if (path.endsWith('/collab')) data = { session }
    if (path.endsWith('/sharing')) data = { token: null }
    if (path.endsWith('/settings')) data = { ...record, lockVersion: 2 }
    if (path.endsWith('/article/42/edit'))
      data = { ...record, collabSessionId: session, content: '<p>旧的文章正文</p>' }
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/create-article?engine=tiptap')
  await page.getByLabel('文章标题').fill(record.title)
  await page.getByRole('button', { name: '分享', exact: true }).click()
  await page.getByLabel('关闭分享').click()
  await expect(page).toHaveURL(/create-article\?.*id=42/)
  const original = page.url()
  await page.reload()
  await expect(page.locator('.collab-actions output')).toContainText('已同步')
  await expect(page).toHaveURL(original)
  await expect(page.getByLabel('文章标题')).toHaveValue(record.title)
  await expect(page.locator('.ProseMirror')).toHaveCount(1)
  await expect(page.locator('.ProseMirror')).not.toContainText('旧的文章正文')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await page.keyboard.press('ControlOrMeta+s')
  expect(writes).toEqual(['/api/article/create', '/api/collab'])
})

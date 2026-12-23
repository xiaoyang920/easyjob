import { test, expect } from '@playwright/test'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'

const invite = 'a300543f-9664-4218-9b41-45b22ef6b732'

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
  let shared = false
  let added = false
  let reader = { userId: '9', name: '小周', role: 'VIEWER', viaLink: true }
  await page.context().grantPermissions(['clipboard-write', 'clipboard-read'])
  page.on('pageerror', (e) => errors.push(e.message))
  await page.addInitScript(() => {
    localStorage.setItem('userId', '7')
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  })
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
  await page.route('**/api/**', async (route) => {
    const req = route.request(),
      path = new URL(req.url()).pathname
    let data: any = []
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
    if (path.endsWith('/category/list')) data = [{ categoryId: 1, categoryName: '日记' }]
    if (path.endsWith('/collab')) {
      changes.push(req.postDataJSON())
      data = { session }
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
  await page.getByRole('button', { name: '多人协作' }).click({ timeout: 5000 })
  await expect(page).toHaveURL(new RegExp('/collab/' + session))
  await page.getByRole('button', { name: '分享', exact: true }).click({ timeout: 5000 })
  await page.getByLabel('用户 ID', { exact: true }).fill('8')
  await page.getByRole('button', { name: '添加成员' }).click()
  await expect(page.getByText('小林', { exact: true })).toBeVisible()
  await page.getByText('复制成员链接').click()
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(page.url())
  const access = page.getByLabel('链接访问范围')
  await access.selectOption('link')
  await page.getByText('复制分享链接').click()
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toBe(page.url() + '/join#' + invite)
  const role = page.getByLabel('小周的权限')
  await expect(role).toHaveValue('LINK')
  await page.screenshot({ path: '../temp/collab-owner.png' })
  await page.setViewportSize({ width: 375, height: 812 })
  await expect(page.getByRole('dialog')).toBeVisible()
  expect(await page.getByRole('dialog').evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true,
  )
  await page.screenshot({ path: '../temp/collab-sharing-mobile.png' })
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
  await page.getByRole('button', { name: '结束协作' }).click()
  await page.getByRole('button', { name: '写回草稿' }).click()
  await expect(page).toHaveURL(/edit-article\?id=42/)
  expect(changes).toEqual([
    { articleId: '42', revisionId: '5', lockVersion: 1 },
    { role: 'VIEWER' },
    { version: 0, hash },
  ])
  expect(errors).toEqual([])
})

test('invite keeps its secret out of login redirects and grants read access only after join', async ({
  page,
}) => {
  const session = '5ad68162-8958-432b-97e0-e0a56303ed37'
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
  expect(new URL(page.url()).hash).toBe('')
  await expect(page.getByRole('button', { name: '分享', exact: true })).toHaveCount(0)
  await page.goto(url + '/join#' + invite)
  await expect(page.getByText('分享链接已失效')).toBeVisible()
  expect(sockets).toBe(1)
  expect(requests.every((s) => !s.includes(invite))).toBe(true)
})

import { test, expect } from '@playwright/test'
import { createHash } from 'node:crypto'

test('private library resumes a validated prefix and sends only the tail', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('token', 'qa.' + btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 })) + '.test')
    localStorage.setItem('userId', '7')
    localStorage.setItem('nickName', '测试')
  })
  const size = 4 * 1024 * 1024
  const buffer = Buffer.alloc(size + 3, 7)
  const hash = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex')
  const item = { id: 'a'.repeat(32), name: 'sample.mp4', received: size, size: buffer.length, status: 'uploading' }
  let puts = 0
  await page.route('**/api/**', async route => {
    const req = route.request()
    const url = new URL(req.url())
    let data: unknown = []
    if (url.pathname === '/api/media') data = [item]
    else if (url.pathname === '/api/media/' + item.id) data = { ...item, hashes: [hash(buffer.subarray(0, size))] }
    else if (url.pathname.endsWith('/chunk')) {
      expect(req.method()).toBe('PUT')
      expect(url.searchParams.get('offset')).toBe(String(size))
      expect(req.headers()['x-chunk-sha256']).toBe(hash(buffer.subarray(size)))
      expect(req.postDataBuffer()).toEqual(buffer.subarray(size))
      puts++
      item.received = item.size
      item.status = 'queued'
      data = item
    } else if (url.pathname.endsWith('/agent/run-overview')) data = { items: [] }
    else if (url.pathname.endsWith('unread-count')) data = 0
    await route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/my-media')
  await expect(page.getByRole('button', { name: '上传文件' })).toHaveCSS('background-color', 'rgb(219, 234, 255)')
  await expect(page.getByRole('button', { name: '继续上传' })).toBeVisible()
  const upload = async (file: Buffer) => {
    const pending = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '继续上传' }).click()
    await (await pending).setFiles({ name: item.name, mimeType: 'video/mp4', buffer: file })
  }
  await upload(Buffer.alloc(buffer.length, 9))
  await expect(page.getByText('已上传部分与所选文件不同', { exact: false })).toBeVisible()
  expect(puts).toBe(0)
  await upload(buffer)
  await expect(page.locator('.status-badge.queued')).toHaveText('等待处理')
  expect(puts).toBe(1)
})

import { expect, test } from '@playwright/test'

test('administrator can preview, publish and reactivate a historical template', async ({ page }) => {
  let activeVersion = 1
  let published = false
  let submitted = ''
  await page.addInitScript(() => {
    const token = btoa(JSON.stringify({ sub: '42', exp: Math.floor(Date.now() / 1000) + 3600 }))
    localStorage.setItem('token', `qa.${token}.excel-templates`)
    localStorage.setItem('userId', '42')
  })
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    const catalog = '/api/admin/statistics/templates'
    const daily = `${catalog}/community-daily`
    let data: unknown = {}
    if (path === '/api/admin/me') {
      data = { userId: '42', role: 2, permissions: ['overview.read', 'statistics.templates.manage'] }
    } else if (path === catalog) {
      data = [{ code: 'community-daily', label: '社区每日统计', activeVersion,
        datasets: [{ code: 'community-daily', label: '每日明细', fields: ['date', 'newUsers'] }] }]
    } else if (path === daily) {
      data = [
        ...(published ? [{ version: 2, fileName: '日报.xlsx', builtIn: false,
          publishedAt: '2026-11-25T06:37:04.0123', publishedBy: '42' }] : []),
        { version: 1, fileName: '内置模板', builtIn: true },
      ]
    } else if (path === `${daily}/inspect`) {
      data = [{ name: '日报', alias: 'lines', fields: ['date', 'newUsers'], fixedFields: [] }]
    } else if (path === `${daily}/preview`) {
      await route.fulfill({ contentType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        body: Buffer.from([0x50, 0x4b, 0x03, 0x04, 0x00]) })
      return
    } else if (path === `${daily}/publish`) {
      submitted = route.request().postDataBuffer()?.toString('utf8') ?? ''
      activeVersion = 2
      published = true
      data = { version: 2 }
    } else if (path === `${daily}/activate`) {
      expect(route.request().postDataJSON()).toEqual({ version: 1, expectedVersion: 2 })
      activeVersion = 1
      data = { version: 1 }
    }
    await route.fulfill({ json: { code: 200, data } })
  })

  await page.goto('/admin?section=excelTemplates')
  await expect(page.getByText('在用 v1')).toBeVisible()
  await page.getByLabel('模板文件').setInputFiles({ name: '日报.xlsx',
    mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', buffer: Buffer.from('template') })
  await expect(page.getByLabel('日报的数据集')).toHaveValue('community-daily')
  const preview = page.waitForEvent('download')
  await page.getByRole('button', { name: '下载样例预览' }).click()
  expect((await preview).suggestedFilename()).toBe('社区每日统计-样例预览.xlsx')
  await page.getByRole('button', { name: '发布为新版本' }).click()
  await expect(page.getByText('在用 v2')).toBeVisible()
  await expect(page.getByText('日报.xlsx', { exact: true })).toBeVisible()
  await expect(page.getByText(/14:37:04 北京时间/)).toBeVisible()
  expect(submitted).toContain('{"sheet":"日报","dataset":"community-daily"}')
  expect(submitted).toContain('name="expectedVersion"')
  await page.getByRole('button', { name: '将 v1 设为在用' }).click()
  await expect(page.getByText('在用 v1')).toBeVisible()
  await expect(page.getByRole('button', { name: '将 v2 设为在用' })).toBeVisible()
})

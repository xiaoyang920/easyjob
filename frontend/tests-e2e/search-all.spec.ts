import { expect, test, type Page } from '@playwright/test'

async function fixture(page: Page, failUsers = false) {
  const queries: URL[] = []
  const total = failUsers ? null : 123
  const covers = ['city', 'ai', 'arch', 'studio-night', 'studio-day']
  await page.route('**/api/**', (route) => {
    const url = new URL(route.request().url())
    const { pathname, searchParams } = url
    const keyword = searchParams.get('q') || searchParams.get('keyword')
    if (keyword) queries.push(url)
    let data: unknown = []
    if (pathname === '/api/media/videos') {
      const items = Array.from({ length: 5 }, (_, i) => ({
        id: String(i + 1).repeat(32),
        authorId: '42',
        title: keyword + '设计教程 ' + (i + 1),
        coverUrl: `/src/assets/covers/cover-${covers[i]}.webp`,
        duration: 23,
        matchStartSec: i === 0 ? 11 : null,
        publishedAt: 1798378200000,
        views: 42,
      }))
      data = keyword === '空' ? { items: [], more: false } : { items, more: true, total }
    }
    if (pathname === '/api/user/space/names') data = { '42': '设计研究所' }
    if (pathname === '/api/search') {
      const records = Array.from({ length: 3 }, (_, i) => ({
        articleId: String(i + 1),
        title: keyword + '指南 ' + (i + 1),
        userId: '42',
        authorName: '设计研究所',
        summary: '从头像到聊天气泡，搭配个人空间的主题配色。',
      }))
      data = keyword === '空' ? { records: [], total: 0 } : { records, total: 3 }
    }
    if (pathname === '/api/search/users') {
      if (failUsers) {
        failUsers = false
        return route.fulfill({ json: { code: 503, message: '请稍后重试' } })
      }
      data =
        keyword === '空'
          ? { records: [], total: 0 }
          : {
              records: [{ userId: '7', nickName: keyword + '工作室', followerCount: 12 }],
              total: 1,
            }
    }
    return route.fulfill({ json: { code: 200, data } })
  })
  return queries
}

test('all search groups, filters, cached first pages and timestamp links', async ({
  page,
}, info) => {
  const queries = await fixture(page)
  await page.goto('/search?keyword=装扮')
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  await expect(button('全部')).toHaveAttribute('aria-pressed', 'true')
  await expect(button('视频')).toContainText('99+')
  await expect(button('文章')).toContainText('3')
  await expect(button('用户')).toContainText('1')
  await expect(page.getByText('共找到 127 条结果')).toBeVisible()
  await expect(page.locator('.bili-video-item')).toHaveCount(4)
  await expect(page.locator('.article-card')).toHaveCount(2)
  await expect(page.locator('.user-card')).toHaveCount(1)
  await expect(page.locator('.bili-cover-link').first()).toHaveAttribute('href', /\?t=11$/)
  await page.screenshot({
    path: info.outputPath('search.png'),
    fullPage: true,
    animations: 'disabled',
  })
  await button('查看全部文章').click()
  await expect(page).toHaveURL(/type=article/)
  await expect(page.locator('.article-card')).toHaveCount(3)
  await expect(page.locator('.bili-video-item')).toHaveCount(0)
  await button('用户').click()
  await expect(page.locator('.result-section')).toHaveCount(1)
  await expect(page.getByText('装扮工作室')).toBeVisible()
  await button('视频').click()
  await expect(page.locator('.bili-video-item')).toHaveCount(5)
  await button('全部').click()
  await expect(page.locator('.result-section')).toHaveCount(3)
  expect(queries).toHaveLength(3)
  const search = page.getByRole('searchbox')
  await search.fill('空')
  await search.press('Enter')
  await expect(page.getByText('未找到相关结果')).toBeVisible()
  await expect(page.locator('.result-section')).toHaveCount(0)
})

test('mobile filters fit, and failure in one category allows independent retry', async ({
  page,
}, info) => {
  await page.setViewportSize({ width: 320, height: 720 })
  const queries = await fixture(page, true)
  await page.goto('/search?keyword=装扮&type=all')
  await expect(page.getByText('用户搜索暂时未完成')).toBeVisible()
  await expect(page.locator('.bili-video-item')).toHaveCount(4)
  await expect(page.locator('.article-card')).toHaveCount(2)
  await expect(page.getByRole('button', { name: '视频', exact: true })).toContainText('5+')
  await page.getByRole('button', { name: '重新加载' }).click()
  await expect(page.locator('.user-card')).toHaveCount(1)
  await expect(page.locator('.search-info')).not.toContainText('共找到')
  expect(queries.filter((url) => url.pathname === '/api/search/users')).toHaveLength(2)
  expect(queries).toHaveLength(4)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320)
  await expect(page.getByRole('button', { name: '注册', exact: true })).toBeInViewport({ ratio: 1 })
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({
    path: info.outputPath('mobile.png'),
    fullPage: true,
    animations: 'disabled',
  })
})

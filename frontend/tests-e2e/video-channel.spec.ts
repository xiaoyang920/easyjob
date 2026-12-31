import { expect, test } from '@playwright/test'

const item = {
  id: 'a'.repeat(32),
  title: '绘图入门',
  authorId: '9007199254740993',
  coverUrl: '/api/media/cover',
  streamUrl: '/api/media/stream',
  topic: '设计',
  summary: '笔刷设置',
  views: 8,
  duration: 62,
  publishedAt: 1780000000000,
  hls: false,
}

const sampleArticle = {
  articleId: '42',
  title: '架构实战笔记',
  summary: '系统设计要点',
  authorName: '社区作者',
  userId: '7',
  categoryId: 1,
  viewCount: 120,
  canReadFull: true,
}

test('home merges articles and videos without hero, top search finds videos, and playback counts once', async ({
  page,
}) => {
  let release!: () => void
  const playback = new Promise<void>((resolve) => {
    release = resolve
  })
  let views = 0
  await page.route('**/api/**', (route) => {
    const { pathname, searchParams } = new URL(route.request().url())
    let data: unknown = []
    if (pathname === '/api/category/list') {
      data = [{ categoryId: 1, categoryName: '设计' }]
    }
    if (pathname === '/api/recommendation/feed') {
      const type = searchParams.get('type')
      const videoEntry1 = { kind: 'video', id: item.id, reason: '近期发布', item: { ...item, authorName: '测试作者' } }
      const videoEntry2 = {
        kind: 'video',
        id: 'b'.repeat(32),
        reason: '热门推荐',
        item: { ...item, id: 'b'.repeat(32), title: '新课程', authorName: '测试作者' },
      }
      const articleEntry = { kind: 'article', id: sampleArticle.articleId, reason: '精选文章', item: sampleArticle }
      data = {
        page: 1,
        size: 12,
        more: false,
        sources: { article: 'elasticsearch', video: 'elasticsearch' },
        items:
          type === 'video'
            ? [videoEntry1, videoEntry2]
            : type === 'article'
              ? [articleEntry]
              : [articleEntry, videoEntry1, videoEntry2],
      }
    }
    if (pathname === '/api/article/recommend' || pathname === '/api/article/list') {
      data = { records: [sampleArticle], total: 1, pages: 1 }
    }
    if (pathname === '/api/media/videos') {
      const filtered = searchParams.get('topic') === '设计'
      const q = searchParams.get('q') || ''
      data = {
        more: false,
        items:
          q === '空'
            ? []
            : q === '绘图' || filtered
              ? [item]
              : [item, { ...item, id: 'b'.repeat(32), title: '新课程' }],
      }
    }
    if (pathname === '/api/user/space/names') {
      expect(searchParams.get('ids')).toBe(item.authorId)
      data = { [item.authorId]: '测试作者' }
    }
    if (pathname === '/api/media/videos/' + item.id) data = item
    if (pathname.endsWith('/view')) {
      views++
      data = true
    }
    if (pathname.endsWith('/stream')) return playback.then(() => route.fulfill({ status: 204 }))
    return route.fulfill({ json: { code: 200, data } })
  })

  // 1. Default `/` merges articles and videos directly below navbar (no HomeStudio hero)
  await page.goto('/')
  await expect(page.locator('.home-studio')).toHaveCount(0)
  await expect(page.locator('.category-nav')).toHaveCount(1)
  await expect(page.locator('.article-card')).toHaveCount(1)
  await expect(page.locator('.bili-video-item')).toHaveCount(2)
  const topSearch = page.getByRole('searchbox', { name: '搜索文章、视频、作者' })
  await expect(topSearch).toBeVisible()

  // 2. Switch in-place to 「视频」 tab — top search box stays visible, no duplicate lower search
  await page.getByRole('tab', { name: '视频', exact: true }).click()
  const cards = page.locator('.bili-video-item')
  await expect(cards).toHaveCount(2)
  await expect(cards.first()).toContainText('测试作者')
  await expect(page.locator('.category-nav')).toHaveCount(1)
  await expect(page.locator('.bili-topics')).toHaveCount(0)
  await expect(topSearch).toBeVisible()

  await page.getByRole('button', { name: '设计', exact: true }).click()
  await page.getByRole('button', { name: '最多播放', exact: true }).click()
  await expect(cards).toHaveCount(1)
  await expect(page.locator('.channel-player')).toHaveCount(0)
  const widths = await page
    .locator('.bili-video-grid')
    .evaluate((grid) => [grid.clientWidth, grid.firstElementChild!.clientWidth])
  expect(widths[1]).toBeLessThan(widths[0] / 3)

  // 3. Open video detail, count single playback view, and return to preserved filter state
  await page.getByRole('link', { name: '观看视频：绘图入门' }).click()
  await expect(page.getByRole('heading', { name: item.title })).toBeVisible()
  expect(views).toBe(0)
  await page.getByRole('button', { name: '播放 ' + item.title }).click()
  await page.locator('video').dispatchEvent('playing')
  await page.locator('video').dispatchEvent('playing')
  await expect.poll(() => views).toBe(1)
  release()

  await page.getByRole('link', { name: '视频频道' }).click()
  await expect(page.getByRole('button', { name: '最多播放', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await expect(page.getByRole('button', { name: '设计', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await expect(cards).toHaveCount(1)

  // 4. Global search defaults to all, even from the home video feed
  await topSearch.fill('空')
  await topSearch.press('Enter')
  await expect(page.getByRole('button', { name: '全部', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('button', { name: '视频', exact: true }).click()
  await expect(page).toHaveURL(/\/search\?.*type=video/)
  await expect(page.getByText('未找到相关视频')).toBeVisible()
  await topSearch.fill('绘图')
  await topSearch.press('Enter')
  await expect(page.locator('.bili-video-item')).toHaveCount(1)
  await expect(page.locator('.bili-video-item').first()).toContainText('绘图入门')
})

test('owner explicitly publishes and withdraws a ready video', async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('userId', '7')
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  })
  let published = false
  await page.route('**/api/**', (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (path.endsWith('/publication')) {
      published = req.method() === 'PUT'
      if (published)
        expect(req.postDataJSON()).toEqual({ title: item.title, topic: '设计', summary: '' })
      else expect(req.method()).toBe('DELETE')
    }
    const data =
      path === '/api/media'
        ? [
            {
              id: item.id,
              kind: 'video',
              name: 'private.mp4',
              status: 'ready',
              size: 3000,
              publishedAt: published ? item.publishedAt : null,
              videoTitle: published ? item.title : null,
            },
          ]
        : []
    return route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/my-media')
  const publish = page.getByRole('button', { name: '发布视频' })
  await publish.click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel('标题')).toHaveValue('')
  await dialog.getByLabel('标题').fill(item.title)
  await dialog.getByLabel('分类').selectOption('设计')
  await dialog.getByText('确认公开').click()
  await page.getByRole('button', { name: '已公开 · 管理' }).click()
  await expect(dialog.getByLabel('标题')).toHaveValue(item.title)
  await dialog.getByText('撤回发布').click()
  await expect(publish).toBeVisible()
  expect(published).toBe(false)
})

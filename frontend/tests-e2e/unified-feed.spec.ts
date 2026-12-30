import { expect, test } from '@playwright/test'

const videoA = {
  id: 'a'.repeat(32),
  authorId: '9007199254740993',
  authorName: '视频UP主',
  authorAvatar: null,
  title: 'Redis 缓存架构实战',
  topic: '后端',
  summary: '统一推荐视频',
  tags: ['Redis'],
  duration: 95,
  views: 120,
  hls: true,
  publishedAt: 1798328207000,
  commentCount: 3,
  coverUrl: '/api/media/' + 'a'.repeat(32) + '/content/cover',
  streamUrl: '/api/media/' + 'a'.repeat(32) + '/content/stream',
  playbackUrl: '/api/media/' + 'a'.repeat(32) + '/content/master.m3u8',
}

const videoB = {
  ...videoA,
  id: 'b'.repeat(32),
  authorId: '9007199254740994',
  authorName: '前端UP主',
  title: 'Vue 3 响应式源码拆解',
  topic: '前端',
  coverUrl: '/api/media/' + 'b'.repeat(32) + '/content/cover',
  streamUrl: '/api/media/' + 'b'.repeat(32) + '/content/stream',
  playbackUrl: '/api/media/' + 'b'.repeat(32) + '/content/master.m3u8',
}

const articleA = {
  articleId: '9007199254740995',
  userId: '9007199254740996',
  categoryId: 1,
  title: '分布式一致性笔记',
  summary: 'Raft 协议精讲',
  authorName: '架构师甲',
  authorAvatar: null,
  publishedAt: 1798328207000,
  viewCount: 340,
  likeCount: 15,
  collectCount: 8,
  coinCount: 4,
  commentCount: 2,
  requiredLevel: 0,
  readableNow: true,
  tags: [{ tagId: '1', tagName: '分布式' }],
}

const png = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGMAAQAABQABphZVxQAAAABJRU5ErkJggg==',
  'base64',
)

test('unified recommendation feed uses single request per channel, preserves backend order, paginates with more, and falls back on filters', async ({
  page,
}) => {
  const feedCalls: Array<{ type: string | null; page: string | null; size: string | null }> = []
  let legacyArticleRecommendCalls = 0
  let legacyArticleListCalls = 0
  let legacyVideoCalls = 0
  let authorNamesCalls = 0

  await page.route('**/api/**', (route) => {
    const { pathname, searchParams } = new URL(route.request().url())
    if (pathname.endsWith('/content/cover')) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === '/api/category/list') {
      return route.fulfill({ json: { code: 200, data: [{ categoryId: 1, categoryName: '后端' }] } })
    }
    if (pathname === '/api/recommendation/feed') {
      const type = searchParams.get('type')
      const pageNum = searchParams.get('page')
      const size = searchParams.get('size')
      feedCalls.push({ type, page: pageNum, size })

      if (type === 'all') {
        if (pageNum === '2') {
          return route.fulfill({
            json: {
              code: 200,
              data: {
                page: 2,
                size: 12,
                more: false,
                sources: { article: 'elasticsearch', video: 'mysql' },
                items: [{ kind: 'video', id: videoB.id, reason: '热门视频', item: videoB }],
              },
            },
          })
        }
        // Backend puts videoA FIRST, articleA SECOND — frontend must render exact backend order
        return route.fulfill({
          json: {
            code: 200,
            data: {
              page: 1,
              size: 12,
              more: true,
              sources: { article: 'elasticsearch', video: 'elasticsearch' },
              items: [
                { kind: 'video', id: videoA.id, reason: '与你近期观看相关', item: videoA },
                { kind: 'article', id: articleA.articleId, reason: '近期发布', item: articleA },
              ],
            },
          },
        })
      }

      if (type === 'article') {
        return route.fulfill({
          json: {
            code: 200,
            data: {
              page: 1,
              size: 12,
              more: false,
              sources: { article: 'elasticsearch' },
              items: [{ kind: 'article', id: articleA.articleId, reason: '编辑精选', item: articleA }],
            },
          },
        })
      }

      if (type === 'video') {
        return route.fulfill({
          json: {
            code: 200,
            data: {
              page: 1,
              size: 12,
              more: false,
              sources: { video: 'elasticsearch' },
              items: [{ kind: 'video', id: videoA.id, reason: '高赞推荐', item: videoA }],
            },
          },
        })
      }
    }

    if (pathname === '/api/article/recommend') {
      legacyArticleRecommendCalls++
      return route.fulfill({ json: { code: 200, data: { records: [articleA], total: 1, pages: 1 } } })
    }
    if (pathname === '/api/article/list') {
      legacyArticleListCalls++
      return route.fulfill({ json: { code: 200, data: { records: [articleA], total: 1, pages: 1 } } })
    }
    if (pathname === '/api/media/videos') {
      legacyVideoCalls++
      return route.fulfill({ json: { code: 200, data: { items: [videoB], more: false } } })
    }
    if (pathname === '/api/user/space/names') {
      authorNamesCalls++
      return route.fulfill({ json: { code: 200, data: { [videoB.authorId]: '前端UP主' } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  // 1. Default `/` calls ONLY /api/recommendation/feed?type=all&page=1&size=12
  await page.goto('/')
  await expect(page.locator('.bili-video-item')).toHaveCount(1)
  await expect(page.locator('.article-card')).toHaveCount(1)
  expect(feedCalls).toEqual([{ type: 'all', page: '1', size: '12' }])
  expect(legacyArticleRecommendCalls).toBe(0)
  expect(legacyVideoCalls).toBe(0)
  expect(authorNamesCalls).toBe(0)

  // Verify exact backend order (videoA appears BEFORE articleA in DOM!) and recommendation reasons
  const orderedTitles = await page
    .locator('.unified-feed-grid > .bili-video-item .bili-title, .unified-feed-grid > .article-card .article-title')
    .allTextContents()
  expect(orderedTitles).toEqual([videoA.title, articleA.title])
  await expect(page.locator('.bili-video-item').first()).toContainText('与你近期观看相关')
  await expect(page.locator('.bili-video-item').first()).toContainText('视频UP主')
  await expect(page.locator('.article-card').first()).toContainText('近期发布')

  // 2. Refresh button ("换一换") requests page=2 with size=12 when more=true, then wraps to page=1 when more=false
  await page.getByRole('button', { name: '换一换' }).click()
  await expect(page.locator('.bili-video-item').first()).toContainText(videoB.title)
  expect(feedCalls[1]).toEqual({ type: 'all', page: '2', size: '12' })

  await page.getByRole('button', { name: '换一换' }).click()
  await expect(page.locator('.bili-video-item').first()).toContainText(videoA.title)
  expect(feedCalls[2]).toEqual({ type: 'all', page: '1', size: '12' })

  // 3. Channel switching clears items and fetches type=article / type=video from page=1
  await page.getByRole('tab', { name: '文章', exact: true }).click()
  await expect(page.locator('.article-card')).toHaveCount(1)
  await expect(page.locator('.bili-video-item')).toHaveCount(0)
  expect(feedCalls[3]).toEqual({ type: 'article', page: '1', size: '12' })

  await page.getByRole('tab', { name: '视频', exact: true }).click()
  await expect(page.locator('.bili-video-item')).toHaveCount(1)
  await expect(page.locator('.article-card')).toHaveCount(0)
  expect(feedCalls[4]).toEqual({ type: 'video', page: '1', size: '12' })

  // 4. Video topic filter and non-recommend sort keep using legacy /api/media/videos
  await page.getByRole('button', { name: '前端', exact: true }).click()
  await expect(page.locator('.bili-video-item').first()).toContainText(videoB.title)
  expect(legacyVideoCalls).toBe(1)

  // 5. Category filter and latest sort on article channel keep using legacy article endpoints
  await page.getByRole('tab', { name: '文章', exact: true }).click()
  await page.locator('.category-nav').getByRole('button', { name: '后端', exact: true }).click()
  await expect.poll(() => legacyArticleRecommendCalls).toBe(1)

  await page.getByRole('button', { name: '最新发布', exact: true }).click()
  await expect.poll(() => legacyArticleListCalls).toBe(1)
})

test('home video opens from the cover or title without starting a hover stream, even with a slow detail chunk', async ({ page }) => {
  await page.setViewportSize({ width: 1468, height: 719 })
  await page.routeWebSocket(/\/ws\//, () => {})
  await page.addInitScript(() => {
    localStorage.setItem('userId', '42')
    localStorage.setItem('token', 'qa.' + btoa(JSON.stringify({ sub: '42', exp: Date.now() / 1000 + 3600 })) + '.test')
  })
  let streams = 0
  await page.route('**/api/**', route => {
    const { pathname } = new URL(route.request().url())
    if (pathname === videoA.streamUrl) {
      streams++
      return route.abort()
    }
    if (pathname.endsWith('/content/cover')) return route.fulfill({ contentType: 'image/png', body: png })
    const ok = (data: unknown) => route.fulfill({ json: { code: 200, data } })
    if (pathname === '/api/recommendation/feed') return ok({
      page: 1, size: 12, more: false, sources: { article: 'mysql', video: 'mysql' },
      items: [
        { kind: 'video', id: videoA.id, item: videoA, reason: '与你近期观看相关' },
        { kind: 'article', id: articleA.articleId, item: articleA },
      ],
    })
    if (pathname === '/api/media/videos/' + videoA.id) return ok(videoA)
    if (pathname.endsWith('/analysis')) return ok({ status: 'disabled' })
    if (pathname.endsWith('/comments') || pathname.endsWith('/danmaku')) return ok({ items: [], total: 0 })
    return ok([])
  })
  let release!: () => void
  const delayed = new Promise<void>(resolve => { release = resolve })
  await page.route('**/views/VideoWatch.vue', async route => {
    await delayed
    await route.continue()
  }, { times: 1 })
  await page.goto('/')
  const cover = page.getByRole('link', { name: '观看视频：' + videoA.title })
  const path = '/video/' + videoA.id
  await expect(cover).toHaveAttribute('href', path)
  await expect(page.getByRole('button', { name: `调整《${videoA.title}》的推荐` })).toBeVisible()
  await cover.hover()
  // Stay on the cover beyond the shared card's 400 ms preview delay.
  await page.waitForTimeout(650)
  expect(streams).toBe(0)
  try {
    await cover.click({ position: { x: 74, y: 146 } })
    const status = page.locator('.bili-video-item').getByRole('status')
    await expect(status).toBeVisible()
    const direct = status.getByRole('link', { name: '直接打开' })
    await expect(direct).toHaveAttribute('href', path)
    await direct.click()
    await expect(page).toHaveURL(path)
  } finally {
    release()
  }
  await expect(page).toHaveURL(path)
  await expect(page.locator('h1').first()).toContainText(videoA.title)
  await page.goBack()
  await page.locator('.bili-info-link').getByText(videoA.title).click()
  await expect(page).toHaveURL(path)
})

test('signed-in user submits video negative feedback and restores both video and article feedback from RecommendationPreferences', async ({
  page,
}) => {
  await page.addInitScript(() => {
    localStorage.setItem('userId', '42')
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: '42', exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  })

  const hiddenVideos = new Set<string>()
  const videoFeedbackPuts: Array<{ id: string; kind: string }> = []
  const deletedPaths: string[] = []
  let feedFetchCount = 0

  const articleFeedbackList = [
    { articleId: articleA.articleId, kind: 'not_interested', title: articleA.title, authorName: '架构师甲', createdAt: 1798328000000 },
  ]
  const videoFeedbackList: Array<{ id: string; kind: string; title: string | null; authorId: string; createdAt: number }> = [
    { id: videoB.id, kind: 'not_interested', title: null, authorId: videoB.authorId, createdAt: 1798328100000 },
  ]

  await page.route('**/api/**', (route) => {
    const req = route.request()
    const { pathname } = new URL(req.url())
    if (pathname.endsWith('/content/cover')) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === '/api/recommendation/feed') {
      feedFetchCount++
      const items = [
        ...(hiddenVideos.has(videoA.id)
          ? []
          : [{ kind: 'video', id: videoA.id, reason: '近期发布', item: videoA }]),
        { kind: 'article', id: articleA.articleId, reason: '近期发布', item: articleA },
      ]
      return route.fulfill({
        json: { code: 200, data: { page: 1, size: 12, more: false, sources: { article: 'mysql', video: 'mysql' }, items } },
      })
    }
    if (pathname === `/api/recommendation/feedback/videos/${videoA.id}` && req.method() === 'PUT') {
      const body = req.postDataJSON()
      videoFeedbackPuts.push({ id: videoA.id, kind: body.kind })
      hiddenVideos.add(videoA.id)
      videoFeedbackList.unshift({
        id: videoA.id,
        kind: body.kind,
        title: videoA.title,
        authorId: videoA.authorId,
        createdAt: 1798328300000,
      })
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname === '/api/recommendation/feedback' && req.method() === 'GET') {
      return route.fulfill({ json: { code: 200, data: articleFeedbackList } })
    }
    if (pathname === '/api/recommendation/feedback/videos' && req.method() === 'GET') {
      return route.fulfill({ json: { code: 200, data: videoFeedbackList } })
    }
    if (pathname.startsWith('/api/recommendation/feedback/videos/') && req.method() === 'DELETE') {
      const targetId = pathname.split('/').pop()!
      deletedPaths.push(pathname)
      hiddenVideos.delete(targetId)
      const idx = videoFeedbackList.findIndex((r) => r.id === targetId)
      if (idx >= 0) videoFeedbackList.splice(idx, 1)
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname.startsWith('/api/recommendation/feedback/') && req.method() === 'DELETE') {
      const targetId = pathname.split('/').pop()!
      deletedPaths.push(pathname)
      const idx = articleFeedbackList.findIndex((r) => r.articleId === targetId)
      if (idx >= 0) articleFeedbackList.splice(idx, 1)
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname === '/api/user/space/42') {
      return route.fulfill({ json: { code: 200, data: { userId: '42', nickName: '测试用户' } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto('/')
  await expect(page.locator('.bili-video-item')).toHaveCount(1)
  expect(feedFetchCount).toBe(1)

  // Open video card feedback menu without navigating away from /
  await page.getByRole('button', { name: `调整《${videoA.title}》的推荐` }).click()
  await page.getByRole('menuitem', { name: '不再推荐该作者', exact: true }).click()

  expect(videoFeedbackPuts).toEqual([{ id: videoA.id, kind: 'hide_author' }])
  await expect(page.locator('.bili-video-item')).toHaveCount(0)
  expect(new URL(page.url()).pathname).toBe('/')
  expect(feedFetchCount).toBe(2)

  // Open RecommendationPreferences dialog: shows both video (including removed-video null title fallback) & article feedback
  await page.getByRole('button', { name: '推荐偏好', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '推荐偏好' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText(`减少来自该作者的推荐（${videoA.title}）`)
  await expect(dialog).toContainText('原视频已下架或删除')
  await expect(dialog).toContainText(articleA.title)

  // Restore hidden video -> calls DELETE /api/recommendation/feedback/videos/{videoId} and refreshes feed
  await dialog.locator('article').first().getByRole('button', { name: '恢复推荐' }).click()
  expect(deletedPaths).toContain(`/api/recommendation/feedback/videos/${videoA.id}`)
  await expect(page.locator('.bili-video-item')).toHaveCount(1)
  expect(feedFetchCount).toBe(3)
})

test('global AppHeader is transparent at top on non-Home pages and reveals liquid glass on scroll', async ({
  page,
}) => {
  await page.route('**/api/**', (route) => {
    const { pathname } = new URL(route.request().url())
    if (pathname.endsWith('/content/cover')) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/media/videos/${videoA.id}`) {
      return route.fulfill({ json: { code: 200, data: videoA } })
    }
    if (pathname === `/api/media/videos/${videoA.id}/analysis`) {
      return route.fulfill({ json: { code: 200, data: { status: 'disabled', duration: 95 } } })
    }
    if (pathname === `/api/videos/${videoA.id}/danmaku`) {
      return route.fulfill({ json: { code: 200, data: { items: [], hasMore: false } } })
    }
    if (pathname === `/api/videos/${videoA.id}/comments`) {
      return route.fulfill({ json: { code: 200, data: { items: [], total: 0, page: 1, size: 20 } } })
    }
    if (pathname === `/api/user/space/${videoA.authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: videoA.authorId, nickName: '视频UP主', followerCount: 1 } } })
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [videoB], more: false, total: 1 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto(`/video/${videoA.id}`)
  const header = page.locator('header.app-header')
  const glass = header.locator('.header-glass')
  await expect(header).toHaveClass(/is-at-top/)
  await expect(header).not.toHaveClass(/is-over-banner/)
  await expect(glass).toHaveCSS('opacity', '0')

  await page.evaluate(() => window.scrollTo(0, 120))
  await expect(header).not.toHaveClass(/is-at-top/)
  await expect(glass).toHaveCSS('opacity', '1')

  await page.evaluate(() => window.scrollTo(0, 0))
  await expect(header).toHaveClass(/is-at-top/)
  await expect(glass).toHaveCSS('opacity', '0')
})

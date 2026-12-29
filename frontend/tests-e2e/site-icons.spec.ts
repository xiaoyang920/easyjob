import { expect, test } from '@playwright/test'
const spaceIconsSlot = 'spaceIcons'

function pack(id: string, name: string) {
  const images = Object.fromEntries(['article', 'collect', 'like', 'notice', 'link']
    .map(key => [key, `/uploads/icon-test/${id}/${key}.png`]))
  return { artworkId: id, slot: spaceIconsSlot, name, assets: { images, items: [] }, settings: {}, version: 1 }
}

test('a worn icon pack follows the account across pages while a visited space shows its owner’s pack', async ({ page }) => {
  const first = pack('101', '青叶图标')
  const theme = '/images/decoration-icons/orbit-cat/'
  const navigation = {
    '/create-article': 'compose', '/draft-box': 'draft', '/chat': 'message',
    '/notifications': 'bell', '/user-space': 'space', '/ai-chat': 'assistant'
  }
  for (const key of [...Object.values(navigation), 'sun', 'moon', 'coin']) {
    first.assets.images[key] = `${theme}${key}.webp`
  }
  const second = pack('102', '云朵图标')
  const visitor = pack('103', '星辰图标')
  let worn: ReturnType<typeof pack> | undefined = first
  const appearance = () => ({ spaceBannerUrl: null, spaceBannerPosition: 50,
    equippedArtworks: worn ? { [spaceIconsSlot]: worn } : {} })

  await page.addInitScript(() => {
    localStorage.setItem('token', `qa.${btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 }))}.test`)
    localStorage.setItem('userId', '7')
    localStorage.setItem('easyjob-display-mode', 'light')
  })
  await page.routeWebSocket(/\/ws\/(article|chat)/, () => {})
  await page.route('**/uploads/icon-test/**', async route => {
    if (route.request().url().endsWith('/102/notice.png')) return route.fulfill({ status: 404 })
    return route.fulfill({ contentType: 'image/png',
      body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGMAAQAABQABphZVxQAAAABJRU5ErkJggg==', 'base64') })
  })
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    let data: unknown = []
    const article = { articleId: '42', authorId: '9', userId: '9', authorName: '示例作者', title: '图标包验收',
      canReadFull: true, tags: [], status: 1, hasLiked: true, likeCount: 1, content: '<p>测试正文</p>' }
    if (path.endsWith('/user/space/7')) data = appearance()
    else if (path.endsWith('/user/space/9')) data = { nickName: '示例作者', equippedArtworks: { [spaceIconsSlot]: visitor } }
    else if (path.endsWith('/space-customization')) data = { appearance: appearance(), products: [],
      artworks: [first, second], ownedArtworks: [first.artworkId, second.artworkId], quotes: {}, balance: 30 }
    else if (path.endsWith('/artworks/' + spaceIconsSlot)) {
      worn = route.request().method() === 'PUT' ? second : undefined
      data = appearance()
    } else if (path.endsWith('/recommendation/feed')) {
      data = { page: 1, size: 12, more: false, sources: { article: 'mysql' }, items: [{ kind: 'article', id: article.articleId, reason: '近期发布', item: article }] }
    } else if (path.endsWith('/article/recommend') || path.endsWith('/article/user/9')) data = { records: [article], pages: 1 }
    else if (path.endsWith('/article/detail/42')) data = article
    else if (path.startsWith('/api/reading/')) data = { sessionId: 'read-qa', sessionToken: 'read-qa', level: 0, totalSeconds: 0, nextLevel: 1, secondsToNext: 1800, rules: [] }
    else if (path.endsWith('/comment/quote-markers')) data = { records: [], total: 0, pages: 1 }
    else if (path.endsWith('/comment/list')) data = { records: [{ commentId: '77', userId: '9', userNickName: '示例作者',
      content: '测试评论', likeCount: 0, replyCount: 0 }], total: 1, current: 1, pages: 1 }
    else if (path.endsWith('unread-count')) data = 0
    await route.fulfill({ json: { code: 200, data } })
  })

  await page.goto('/')
  const navArticle = page.locator('nav a[href="/create-article"] .space-icon')
  for (const [route, key] of Object.entries(navigation)) {
    const icon = page.locator(`#app-navigation-links a[href="${route}"] img.space-icon`)
    await expect(icon).toHaveAttribute('src', first.assets.images[key])
    await expect(icon).toHaveCSS('width', '28px')
    await expect.poll(() => icon.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBe(128)
  }
  const mode = page.locator('.theme-mode summary')
  await expect(mode.locator('.space-icon')).toHaveAttribute('src', first.assets.images.sun)
  await expect(mode.locator('.space-icon')).toHaveCSS('width', '25px')
  await mode.click()
  await page.getByRole('button', { name: '夜间', exact: true }).click()
  await expect(mode.locator('.space-icon')).toHaveAttribute('src', first.assets.images.moon)
  await expect(page.locator('.card-arrow .space-icon')).toHaveAttribute('src', first.assets.images.link)
  await page.goto('/article/42')
  await expect(page.getByRole('button', { name: '点赞', exact: true })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.action-btn.like-btn .space-icon')).toHaveAttribute('src', first.assets.images.like)
  await expect(page.locator('.action-btn.collect-btn .space-icon')).toHaveAttribute('src', first.assets.images.collect)
  await expect(page.locator('.action-btn.coin-btn .space-icon')).toHaveAttribute('src', first.assets.images.coin)
  await expect(page.locator('.action-btn.share-btn .space-icon')).toHaveAttribute('src', first.assets.images.link)
  await expect(page.locator('.like-btn:not(.action-btn) .space-icon').first()).toHaveAttribute('src', first.assets.images.like)

  await page.goto('/user-space/9')
  const spaceTabIcon = page.locator('.tab-item .space-icon').first()
  await expect(spaceTabIcon).toHaveAttribute('src', visitor.assets.images.article)
  await expect(spaceTabIcon).toHaveCSS('width', '24px')
  await expect(page.locator('.notice-title .space-icon')).toHaveCSS('width', '26px')
  await expect(page.locator('.space-card-index .space-icon')).toHaveCSS('width', '30px')
  await expect(navArticle).toHaveAttribute('src', first.assets.images.compose)
  await page.setViewportSize({ width: 390, height: 850 })
  await expect(spaceTabIcon).toHaveCSS('width', '22px')
  await expect(mode.locator('.space-icon')).toHaveCSS('width', '23px')
  await page.locator('.app-nav-toggle').click()
  const menu = page.getByRole('navigation', { name: '平台导航' })
  await expect(navArticle).toBeVisible()
  const menuBox = await menu.boundingBox()
  expect(menuBox!.x).toBeGreaterThanOrEqual(0)
  expect(menuBox!.x + menuBox!.width).toBeLessThanOrEqual(390)
  await page.setViewportSize({ width: 1280, height: 900 })

  await page.goto('/space-customization')
  const slot = page.locator('.customization-options section').filter({ has: page.getByRole('heading', { name: '全站图标包' }) })
  await slot.getByRole('button', { name: second.name }).click()
  await slot.getByRole('button', { name: '使用', exact: true }).click()
  await expect(navArticle).toHaveAttribute('src', second.assets.images.article)
  await expect(page.locator('nav a[href="/draft-box"] svg')).toBeVisible()
  await expect(page.locator('nav a[href="/notifications"] svg')).toBeVisible()
  await slot.getByRole('button', { name: '取消使用' }).click()
  await expect(navArticle).toHaveCount(0)
  await expect(page.locator('nav a[href="/create-article"] svg')).toBeVisible()
})

import { expect, test, type Page, type Route } from '@playwright/test'

type CoinAttempt = { count: number; requestId: string }

async function mockArticles(
  page: Page,
  articleState: (articleId: string) => { isOriginal: number; userCoinedCount: number },
  availableBalance: () => number,
  submitCoin: (route: Route, articleId: string) => Promise<void>
) {
  await page.addInitScript(() => {
    const token = btoa(JSON.stringify({ sub: '7', exp: Math.floor(Date.now() / 1000) + 3600 }))
    localStorage.setItem('token', `qa.${token}.coin`)
    localStorage.setItem('userId', '7')
  })
  await page.routeWebSocket(/\/ws\/(article|chat)/, () => {})
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname
    let data: unknown = []
    const detail = path.match(/^\/api\/article\/detail\/(\d+)$/)
    const coin = path.match(/^\/api\/action\/article\/(\d+)\/coin$/)
    if (detail) {
      const articleId = detail[1]!
      const state = articleState(articleId)
      data = {
        articleId, title: `文章投币 ${articleId}`, authorId: '9', ...state,
        coinCount: state.userCoinedCount, content: '<p>测试文章正文</p>', canReadFull: true, tags: []
      }
    } else if (path === '/api/coins/summary') {
      data = { currentBalance: availableBalance() }
    } else if (path.startsWith('/api/reading/')) {
      data = { sessionId: 'read-qa', sessionToken: 'read-qa', level: 0, totalSeconds: 0, nextLevel: 1, secondsToNext: 1800, rules: [] }
    } else if (path.endsWith('/comment/list') || path.endsWith('/comment/quote-markers')) {
      data = { records: [], total: 0, pages: 1 }
    } else if (coin) {
      return submitCoin(route, coin[1]!)
    }
    await route.fulfill({ json: { code: 200, data } })
  })
}

function coinResult(articleId: string, count: number) {
  return {
    code: 200,
    data: { articleId, articleCoinCount: count, userCoinedCount: count, balance: 0,
      liked: true, likeCount: 1, growthBonusSeconds: 0, authorSettledCoins: 0 }
  }
}

for (const isOriginal of [0, 1]) {
  test(`${isOriginal ? 'original' : 'reposted'} article accepts one vote and reuses its request after a lost response`, async ({ page }) => {
    const attempts: CoinAttempt[] = []
    let userCoinedCount = 0
    const count = isOriginal ? 2 : 1
    await mockArticles(page, () => ({ isOriginal, userCoinedCount }), () => count - userCoinedCount, async (route, articleId) => {
      const attempt = route.request().postDataJSON() as CoinAttempt
      attempts.push(attempt)
      if (attempts.length === 1) {
        userCoinedCount = attempt.count
        if (isOriginal) return route.fulfill({ status: 503, json: { code: 503, message: '投币结果暂不可用' } })
        return route.abort('failed')
      }
      await route.fulfill({ json: coinResult(articleId, userCoinedCount) })
    })

    await page.goto('/article/42')
    const vote = page.getByRole('button', { name: '投币', exact: true })
    await vote.click()
    const dialog = page.getByRole('dialog', { name: '给文章投币' })
    await expect(dialog.getByRole('button', { name: /^2 枚硬币/ })).toHaveCount(isOriginal)
    const confirm = dialog.getByRole('button', { name: `确认投 ${count} 枚硬币` })
    await confirm.click()
    await expect(dialog.getByRole('alert')).toBeVisible()
    await dialog.getByRole('button', { name: '取消' }).click()
    await vote.click()
    await confirm.click()
    await expect(dialog).toBeHidden()
    expect(attempts).toHaveLength(2)
    expect(attempts[1]).toEqual(attempts[0])
    expect(attempts[0]?.count).toBe(count)

    const voted = page.getByRole('button', { name: `已投 ${count} 枚硬币` })
    await voted.click()
    await expect(dialog).toBeHidden()
    await page.reload()
    await expect(voted).toBeVisible()
  })
}

test('an unresolved request on an original article does not carry over to a repost', async ({ page }) => {
  const attempts: CoinAttempt[] = []
  await mockArticles(page, id => ({ isOriginal: id === '42' ? 1 : 0, userCoinedCount: 0 }), () => 3, async (route, articleId) => {
    attempts.push(route.request().postDataJSON())
    if (articleId === '42') return route.abort('failed')
    await route.fulfill({ json: coinResult(articleId, 1) })
  })
  await page.goto('/article/42')
  const vote = page.getByRole('button', { name: '投币', exact: true })
  const dialog = page.getByRole('dialog', { name: '给文章投币' })
  await vote.click()
  await dialog.getByRole('button', { name: '确认投 2 枚硬币' }).click()
  await expect(dialog.getByRole('alert')).toBeVisible()
  await dialog.getByRole('button', { name: '取消' }).click()
  await page.evaluate(() => {
    history.pushState({}, '', '/article/43')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  await expect(page.getByRole('heading', { name: '文章投币 43', exact: true })).toBeVisible()
  await vote.click()
  await dialog.getByRole('button', { name: '确认投 1 枚硬币' }).click()
  await expect(dialog).toBeHidden()
  expect(attempts.map(attempt => attempt.count)).toEqual([2, 1])
  expect(attempts[1]?.requestId).not.toBe(attempts[0]?.requestId)
})

test('a balance rejection refreshes the balance and clears the rejected request', async ({ page }) => {
  const attempts: CoinAttempt[] = []
  let balance = 2
  await mockArticles(page, () => ({ isOriginal: 1, userCoinedCount: 0 }), () => balance, async (route, articleId) => {
    const attempt = route.request().postDataJSON() as CoinAttempt
    attempts.push(attempt)
    if (attempts.length === 1) {
      balance = 1
      return route.fulfill({ json: { code: 409, message: '硬币余额不足' } })
    }
    await route.fulfill({ json: coinResult(articleId, attempt.count) })
  })
  await page.goto('/article/42')
  const vote = page.getByRole('button', { name: '投币', exact: true })
  const dialog = page.getByRole('dialog', { name: '给文章投币' })
  const confirm = dialog.getByRole('button', { name: '确认投 2 枚硬币' })
  await vote.click()
  await confirm.click()
  await expect(dialog.getByRole('alert')).toHaveText('硬币余额不足')
  await expect(dialog.getByRole('button', { name: '余额不足，去做任务领币' })).toBeVisible()
  await dialog.getByRole('button', { name: '取消' }).click()

  balance = 2
  await vote.click()
  await confirm.click()
  await expect(dialog).toBeHidden()
  expect(attempts.map(attempt => attempt.count)).toEqual([2, 2])
  expect(attempts[1]?.requestId).not.toBe(attempts[0]?.requestId)
})

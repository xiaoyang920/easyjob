import { expect, test } from '@playwright/test'

const videoId = '0359802dae494a77ad9e4fa7acb7eb89'
const authorId = '4017042934638028549'
const viewerId = '900123456789123456'

const sampleVideo = {
  id: videoId,
  authorId,
  coverUrl: `/api/media/${videoId}/content/cover`,
  playbackUrl: `/api/media/${videoId}/play`,
  streamUrl: `/api/media/${videoId}/content/stream`,
  title: '视频互动全链路测试',
  summary: '测试弹幕、评论、置顶、回复、通知与举报。',
  topic: '后端',
  tags: ['弹幕'],
  publishedAt: 1798378200000,
  duration: 120,
  hls: false,
  views: 18,
}

const png = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGMAAQAABQABphZVxQAAAABJRU5ErkJggg==',
  'base64',
)

test('danmaku send/color/realtime/remove, comments/replies/like/pin/report, and notification target jump', async ({
  page,
}) => {
  await page.addInitScript((uid) => {
    localStorage.setItem('userId', uid)
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: uid, exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  }, authorId)

  let wsConnectedUrl = ''
  let sendWsEvent: ((payload: unknown) => void) | null = null
  await page.routeWebSocket(/\/ws\/video\//, (ws) => {
    wsConnectedUrl = ws.url()
    sendWsEvent = (payload) => ws.send(JSON.stringify(payload))
    ws.send(JSON.stringify({ type: 'ready', videoId }))
  })

  const danmakuStore = [
    { id: '20', userId: viewerId, text: '初始历史弹幕', atMs: 4000, color: '#FFFFFF' },
  ]
  let commentSeq = 50
  const commentsStore: Array<Record<string, unknown>> = [
    {
      id: '42',
      userId: viewerId,
      nickname: '观众甲',
      avatar: null,
      text: '讲得很清楚！',
      rootId: null,
      replyTo: null,
      replyNickname: null,
      likes: 2,
      liked: false,
      replies: 1,
      pinned: false,
      createdAt: 1798378200000,
    },
  ]
  const repliesStore: Record<string, Array<Record<string, unknown>>> = {
    '42': [
      {
        id: '43',
        userId: authorId,
        nickname: 'xy',
        avatar: null,
        text: '感谢支持',
        rootId: '42',
        replyTo: '42',
        replyNickname: '观众甲',
        likes: 0,
        liked: false,
        replies: 0,
        pinned: false,
        createdAt: 1798378260000,
      },
    ],
  }
  const reportedPayloads: Array<{ path: string; reason: string }> = []
  let postedDanmaku: { text?: string; atMs?: number; color?: string } | null = null

  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const { pathname, searchParams } = new URL(req.url())
    if (pathname === `/api/media/videos/${videoId}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (pathname === `/api/media/${videoId}/analysis`) {
      return route.fulfill({ json: { code: 200, data: { status: 'disabled', duration: 120 } } })
    }
    if (pathname === `/api/media/${videoId}/content/cover`) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/videos/${videoId}/danmaku` && req.method() === 'GET') {
      return route.fulfill({ json: { code: 200, data: { items: danmakuStore, hasMore: false } } })
    }
    if (pathname === `/api/videos/${videoId}/danmaku` && req.method() === 'POST') {
      const body = req.postDataJSON()
      postedDanmaku = body
      const created = { id: '23', userId: authorId, text: body.text, atMs: body.atMs, color: body.color }
      danmakuStore.push(created)
      return route.fulfill({ json: { code: 200, data: created } })
    }
    if (pathname === `/api/videos/${videoId}/danmaku/23` && req.method() === 'DELETE') {
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname === `/api/videos/${videoId}/comments` && req.method() === 'GET') {
      const sort = searchParams.get('sort') || 'latest'
      const sorted = [...commentsStore].sort((a, b) => {
        if (Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1
        if (sort === 'hot' && a.likes !== b.likes) return Number(b.likes) - Number(a.likes)
        return Number(b.id) - Number(a.id)
      })
      return route.fulfill({
        json: { code: 200, data: { items: sorted, total: sorted.length, page: 1, size: 20 } },
      })
    }
    if (pathname === `/api/videos/${videoId}/comments` && req.method() === 'POST') {
      const body = req.postDataJSON()
      const id = String(++commentSeq)
      if (body.replyTo) {
        const rep = {
          id,
          userId: authorId,
          nickname: 'xy',
          avatar: null,
          text: body.text,
          rootId: '42',
          replyTo: String(body.replyTo),
          replyNickname: '观众甲',
          likes: 0,
          liked: false,
          replies: 0,
          pinned: false,
          createdAt: Date.now(),
        }
        repliesStore['42'] = [rep, ...(repliesStore['42'] || [])]
        commentsStore[0].replies = repliesStore['42'].length
        return route.fulfill({ json: { code: 200, data: rep } })
      }
      const created = {
        id,
        userId: authorId,
        nickname: 'xy',
        avatar: null,
        text: body.text,
        rootId: null,
        replyTo: null,
        replyNickname: null,
        likes: 0,
        liked: false,
        replies: 0,
        pinned: false,
        createdAt: Date.now(),
      }
      commentsStore.unshift(created)
      return route.fulfill({ json: { code: 200, data: created } })
    }
    if (pathname === `/api/videos/${videoId}/comments/42/replies`) {
      const list = repliesStore['42'] || []
      return route.fulfill({
        json: { code: 200, data: { items: list, total: list.length, page: 1, size: 20 } },
      })
    }
    if (pathname === `/api/videos/${videoId}/comments/43` && req.method() === 'GET') {
      return route.fulfill({ json: { code: 200, data: repliesStore['42'][0] } })
    }
    if (pathname === `/api/videos/${videoId}/comments/42/like`) {
      const liked = req.method() === 'PUT'
      commentsStore[0].liked = liked
      commentsStore[0].likes = liked ? 3 : 2
      return route.fulfill({ json: { code: 200, data: { liked, likes: commentsStore[0].likes } } })
    }
    if (pathname === `/api/videos/${videoId}/comments/42/pin`) {
      commentsStore[0].pinned = req.method() === 'PUT'
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname.endsWith('/reports') && req.method() === 'POST') {
      reportedPayloads.push({ path: pathname, reason: req.postDataJSON().reason })
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname === `/api/user/space/${authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: authorId, nickName: 'xy', role: 2, followerCount: 1 } } })
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [], more: false, total: 0 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto(`/video/${videoId}?comment=43`)
  // 1. WebSocket connected to same-origin /ws/video/{id} without token in URL
  await expect.poll(() => wsConnectedUrl).toContain(`/ws/video/${videoId}`)
  expect(wsConnectedUrl).not.toContain('token=')

  // 2. Notification jump expanded root 42 and highlighted reply 43
  await expect(page.locator('#video-comment-43')).toHaveClass(/highlighted/)
  await expect(page.locator('#video-comment-43')).toContainText('感谢支持')

  // 3. Send colored danmaku & verify deduplication + sticky remove via WS
  await page.getByLabel('选择弹幕颜色').click()
  await page.getByRole('button', { name: '天际蓝' }).click()
  await page.getByLabel('发送视频弹幕').fill('这一步很清楚')
  await page.getByRole('button', { name: '发送', exact: true }).click()
  await expect.poll(() => postedDanmaku).toEqual({ text: '这一步很清楚', atMs: 0, color: '#00AEEC' })

  // Expand danmaku list drawer -> 2 items (initial + sent), duplicate WS add doesn't duplicate
  await page.getByRole('button', { name: /弹幕列表/ }).click()
  await expect(page.locator('.dm-row')).toHaveCount(2)
  sendWsEvent!({
    type: 'danmaku.add',
    videoId,
    id: '23',
    userId: authorId,
    text: '这一步很清楚',
    atMs: 0,
    color: '#00AEEC',
  })
  await expect(page.locator('.dm-row')).toHaveCount(2)

  // WS danmaku.remove removes #20 and sticky-blocks stale re-appearance
  sendWsEvent!({ type: 'danmaku.remove', videoId, id: '20' })
  await expect(page.locator('.dm-row')).toHaveCount(1)
  sendWsEvent!({
    type: 'danmaku.add',
    videoId,
    id: '20',
    userId: viewerId,
    text: '初始历史弹幕',
    atMs: 4000,
    color: '#FFFFFF',
  })
  await expect(page.locator('.dm-row')).toHaveCount(1)

  // 4. Comment like, pin, post new comment, and report comment
  const rootRow = page.locator('#video-comment-42')
  await rootRow.getByRole('button', { name: '2', exact: true }).click()
  await expect(rootRow.getByRole('button', { name: '3', exact: true })).toBeVisible()

  await rootRow.getByRole('button', { name: '置顶', exact: true }).click()
  await expect(rootRow.locator('.pin-pill')).toBeVisible()

  await page.getByLabel('发表视频评论').fill('新发表的一级评论')
  await page.getByRole('button', { name: '发布', exact: true }).click()
  await expect(page.getByText('新发表的一级评论')).toBeVisible()

  await rootRow.getByRole('button', { name: '举报', exact: true }).first().click()
  const reportDialog = page.getByRole('dialog', { name: '举报互动内容' })
  await expect(reportDialog).toBeVisible()
  await reportDialog.getByLabel('举报原因').fill('重复刷屏')
  await reportDialog.getByRole('button', { name: '提交举报' }).click()
  await expect.poll(() => reportedPayloads.length).toBe(1)
  expect(reportedPayloads[0]).toEqual({
    path: `/api/videos/${videoId}/comments/42/reports`,
    reason: '重复刷屏',
  })
})

test('sending danmaku renders only one bullet even when WS danmaku.add arrives before HTTP POST resolves', async ({
  page,
}) => {
  await page.addInitScript((uid) => {
    localStorage.setItem('userId', uid)
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: uid, exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  }, authorId)

  let sendWsEvent: ((payload: unknown) => void) | null = null
  await page.routeWebSocket(/\/ws\/video\//, (ws) => {
    sendWsEvent = (payload) => ws.send(JSON.stringify(payload))
    ws.send(JSON.stringify({ type: 'ready', videoId }))
  })

  let releaseStream!: () => void
  const holdStream = new Promise<void>((resolve) => {
    releaseStream = resolve
  })

  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const { pathname } = new URL(req.url())
    if (pathname === `/api/media/videos/${videoId}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (pathname === `/api/media/${videoId}/analysis`) {
      return route.fulfill({ json: { code: 200, data: { status: 'disabled', duration: 120 } } })
    }
    if (pathname === `/api/media/${videoId}/content/cover`) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/media/${videoId}/content/stream`) {
      await holdStream
      return route.fulfill({ status: 204 })
    }
    if (pathname === `/api/videos/${videoId}/danmaku` && req.method() === 'GET') {
      return route.fulfill({ json: { code: 200, data: { items: [], hasMore: false } } })
    }
    if (pathname === `/api/videos/${videoId}/danmaku` && req.method() === 'POST') {
      const body = req.postDataJSON()
      const created = { id: '88', userId: authorId, text: body.text, atMs: body.atMs, color: body.color }
      // Simulate Redis/WS broadcast arriving BEFORE HTTP response finishes
      sendWsEvent!({ type: 'danmaku.add', videoId, ...created })
      await new Promise((r) => setTimeout(r, 40))
      return route.fulfill({ json: { code: 200, data: created } })
    }
    if (pathname === `/api/videos/${videoId}/comments`) {
      return route.fulfill({ json: { code: 200, data: { items: [], total: 0, page: 1, size: 20 } } })
    }
    if (pathname === `/api/user/space/${authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: authorId, nickName: 'xy', role: 2, followerCount: 1 } } })
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [], more: false, total: 0 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto(`/video/${videoId}`)
  await page.getByRole('button', { name: `播放 ${sampleVideo.title}` }).click()
  await expect(page.locator('.player-stage video')).toBeVisible()

  await page.getByLabel('发送视频弹幕').fill('测试')
  await page.getByRole('button', { name: '发送', exact: true }).click()

  await expect(page.locator('.danmaku-bullet')).toHaveCount(1)
  await expect(page.locator('.danmaku-bullet').first()).toContainText('测试')
  await page.waitForTimeout(120)
  await expect(page.locator('.danmaku-bullet')).toHaveCount(1)
  releaseStream()
})

test('admin video reports panel lists reports and executes remove and dismiss', async ({ page }) => {
  await page.addInitScript((uid) => {
    localStorage.setItem('userId', uid)
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: uid, exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  }, authorId)

  let reports = [
    {
      id: '91',
      postId: '20',
      videoId,
      kind: 'danmaku',
      reporterId: viewerId,
      reason: '刷屏弹幕',
      userId: '777',
      text: '广告链接',
      atMs: 12000,
      createdAt: 1798378200000,
    },
    {
      id: '92',
      postId: '42',
      videoId,
      kind: 'comments',
      reporterId: viewerId,
      reason: '误报测试',
      userId: '888',
      text: '正常技术讨论',
      atMs: null,
      createdAt: 1798378260000,
    },
  ]
  const resolved: string[] = []

  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url())
    if (pathname === '/api/admin/me') {
      return route.fulfill({
        json: { code: 200, data: { userId: authorId, nickName: 'xy', role: 2, permissions: ['overview.read'] } },
      })
    }
    if (pathname === '/api/admin/overview') {
      return route.fulfill({ json: { code: 200, data: { users: 1, published: 1, restricted: 0, removed: 0, readingSeconds: 0, pendingReviews: 0, rules: [] } } })
    }
    if (pathname === '/api/admin/video-reports') {
      return route.fulfill({
        json: { code: 200, data: { items: reports, total: reports.length, page: 1, size: 20 } },
      })
    }
    if (pathname === '/api/admin/video-reports/91/remove') {
      resolved.push('91:remove')
      reports = reports.filter((r) => r.id !== '91')
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname === '/api/admin/video-reports/92/dismiss') {
      resolved.push('92:dismiss')
      reports = reports.filter((r) => r.id !== '92')
      return route.fulfill({ json: { code: 200, data: true } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto('/admin?section=videoReports')
  await expect(page.getByText('广告链接')).toBeVisible()
  await expect(page.getByText('正常技术讨论')).toBeVisible()

  await page.getByRole('button', { name: '删除内容' }).first().click()
  await page.getByRole('button', { name: '确认删除' }).click()
  await expect(page.getByText('广告链接')).toHaveCount(0)

  await page.getByRole('button', { name: '驳回举报' }).click()
  await expect(page.getByText('暂无待处理的视频评论或弹幕举报')).toBeVisible()
  expect(resolved).toEqual(['91:remove', '92:dismiss'])
})

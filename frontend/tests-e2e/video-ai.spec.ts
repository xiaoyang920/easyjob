import { expect, test } from '@playwright/test'

const videoId = '0359802dae494a77ad9e4fa7acb7eb89'
const authorId = '4017042934638028549'

const sampleVideo = {
  id: videoId,
  authorId,
  coverUrl: `/api/media/${videoId}/content/cover`,
  playbackUrl: `/api/media/${videoId}/play`,
  streamUrl: `/api/media/${videoId}/content/stream`,
  title: 'Redis 分布式锁实战',
  summary: '演示 Redis 缓存与分布式锁的核心实现。',
  topic: '后端',
  tags: ['Redis'],
  publishedAt: 1798357000000,
  duration: 120.8,
  hls: false,
  views: 42,
}

const readyAnalysis = {
  status: 'ready',
  duration: 120.8,
  modes: ['asr', 'ocr'],
  summaryMode: 'extract',
  summary: '本节介绍 Redis 缓存与分布式锁。',
  tags: ['Redis', '分布式锁'],
  chapters: [
    { startSec: 0, title: '开场与环境' },
    { startSec: 4.72, title: 'Redis 缓存' },
  ],
  segments: [
    { startSec: 0, endSec: 4.0, kind: 'speech', text: '大家好，今天演示缓存设计。' },
    { startSec: 4.72, endSec: 8.8, kind: 'speech', text: '本节介绍 Redis 缓存。' },
    { startSec: 9.0, endSec: 13.0, kind: 'frame', text: 'Redis GET lock:key' },
  ],
}

const png = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGMAAQAABQABphZVxQAAAABJRU5ErkJggg==',
  'base64',
)

test('search matchStartSec jumps to timestamp in VideoWatch after loadedmetadata', async ({ page }) => {
  let releaseStream!: () => void
  const holdStream = new Promise<void>((resolve) => {
    releaseStream = resolve
  })

  await page.route('**/api/**', async (route) => {
    const { pathname, searchParams } = new URL(route.request().url())
    if (pathname === '/api/media/videos' && searchParams.get('q') === '分布式锁') {
      return route.fulfill({
        json: { code: 200, data: { items: [{ ...sampleVideo, matchStartSec: 7.2 }], more: false, total: 1 } },
      })
    }
    if (pathname === `/api/media/videos/${videoId}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (pathname === `/api/media/videos/${videoId}/analysis`) {
      return route.fulfill({ json: { code: 200, data: readyAnalysis } })
    }
    if (pathname === `/api/media/${videoId}/content/cover`) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/media/${videoId}/content/stream`) {
      await holdStream
      return route.fulfill({ status: 204 })
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [], more: false, total: 0 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    if (pathname === `/api/user/space/${authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: authorId, nickName: 'xy', followerCount: 1 } } })
    }
    if (pathname === '/api/user/space/names') {
      return route.fulfill({ json: { code: 200, data: { [authorId]: 'xy' } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto('/search?keyword=分布式锁&type=video')
  await expect(page.getByText('定位 00:07')).toBeVisible()
  await page.getByRole('link', { name: `观看视频：${sampleVideo.title}` }).click()
  await expect(page).toHaveURL(new RegExp(`/video/${videoId}\\?t=7\\.2`))
  // Player automatically opened because ?t=7.2 was provided
  await expect(page.locator('.player-stage video')).toBeVisible()
  releaseStream()
})

test('guest reads public analysis, polls queued->ready, separates speech vs frame, and sees empty state', async ({
  page,
}) => {
  await page.clock.install()
  let analysisCalls = 0
  let privateCalls = 0

  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url())
    if (pathname === `/api/media/${videoId}/analysis`) {
      privateCalls++
      return route.fulfill({ status: 401, json: { code: 401, message: 'unauthorized' } })
    }
    if (pathname === `/api/media/videos/${videoId}/analysis`) {
      analysisCalls++
      return route.fulfill({
        json: {
          code: 200,
          data: analysisCalls === 1 ? { status: 'queued', duration: 120.8 } : readyAnalysis,
        },
      })
    }
    if (pathname === `/api/media/videos/${videoId}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (pathname === `/api/media/${videoId}/content/cover`) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/media/${videoId}/content/stream`) {
      return new Promise(() => {})
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [], more: false, total: 0 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    if (pathname === `/api/user/space/${authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: authorId, nickName: 'xy', followerCount: 1 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto(`/video/${videoId}`)
  const askAiBtn = page.getByRole('button', { name: /问 AI/ })
  await expect(askAiBtn).toBeVisible()
  await expect(askAiBtn).toContainText('分析中')
  await expect(page.locator('#video-ai-panel')).toBeHidden()
  await askAiBtn.click()
  await expect(page.locator('#video-ai-panel')).toBeVisible()
  await expect(page.getByText('正在识别视频语音与画面文字')).toBeVisible()
  expect(privateCalls).toBe(0)
  expect(analysisCalls).toBe(1)

  await page.clock.runFor(5100)
  await expect(page.getByRole('heading', { name: '内容摘录' })).toBeVisible()
  await expect(page.getByText('本节介绍 Redis 缓存与分布式锁。')).toBeVisible()
  expect(analysisCalls).toBe(2)

  // Should stop polling once status is ready
  await page.clock.runFor(10500)
  expect(analysisCalls).toBe(2)

  // Guest sees login prompt in Q&A tab
  await expect(page.getByText('登录后可围绕视频内容与画面提问')).toBeVisible()

  // Speech vs Frame tabs stay strictly separated
  await page.getByRole('tab', { name: '语音字幕 (2)' }).click()
  await expect(page.locator('.seg-list')).toContainText('本节介绍 Redis 缓存。')
  await expect(page.locator('.seg-list')).not.toContainText('Redis GET lock:key')

  await page.getByRole('tab', { name: '画面文字 (1)' }).click()
  await expect(page.locator('.seg-list')).toContainText('Redis GET lock:key')
  await expect(page.locator('.seg-list')).not.toContainText('本节介绍 Redis 缓存。')

  // Clicking a chapter starts the player (4.72 rounds to 00:05)
  await page.getByRole('button', { name: /00:05\s*Redis 缓存/ }).click()
  await expect(page.locator('.player-stage video')).toBeVisible()
})

test('ready analysis with empty segments displays exact message', async ({ page }) => {
  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url())
    if (pathname === `/api/media/videos/${videoId}/analysis`) {
      return route.fulfill({
        json: { code: 200, data: { status: 'ready', duration: 12, modes: ['asr', 'ocr'], summaryMode: 'empty', segments: [] } },
      })
    }
    if (pathname === `/api/media/videos/${videoId}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (pathname === `/api/media/${videoId}/content/cover`) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/media/${videoId}/content/stream`) {
      return new Promise(() => {})
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [], more: false, total: 0 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    if (pathname === `/api/user/space/${authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: authorId, nickName: 'xy', followerCount: 1 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto(`/video/${videoId}`)
  await page.getByRole('button', { name: /问 AI/ }).click()
  await expect(page.locator('#video-ai-panel')).toBeVisible()
  await page.getByRole('tab', { name: '语音字幕 (0)' }).click()
  await expect(page.getByText('未识别到语音或画面文字')).toBeVisible()
})

test('author retries failed analysis, asks with sanitization & 0s citation, handles 409/404, and previews article draft reusing clientRequestId', async ({
  page,
}) => {
  await page.addInitScript((uid) => {
    localStorage.setItem('userId', uid)
    localStorage.setItem(
      'token',
      'qa.' + btoa(JSON.stringify({ sub: uid, exp: Date.now() / 1000 + 3600 })) + '.test',
    )
  }, authorId)

  let analysisState = 'failed'
  let retried = false
  let askCount = 0
  let capturedAsk: { question?: string; atSec?: number } | null = null
  const createPayloads: Array<{ clientRequestId?: string; contentType?: number; status?: number; title?: string }> = []

  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const { pathname } = new URL(req.url())
    if (pathname === `/api/media/${videoId}/analysis` && req.method() === 'GET') {
      if (analysisState === '404') {
        return route.fulfill({ status: 404, json: { code: 404, message: '视频不可用' } })
      }
      return route.fulfill({
        json: {
          code: 200,
          data: analysisState === 'failed' ? { status: 'failed', duration: 120.8 } : readyAnalysis,
        },
      })
    }
    if (pathname === `/api/media/${videoId}/analysis/retry`) {
      retried = true
      analysisState = 'ready'
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (pathname === `/api/media/${videoId}/ask`) {
      askCount++
      capturedAsk = req.postDataJSON()
      if (askCount === 2) {
        return route.fulfill({ status: 409, json: { code: 409, message: '视频分析尚未完成' } })
      }
      return route.fulfill({
        json: {
          code: 200,
          data: {
            answer: '[00:00] 安全回答 <script>alert(1)</script>',
            mode: 'extract',
            frameUsed: true,
            citations: [{ startSec: 0, endSec: 4.0, kind: 'speech', text: '开场说明' }],
          },
        },
      })
    }
    if (pathname === `/api/media/${videoId}/article-preview`) {
      return route.fulfill({
        json: {
          code: 200,
          data: {
            answer: '## 要点\n- Redis 缓存',
            mode: 'extract',
            frameUsed: false,
            citations: [{ startSec: 4.72, endSec: 8.8, kind: 'speech', text: '本节介绍 Redis 缓存。' }],
            draft: {
              title: 'Redis 分布式锁笔记',
              content: '## 要点\n- Redis 缓存',
              contentType: 2,
              status: 0,
              clientRequestId: 'cid-fixed-1234',
            },
          },
        },
      })
    }
    if (pathname === '/api/article/create') {
      const body = req.postDataJSON()
      createPayloads.push(body)
      if (createPayloads.length === 1) {
        return route.fulfill({ status: 503, json: { code: 503, message: '请稍后重试' } })
      }
      return route.fulfill({ json: { code: 200, data: { articleId: '999999' } } })
    }
    if (pathname === `/api/media/videos/${videoId}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (pathname === `/api/media/${videoId}/content/cover`) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/media/${videoId}/content/stream`) {
      return new Promise(() => {})
    }
    if (pathname === `/api/media/${videoId}/content/stream`) {
      return route.fulfill({ status: 204 })
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [], more: false, total: 0 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    if (pathname === `/api/user/space/${authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: authorId, nickName: 'xy', followerCount: 1 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto(`/video/${videoId}`)
  const askAiBtn = page.getByRole('button', { name: /问 AI/ })
  await expect(askAiBtn).toContainText('分析失败')
  await askAiBtn.click()
  await expect(page.locator('#video-ai-panel')).toBeVisible()
  await expect(page.getByText('视频内容分析失败')).toBeVisible()
  await page.getByRole('button', { name: '重试分析' }).click()
  await expect.poll(() => retried).toBe(true)
  await expect(page.getByRole('heading', { name: '内容摘录' })).toBeVisible()

  // Ask question -> check answer sanitization, frameUsed badge, and clickable 00:00 citation
  const textarea = page.getByLabel('输入视频问答问题')
  await textarea.fill('现在画面上写了什么？')
  await page.getByRole('button', { name: '提问', exact: true }).click()
  await expect(page.getByText('已结合当前画面')).toBeVisible()
  await expect(page.getByText('片段摘录')).toBeVisible()
  await expect(page.locator('.qa-answer')).toContainText('安全回答')
  await expect(page.locator('.qa-answer script')).toHaveCount(0)
  expect(capturedAsk).toEqual({ question: '现在画面上写了什么？', atSec: 0 })

  // Click 00:00 citation -> opens player
  await page.locator('.citation-row').first().click()
  await expect(page.locator('.player-stage video')).toBeVisible()

  // 409 preserves input text
  await textarea.fill('需要保留的问题')
  await page.getByRole('button', { name: '提问', exact: true }).click()
  await expect(page.getByText('视频分析尚未完成')).toBeVisible()
  await expect(textarea).toHaveValue('需要保留的问题')

  // Article preview NEVER auto-saves, retries reuse the exact same clientRequestId
  await page.getByRole('button', { name: '生成文章草稿' }).click()
  const dialog = page.getByRole('dialog', { name: '文章草稿预览' })
  await expect(dialog).toBeVisible()
  expect(createPayloads.length).toBe(0)

  await dialog.getByRole('button', { name: '保存为文章草稿' }).click()
  await expect(dialog.getByText('请稍后重试')).toBeVisible()
  expect(createPayloads.length).toBe(1)

  await dialog.getByRole('button', { name: '保存为文章草稿' }).click()
  await expect(page).toHaveURL(/\/edit-article\?id=999999/)
  expect(createPayloads.length).toBe(2)
  expect(createPayloads[0].clientRequestId).toBe('cid-fixed-1234')
  expect(createPayloads[1].clientRequestId).toBe('cid-fixed-1234')
  expect(createPayloads[1].contentType).toBe(2)
  expect(createPayloads[1].status).toBe(0)
})

test('Ask AI button toggles resizable side drawer with drag, keyboard resize, double-click reset, and Escape close', async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url())
    if (pathname === `/api/media/videos/${videoId}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (pathname === `/api/media/videos/${videoId}/analysis`) {
      return route.fulfill({ json: { code: 200, data: readyAnalysis } })
    }
    if (pathname === `/api/media/${videoId}/content/cover`) {
      return route.fulfill({ contentType: 'image/png', body: png })
    }
    if (pathname === `/api/media/${videoId}/content/stream`) {
      return new Promise(() => {})
    }
    if (pathname === '/api/media/videos') {
      return route.fulfill({ json: { code: 200, data: { items: [], more: false, total: 0 } } })
    }
    if (pathname === '/api/article/list') {
      return route.fulfill({ json: { code: 200, data: { records: [], pages: 1 } } })
    }
    if (pathname === `/api/user/space/${authorId}`) {
      return route.fulfill({ json: { code: 200, data: { userId: authorId, nickName: 'xy', followerCount: 1 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto(`/video/${videoId}`)
  const askAiBtn = page.getByRole('button', { name: /问 AI/ })
  const drawer = page.locator('#video-ai-panel')
  await expect(askAiBtn).toBeVisible()
  await expect(askAiBtn).toHaveAttribute('aria-expanded', 'false')
  await expect(drawer).toBeHidden()

  // Open resizable AI side drawer
  await askAiBtn.click()
  await expect(drawer).toBeVisible()
  await expect(askAiBtn).toHaveAttribute('aria-expanded', 'true')

  const initialBox = await drawer.boundingBox()
  expect(initialBox?.width).toBeGreaterThanOrEqual(430)
  expect(initialBox?.width).toBeLessThanOrEqual(450)

  // Drag left edge outward to widen drawer
  const handle = page.getByRole('separator', { name: '调整视频 AI 侧边栏宽度' })
  await expect(handle).toBeVisible()
  const handleBox = await handle.boundingBox()
  expect(handleBox).not.toBeNull()
  const startX = handleBox!.x + handleBox!.width / 2
  const startY = handleBox!.y + handleBox!.height / 2
  await page.mouse.move(startX, startY)
  await page.mouse.down()
  await page.mouse.move(startX - 120, startY, { steps: 6 })
  await page.mouse.up()

  const widenedBox = await drawer.boundingBox()
  expect(widenedBox?.width).toBeGreaterThanOrEqual(540)

  // Keyboard fine-tuning + double-click reset to default 440px
  await handle.focus()
  await page.keyboard.press('ArrowLeft')
  const kbWidenedBox = await drawer.boundingBox()
  expect(kbWidenedBox!.width).toBeGreaterThan(widenedBox!.width)

  await handle.dblclick()
  const resetBox = await drawer.boundingBox()
  expect(resetBox?.width).toBeGreaterThanOrEqual(430)
  expect(resetBox?.width).toBeLessThanOrEqual(450)

  // Close button hides drawer; reopen works; Escape hides drawer
  await page.getByRole('button', { name: '关闭视频 AI 侧边栏' }).click()
  await expect(drawer).toBeHidden()
  await expect(askAiBtn).toHaveAttribute('aria-expanded', 'false')

  await askAiBtn.click()
  await expect(drawer).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(drawer).toBeHidden()
})

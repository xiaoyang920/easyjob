import { expect, test, type Page } from '@playwright/test'
import { createHash } from 'node:crypto'

const VIDEO_ID = 'a'.repeat(32)
const SECOND_VIDEO_ID = 'b'.repeat(32)
const TS_2026 = Date.UTC(2026, 11, 27, 10, 30, 0)

async function loginAs(page: Page, userId = '7', nickName = '创作者') {
  await page.addInitScript(
    ({ uid, name }) => {
      localStorage.setItem('userId', uid)
      localStorage.setItem('nickName', name)
      localStorage.setItem(
        'token',
        'qa.' + btoa(JSON.stringify({ sub: uid, exp: Math.floor(Date.now() / 1000) + 3600 })) + '.test',
      )
    },
    { uid: userId, name: nickName },
  )
}

for (const interrupted of [false, true]) {
  test(`VideoSubmit uploads a single selected file across draft creation (${interrupted ? 'resume after 503' : 'uninterrupted'})`, async ({ page }) => {
    await loginAs(page)
    const chunk = 4 * 1024 * 1024
    const bytes = Buffer.alloc(chunk + 7, 65)
    const offsets: number[] = []
    let created = 0
    const item = {
      id: VIDEO_ID, name: 'multi.mp4', size: bytes.length, status: 'uploading',
      received: 0, hashes: [] as string[], kind: 'video', progress: 0,
    }
    await page.route('**/api/**', async route => {
      const req = route.request()
      const url = new URL(req.url())
      const ok = (data: unknown) => route.fulfill({ json: { code: 200, data } })
      if (url.pathname === '/api/media' && req.method() === 'POST') {
        created++
        return ok(item)
      }
      if (url.pathname === `/api/media/submissions/${VIDEO_ID}`) {
        return ok({ id: VIDEO_ID, editVersion: 0, state: 'new', publicationStatus: 'private',
          mediaStatus: item.status, fields: { title: '', topic: '', summary: '', tags: [] } })
      }
      if (url.pathname === `/api/media/${VIDEO_ID}`) return ok(item)
      if (url.pathname === `/api/media/${VIDEO_ID}/chunk`) {
        const offset = Number(url.searchParams.get('offset'))
        offsets.push(offset)
        if (interrupted && offsets.length === 2) return route.fulfill({ status: 503, json: { code: 503, message: '模拟中断' } })
        item.hashes.push(req.headers()['x-chunk-sha256'])
        item.received += req.postDataBuffer()!.length
        if (item.received === bytes.length) item.status = 'ready'
        return ok(item)
      }
      return ok([])
    })
    await page.goto('/submit-video')
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '选择视频文件' }).click()
    await (await chooser).setFiles({ name: item.name, mimeType: 'video/mp4', buffer: bytes })
    await expect.poll(() => offsets).toEqual([0, chunk])
    if (interrupted) await page.getByRole('button', { name: '继续上传', exact: true }).click({ timeout: 5000 })
    await expect(page.getByText('转码完成', { exact: true })).toBeVisible()
    expect(created).toBe(1)
    expect(offsets).toEqual(interrupted ? [0, chunk, chunk] : [0, chunk])
    expect(item.hashes).toEqual([bytes.subarray(0, chunk), bytes.subarray(chunk)].map(
      part => createHash('sha256').update(part).digest('hex'),
    ))
  })
}

test('VideoSubmit supports chunk upload, cover upload with editVersion=0 preserving local inputs, 409 conflict, draft+removed, and safe submission delete', async ({
  page,
}) => {
  await loginAs(page, '7', '视频作者')

  let editVersion = 0
  let state: 'new' | 'draft' | 'pending' | 'approved' | 'rejected' | 'withdrawn' = 'new'
  let publicationStatus: 'private' | 'pending' | 'published' | 'rejected' | 'removed' = 'private'
  let reviewReason: string | null = null
  let mediaStatus: 'uploading' | 'queued' | 'processing' | 'ready' | 'failed' = 'uploading'
  let kind: 'video' | 'audio' | null = null
  let savedFields = { title: '', topic: '', summary: '', tags: [] as string[] }
  let forceNextSaveConflict = false

  const coverEditVersions: string[] = []
  const deletedSubmissionUrls: string[] = []
  const deletedMediaUrls: string[] = []
  const uploadedChunkHashes: string[] = []

  const buildSubmission = () => ({
    id: VIDEO_ID,
    editVersion,
    state,
    publicationStatus,
    mediaStatus,
    kind,
    progress: mediaStatus === 'ready' ? 100 : 0,
    publishedAt: null,
    reviewReason,
    updatedAt: state === 'new' ? null : TS_2026,
    fields: savedFields,
  })

  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname

    if (path === '/api/media' && req.method() === 'GET') {
      return route.fulfill({ json: { code: 200, data: [] } })
    }
    if (path === '/api/media' && req.method() === 'POST') {
      const body = req.postDataJSON()
      mediaStatus = 'uploading'
      kind = null
      return route.fulfill({
        json: {
          code: 200,
          data: {
            id: VIDEO_ID,
            name: body.name,
            size: body.size,
            received: 0,
            status: 'uploading',
            kind: null,
            progress: 0,
            hls: false,
            retryAt: 0,
            created: TS_2026,
          },
        },
      })
    }
    if (path === `/api/media/${VIDEO_ID}/chunk` && req.method() === 'PUT') {
      uploadedChunkHashes.push(req.headers()['x-chunk-sha256'] || '')
      mediaStatus = 'ready'
      kind = 'video'
      return route.fulfill({
        json: {
          code: 200,
          data: {
            id: VIDEO_ID,
            name: 'demo.mp4',
            size: 5,
            received: 5,
            status: 'ready',
            kind: 'video',
            progress: 100,
            duration: 95,
            hls: true,
            retryAt: 0,
            created: TS_2026,
          },
        },
      })
    }
    if (path === `/api/media/${VIDEO_ID}` && req.method() === 'GET') {
      return route.fulfill({
        json: {
          code: 200,
          data: {
            id: VIDEO_ID,
            name: 'demo.mp4',
            size: 5,
            received: mediaStatus === 'ready' ? 5 : 0,
            status: mediaStatus,
            kind,
            progress: mediaStatus === 'ready' ? 100 : 0,
            duration: mediaStatus === 'ready' ? 95 : null,
            hls: mediaStatus === 'ready',
            retryAt: 0,
            created: TS_2026,
            hashes: [],
          },
        },
      })
    }
    if (path === `/api/media/${VIDEO_ID}` && req.method() === 'DELETE') {
      deletedMediaUrls.push(path)
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (path === `/api/media/${VIDEO_ID}/play` && req.method() === 'POST') {
      return route.fulfill({ json: { code: 200, data: { expiresIn: 1800 } } })
    }
    if (path === `/api/media/${VIDEO_ID}/content/cover`) {
      return route.fulfill({ status: 200, contentType: 'image/png', body: Buffer.from([137, 80, 78, 71]) })
    }
    if (path === `/api/media/${VIDEO_ID}/cover` && req.method() === 'PUT') {
      coverEditVersions.push(url.searchParams.get('editVersion') ?? '')
      expect(req.headers()['content-type']).toBe('image/png')
      editVersion++
      return route.fulfill({ json: { code: 200, data: buildSubmission() } })
    }
    if (path === `/api/media/submissions/${VIDEO_ID}` && req.method() === 'GET') {
      return route.fulfill({ json: { code: 200, data: buildSubmission() } })
    }
    if (path === `/api/media/submissions/${VIDEO_ID}` && req.method() === 'PUT') {
      if (forceNextSaveConflict) {
        forceNextSaveConflict = false
        editVersion = 5
        state = 'draft'
        publicationStatus = 'removed'
        reviewReason = '封面含违规广告，请替换后重投'
        return route.fulfill({
          status: 409,
          json: { code: 409, message: '稿件已被管理员更新，请核对最新状态' },
        })
      }
      expect(url.searchParams.get('editVersion')).toBe(String(editVersion))
      savedFields = req.postDataJSON()
      editVersion++
      state = 'draft'
      return route.fulfill({ json: { code: 200, data: buildSubmission() } })
    }
    if (path === `/api/media/submissions/${VIDEO_ID}/submit` && req.method() === 'POST') {
      expect(url.searchParams.get('editVersion')).toBe(String(editVersion))
      editVersion++
      state = 'pending'
      publicationStatus = 'pending'
      return route.fulfill({ json: { code: 200, data: buildSubmission() } })
    }
    if (path === `/api/media/submissions/${VIDEO_ID}/withdraw` && req.method() === 'POST') {
      expect(url.searchParams.get('editVersion')).toBe(String(editVersion))
      editVersion++
      state = 'withdrawn'
      publicationStatus = 'private'
      return route.fulfill({ json: { code: 200, data: buildSubmission() } })
    }
    if (path === `/api/media/submissions/${VIDEO_ID}` && req.method() === 'DELETE') {
      deletedSubmissionUrls.push(url.pathname + url.search)
      expect(url.searchParams.get('editVersion')).toBe(String(editVersion))
      editVersion++
      state = 'new'
      publicationStatus = 'private'
      savedFields = { title: '', topic: '', summary: '', tags: [] }
      return route.fulfill({ json: { code: 200, data: buildSubmission() } })
    }
    if (path.endsWith('/agent/run-overview')) return route.fulfill({ json: { code: 200, data: { items: [] } } })
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto('/submit-video')
  const videoBytes = Buffer.from('hello')
  const expectedSha = createHash('sha256').update(videoBytes).digest('hex')

  // Upload new video
  const chooserPromise = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '选择视频文件' }).click()
  await (await chooserPromise).setFiles({ name: 'demo.mp4', mimeType: 'video/mp4', buffer: videoBytes })

  await expect(page).toHaveURL(new RegExp(`/submit-video/${VIDEO_ID}$`))
  await expect.poll(() => uploadedChunkHashes[0]).toBe(expectedSha)
  await expect(page.getByText('转码完成', { exact: true })).toBeVisible()

  // Enter unsaved local input BEFORE changing cover
  const titleInput = page.getByPlaceholder(/填写视频标题/)
  await titleInput.fill('我的未保存标题')
  await page.getByRole('radio', { name: '教程', exact: true }).click()

  // Upload PNG cover with initial editVersion=0 -> must preserve unsaved local title!
  const coverChooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '上传封面' }).click()
  await (await coverChooser).setFiles({
    name: 'thumb.png',
    mimeType: 'image/png',
    buffer: Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
  })
  await expect.poll(() => coverEditVersions).toEqual(['0'])
  await expect(page.getByText('编辑版本 v1')).toBeVisible()
  await expect(titleInput).toHaveValue('我的未保存标题')

  // Trigger 409 conflict on save -> preserves local input AND displays draft+removed removal reason!
  forceNextSaveConflict = true
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect(page.getByText('稿件版本已变更（当前已同步至 v5）')).toBeVisible()
  await expect(page.getByText('已下架', { exact: true })).toBeVisible()
  await expect(page.getByText('下架原因', { exact: true })).toBeVisible()
  await expect(page.getByText('封面含违规广告，请替换后重投')).toBeVisible()
  await expect(titleInput).toHaveValue('我的未保存标题')

  // Re-save with synced editVersion=5, then submit for review (v6 -> v7)
  await page.getByRole('button', { name: '保存草稿' }).click()
  await expect(page.getByText('编辑版本 v6')).toBeVisible()

  await page.getByRole('button', { name: '提交审核' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确认送审' }).click()
  await expect(page.getByText('编辑版本 v7')).toBeVisible()
  await expect(page.getByText('审核中', { exact: true })).toBeVisible()

  // Withdraw -> then Delete submission (MUST call DELETE /media/submissions/{id}?editVersion=N, NEVER DELETE /media/{id})
  await page.getByRole('button', { name: '撤回审核' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确认撤回' }).click()
  await expect(page.getByText('编辑版本 v8')).toBeVisible()

  await page.getByRole('button', { name: '删除稿件' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '删除稿件' }).click()
  await expect.poll(() => deletedSubmissionUrls).toEqual([`/api/media/submissions/${VIDEO_ID}?editVersion=8`])
  expect(deletedMediaUrls).toEqual([])
})

test('DraftBox uses unified /api/creations, shows draft+removed reason, ms timestamps, and safe video delete', async ({
  page,
}) => {
  await loginAs(page, '7', '全栈作者')

  const creationQueries: string[] = []
  const publishedArticleBodies: any[] = []
  const deletedSubmissionUrls: string[] = []
  const deletedMediaUrls: string[] = []
  const playAuthCalls: string[] = []

  let items = [
    {
      type: 'video',
      id: VIDEO_ID,
      authorId: '7',
      authorName: '全栈作者',
      title: '被下架但保留修改草稿的视频',
      summary: '继续修改中的草稿简介',
      state: 0,
      editVersion: 4,
      reviewVersion: 2,
      mediaStatus: 'ready',
      publicationStatus: 'removed',
      hasPublishedVersion: 0,
      reviewReason: '音画不同步，请修复后重投',
      updatedAt: TS_2026,
    },
    {
      type: 'article',
      id: '987654321012345678',
      revisionId: '42',
      authorId: '7',
      authorName: '全栈作者',
      title: '分布式事务笔记',
      summary: '文章摘要内容',
      state: 0,
      editVersion: 3,
      hasPublishedVersion: 0,
      updatedAt: TS_2026,
    },
  ]

  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname

    if (path === '/api/creations') {
      creationQueries.push(url.search)
      const type = url.searchParams.get('type') || 'all'
      const st = url.searchParams.get('state')
      const filtered = items.filter(
        (i) => (type === 'all' || i.type === type) && (st === null || String(i.state) === st),
      )
      return route.fulfill({
        json: {
          code: 200,
          data: {
            records: filtered,
            total: filtered.length,
            current: 1,
            size: 20,
            pages: 1,
            hasNext: false,
            hasPrevious: false,
          },
        },
      })
    }
    if (path === `/api/media/${VIDEO_ID}/play`) {
      playAuthCalls.push(path)
      return route.fulfill({ json: { code: 200, data: { expiresIn: 1800 } } })
    }
    if (path === `/api/media/${VIDEO_ID}/content/cover`) {
      return route.fulfill({ status: 200, contentType: 'image/png', body: Buffer.from([137, 80, 78, 71]) })
    }
    if (path === `/api/media/submissions/${VIDEO_ID}` && req.method() === 'DELETE') {
      deletedSubmissionUrls.push(url.pathname + url.search)
      items = items.filter((i) => i.id !== VIDEO_ID)
      return route.fulfill({ json: { code: 200, data: { id: VIDEO_ID, state: 'new', editVersion: 5 } } })
    }
    if (path === `/api/media/${VIDEO_ID}` && req.method() === 'DELETE') {
      deletedMediaUrls.push(path)
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (path === '/api/article/987654321012345678/publish' && req.method() === 'POST') {
      publishedArticleBodies.push(req.postDataJSON())
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (path.endsWith('/agent/run-overview')) return route.fulfill({ json: { code: 200, data: { items: [] } } })
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto('/draft-box')

  // Verify unified list renders both video (with draft + removed + removal reason + 2026 timestamp) and article
  const videoCard = page.locator('.draft-card.type-video')
  await expect(videoCard).toBeVisible()
  await expect(videoCard).toContainText('草稿')
  await expect(videoCard).toContainText('已下架')
  await expect(videoCard).toContainText('转码完成')
  await expect(videoCard).toContainText('下架原因')
  await expect(videoCard).toContainText('音画不同步，请修复后重投')
  await expect(videoCard).toContainText('2026-')
  await expect.poll(() => playAuthCalls.length).toBeGreaterThanOrEqual(1)

  // Article publish passes mapped expectedRevisionId & expectedLockVersion
  const articleCard = page.locator('.draft-card.type-article')
  await articleCard.getByRole('button', { name: '提交审核' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '提交审核' }).click()
  await expect.poll(() => publishedArticleBodies).toEqual([
    { expectedRevisionId: '42', expectedLockVersion: 3 },
  ])

  // Switch filter to video + draft
  await page.getByRole('group', { name: '按内容类型筛选' }).getByRole('button', { name: '视频' }).click()
  await page.getByRole('group', { name: '按审核状态筛选' }).getByRole('button', { name: '草稿' }).click()
  await expect.poll(() => creationQueries.some((q) => q.includes('type=video') && q.includes('state=0'))).toBe(true)

  // Delete video draft -> calls DELETE /media/submissions/{id}?editVersion=4, NEVER DELETE /media/{id}
  await videoCard.getByRole('button', { name: '删除稿件' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '删除稿件' }).click()
  await expect.poll(() => deletedSubmissionUrls).toEqual([`/api/media/submissions/${VIDEO_ID}?editVersion=4`])
  expect(deletedMediaUrls).toEqual([])
})

test('Admin role 2 uses /api/admin/creations, previews video with reviewVersion, never auto-replays on 409, and allows self-review', async ({
  page,
}) => {
  await loginAs(page, '100', '超级管理员')

  let currentReviewVersion = 1
  let forceConflictOnce = true
  const decisionPayloads: any[] = []
  const playPreviewQueries: string[] = []

  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname

    if (path === '/api/admin/me') {
      return route.fulfill({
        json: { code: 200, data: { userId: '100', nickName: '超级管理员', role: 2, permissions: ['overview.read', 'reviews.read'] } },
      })
    }
    if (path === '/api/admin/overview') return route.fulfill({ json: { code: 200, data: {} } })
    if (path === '/api/admin/creations') {
      const state = Number(url.searchParams.get('state') || 1)
      const records =
        state === 1
          ? [
              {
                type: 'video',
                id: VIDEO_ID,
                authorId: '200',
                authorName: '外部作者',
                title: '待审教程视频',
                state: 1,
                editVersion: null,
                reviewVersion: currentReviewVersion,
                publicationStatus: 'pending',
                hasPublishedVersion: 0,
                submittedAt: TS_2026,
                updatedAt: TS_2026,
              },
              {
                type: 'video',
                id: SECOND_VIDEO_ID,
                authorId: '100',
                authorName: '超级管理员',
                title: '管理员自己的视频',
                state: 1,
                editVersion: null,
                reviewVersion: 1,
                publicationStatus: 'pending',
                hasPublishedVersion: 0,
                submittedAt: TS_2026,
                updatedAt: TS_2026,
              },
            ]
          : state === 4
            ? [
                {
                  type: 'video',
                  id: VIDEO_ID,
                  authorId: '200',
                  authorName: '外部作者',
                  title: '作者已撤回视频',
                  summary: '撤回摘要',
                  state: 4,
                  editVersion: null,
                  publicationStatus: 'private',
                  hasPublishedVersion: 0,
                  updatedAt: TS_2026,
                },
              ]
            : []
      return route.fulfill({
        json: { code: 200, data: { records, total: records.length, current: 1, size: 20, pages: 1 } },
      })
    }
    if (path === `/api/media/admin/reviews/${VIDEO_ID}` && req.method() === 'GET') {
      return route.fulfill({
        json: {
          code: 200,
          data: {
            id: VIDEO_ID,
            authorId: '200',
            title: currentReviewVersion === 1 ? '待审教程视频 v1' : '待审教程视频 v2（作者重提）',
            topic: '教程',
            summary: '视频简介',
            tags: ['Java'],
            duration: 120,
            hls: false,
            reviewStatus: 'pending',
            publicationStatus: 'pending',
            reviewVersion: currentReviewVersion,
            submittedAt: TS_2026,
          },
        },
      })
    }
    if (path === `/api/media/admin/reviews/${SECOND_VIDEO_ID}` && req.method() === 'GET') {
      return route.fulfill({
        json: {
          code: 200,
          data: {
            id: SECOND_VIDEO_ID,
            authorId: '100',
            title: '管理员自己的视频',
            topic: '教程',
            summary: '自审测试',
            duration: 60,
            hls: false,
            reviewStatus: 'pending',
            publicationStatus: 'pending',
            reviewVersion: 1,
            submittedAt: TS_2026,
          },
        },
      })
    }
    if (path.endsWith('/play') && req.method() === 'POST') {
      playPreviewQueries.push(url.pathname + url.search)
      return route.fulfill({ json: { code: 200, data: { expiresIn: 1800 } } })
    }
    if (path.includes('/content/')) {
      return route.fulfill({ status: 204 })
    }
    if (path === `/api/media/admin/reviews/${SECOND_VIDEO_ID}` && req.method() === 'POST') {
      decisionPayloads.push(req.postDataJSON())
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (path === `/api/media/admin/reviews/${VIDEO_ID}` && req.method() === 'POST') {
      const body = req.postDataJSON()
      decisionPayloads.push(body)
      if (forceConflictOnce) {
        forceConflictOnce = false
        currentReviewVersion = 2
        return route.fulfill({ status: 409, json: { code: 409, message: '送审版本已更新' } })
      }
      return route.fulfill({ json: { code: 200, data: true } })
    }
    if (path.endsWith('/agent/run-overview')) return route.fulfill({ json: { code: 200, data: { items: [] } } })
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto('/admin?section=reviews')
  await expect(page.getByRole('heading', { name: '内容审核' })).toBeVisible()
  await expect(page.getByText('待审教程视频')).toBeVisible()

  // Open first video -> authorizes preview with version=1
  await page.locator('tbody tr').first().getByRole('button', { name: '查看并审核' }).click()
  const dialog = page.getByRole('dialog', { name: '视频投稿审核' })
  await expect(dialog).toContainText('待审教程视频 v1')
  await expect.poll(() => playPreviewQueries).toContain(`/api/media/admin/reviews/${VIDEO_ID}/play?version=1`)

  // Submit approve -> receives 409 -> MUST NOT auto-replay, reloads v2 and re-authorizes play?version=2!
  await dialog.getByRole('button', { name: '通过审核' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
  await expect(dialog).toContainText('系统不会自动重放旧决定')
  await expect(dialog).toContainText('待审教程视频 v2（作者重提）')
  await expect.poll(() => playPreviewQueries).toContain(`/api/media/admin/reviews/${VIDEO_ID}/play?version=2`)
  expect(decisionPayloads).toEqual([{ version: 1, action: 'approve', reason: '' }])

  // Now reviewer manually rejects v2 with reason
  await dialog.locator('textarea').fill('请补充素材来源')
  await dialog.getByRole('button', { name: '驳回投稿' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
  await expect.poll(() => decisionPayloads.length).toBe(2)
  expect(decisionPayloads[1]).toEqual({ version: 2, action: 'reject', reason: '请补充素材来源' })
  await expect(dialog).toBeHidden()

  // The same confirmation and version checks apply to the administrator's own video.
  await page.locator('tbody tr').nth(1).getByRole('button', { name: '查看并审核' }).click()
  await expect(dialog).toContainText('管理员自己的视频')
  await expect(dialog.locator('textarea')).toBeEnabled()
  await expect(dialog.getByRole('button', { name: '驳回投稿' })).toBeEnabled()
  await dialog.getByRole('button', { name: '通过审核' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '确定' }).click()
  await expect(dialog).toBeHidden()
  expect(decisionPayloads[2]).toEqual({ version: 1, action: 'approve', reason: '' })
})

test('Non-role-2 reviewer keeps using /api/admin/reviews article-only panel', async ({ page }) => {
  await loginAs(page, '88', '文章审核员')
  let calledArticleQueue = false
  let calledUnifiedQueue = false

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname === '/api/admin/me') {
      return route.fulfill({
        json: { code: 200, data: { userId: '88', nickName: '文章审核员', role: 3, permissions: ['overview.read', 'reviews.read'] } },
      })
    }
    if (url.pathname === '/api/admin/overview') return route.fulfill({ json: { code: 200, data: {} } })
    if (url.pathname === '/api/admin/reviews') {
      calledArticleQueue = true
      return route.fulfill({ json: { code: 200, data: { records: [], total: 0, pages: 0 } } })
    }
    if (url.pathname === '/api/admin/creations') {
      calledUnifiedQueue = true
      return route.fulfill({ json: { code: 200, data: { records: [], total: 0, pages: 0 } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  await page.goto('/admin?section=reviews')
  await expect(page.getByRole('heading', { name: '文章审核' })).toBeVisible()
  await expect.poll(() => calledArticleQueue).toBe(true)
  expect(calledUnifiedQueue).toBe(false)
})

test('Public discovery aligns recommend, relatedTo, relevance+total, and UserSpace video tab', async ({ page }) => {
  const seenVideoQueries: URLSearchParams[] = []
  const sampleVideo = {
    id: VIDEO_ID,
    authorId: '4017042934638028549',
    title: 'Go 并发原理解析',
    topic: '后端',
    summary: '深入讲 channel',
    tags: ['Go', '并发'],
    publishedAt: TS_2026,
    duration: 185,
    views: 42,
    hls: true,
    coverUrl: '/api/media/cover',
    playbackUrl: '/api/media/master.m3u8',
    streamUrl: '/api/media/stream',
  }

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname
    if (path === '/api/media/videos') {
      seenVideoQueries.push(url.searchParams)
      return route.fulfill({
        json: { code: 200, data: { items: [sampleVideo], more: false, total: 12, source: 'elasticsearch' } },
      })
    }
    if (path === `/api/media/videos/${VIDEO_ID}`) {
      return route.fulfill({ json: { code: 200, data: sampleVideo } })
    }
    if (path === '/api/user/space/4017042934638028549') {
      return route.fulfill({
        json: { code: 200, data: { userId: '4017042934638028549', nickName: '后端UP主', articleCount: 2, followerCount: 5, followingCount: 3 } },
      })
    }
    if (path.startsWith('/api/article/user/')) {
      return route.fulfill({ json: { code: 200, data: { records: [], total: 0, pages: 0 } } })
    }
    if (path === '/api/user/space/names') {
      return route.fulfill({ json: { code: 200, data: { '4017042934638028549': '后端UP主' } } })
    }
    return route.fulfill({ json: { code: 200, data: [] } })
  })

  // 1. VideoWatch renders tags and requests relatedTo without sort=popular
  await page.goto(`/video/${VIDEO_ID}`)
  await expect(page.getByText('#Go')).toBeVisible()
  await expect(page.getByText('#并发')).toBeVisible()
  await expect.poll(() =>
    seenVideoQueries.some((q) => q.get('relatedTo') === VIDEO_ID && !q.get('sort')),
  ).toBe(true)

  // 2. SearchResult video tab defaults to sort=relevance and displays total
  await page.goto('/search?keyword=Go&type=video')
  await expect(page.getByText('共找到 12 个视频')).toBeVisible()
  await expect.poll(() =>
    seenVideoQueries.some((q) => q.get('q') === 'Go' && q.get('sort') === 'relevance'),
  ).toBe(true)

  // 3. UserSpace shows public 视频 tab with total badge and authorId query
  await page.goto('/user-space/4017042934638028549')
  const videoTab = page.locator('.tab-item', { hasText: '视频' })
  await expect(videoTab).toContainText('12')
  await videoTab.click()
  await expect(page.locator('.video-space-grid .bili-video-item')).toHaveCount(1)
  await expect.poll(() =>
    seenVideoQueries.some((q) => q.get('authorId') === '4017042934638028549'),
  ).toBe(true)
})

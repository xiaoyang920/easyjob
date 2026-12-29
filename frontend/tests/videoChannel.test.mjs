import test from 'node:test'
import assert from 'node:assert/strict'
import {
  analysisModeLabel,
  analysisSummaryTitle,
  askModeLabel,
  BANDWIDTH_STORAGE_KEY,
  coverContentUrl,
  createSerialQueue,
  creationRecordKey,
  dateLabel,
  dateTimeLabel,
  DEFAULT_INITIAL_BANDWIDTH_BPS,
  extractApiError,
  isVideoFilename,
  normalizeVideoTags,
  parseSeekSec,
  publicationStatusLabel,
  readInitialBandwidthEstimate,
  reviewReasonLabel,
  runtime,
  saveBandwidthEstimate,
  segmentKindLabel,
} from '../src/utils/videoChannel.ts'

test('timestamps are formatted directly as Unix milliseconds and empty/zero values return empty', () => {
  const ms = Date.UTC(2026, 11, 27, 12, 30, 0)
  assert.match(dateLabel(ms), /2026/)
  assert.match(dateTimeLabel(ms), /^2026-\d{2}-\d{2} \d{2}:\d{2}$/)
  assert.equal(dateLabel(null), '')
  assert.equal(dateLabel(undefined), '')
  assert.equal(dateLabel(0), '')
  assert.equal(dateTimeLabel(null), '')
  assert.equal(dateTimeLabel(0), '')
})

test('runtime formats seconds cleanly', () => {
  assert.equal(runtime(0), '00:00')
  assert.equal(runtime(62), '01:02')
  assert.equal(runtime(3665), '01:01:05')
})

test('publicationStatusLabel and reviewReasonLabel distinguish removed vs historical rejected', () => {
  assert.equal(publicationStatusLabel('private'), '未公开')
  assert.equal(publicationStatusLabel('pending'), '审核中')
  assert.equal(publicationStatusLabel('published'), '公开中')
  assert.equal(publicationStatusLabel('rejected'), '审核未通过或已下架')
  assert.equal(publicationStatusLabel('removed'), '已下架')

  assert.equal(reviewReasonLabel('removed'), '下架原因')
  assert.equal(reviewReasonLabel('rejected'), '驳回 / 下架原因')
  assert.equal(reviewReasonLabel('private'), '审核意见')
})

test('creationRecordKey builds stable unique keys for mixed creation records', () => {
  assert.equal(creationRecordKey({ type: 'video', id: 'a'.repeat(32) }), `video:${'a'.repeat(32)}:`)
  assert.equal(
    creationRecordKey({ type: 'article', id: '987654321012345678', revisionId: '42' }),
    'article:987654321012345678:42',
  )
})

test('normalizeVideoTags trims, deduplicates case-insensitively, truncates to 20 chars, and caps at 5', () => {
  const tags = normalizeVideoTags([
    '  Java  ',
    '',
    'java',
    'SpringBoot',
    'Vue3',
    'MySQL',
    'Redis',
    'Overflow',
    'a'.repeat(25),
  ])
  assert.deepEqual(tags, ['Java', 'SpringBoot', 'Vue3', 'MySQL', 'Redis'])

  const longTags = normalizeVideoTags(['x'.repeat(25)])
  assert.deepEqual(longTags, ['x'.repeat(20)])
})

test('createSerialQueue executes async tasks strictly in FIFO order even after rejections', async () => {
  const enqueue = createSerialQueue()
  const order = []
  const t1 = enqueue(async () => {
    order.push('start-1')
    await new Promise((r) => setTimeout(r, 25))
    order.push('end-1')
    return 1
  })
  const t2 = enqueue(async () => {
    order.push('start-2')
    throw new Error('boom')
  })
  const t3 = enqueue(async () => {
    order.push('start-3')
    return 3
  })

  assert.equal(await t1, 1)
  await assert.rejects(t2, /boom/)
  assert.equal(await t3, 3)
  assert.deepEqual(order, ['start-1', 'end-1', 'start-2', 'start-3'])
})

test('extractApiError preserves HTTP status, business code, and message across interceptor shapes', () => {
  const httpConflict = Object.assign(new Error('版本号已过期'), {
    status: 409,
    businessCode: 40901,
    code: 409,
  })
  assert.deepEqual(extractApiError(httpConflict), {
    status: 409,
    code: 40901,
    message: '版本号已过期',
  })

  const bizError = Object.assign(new Error('审核原因不能为空'), { code: 422 })
  assert.deepEqual(extractApiError(bizError), {
    status: 422,
    code: 422,
    message: '审核原因不能为空',
  })

  const axiosLike = {
    response: { status: 409, data: { code: 409, message: '版本冲突' } },
  }
  assert.deepEqual(extractApiError(axiosLike), {
    status: 409,
    code: 409,
    message: '版本冲突',
  })
})

test('coverContentUrl appends editVersion query param cleanly including 0 and detects video filenames', () => {
  assert.equal(coverContentUrl('abc', 0), '/api/media/abc/content/cover?v=0')
  assert.equal(coverContentUrl('abc', 3), '/api/media/abc/content/cover?v=3')
  assert.equal(coverContentUrl('abc'), '/api/media/abc/content/cover')
  assert.equal(isVideoFilename('lesson.mp4'), true)
  assert.equal(isVideoFilename('CLIP.MOV'), true)
  assert.equal(isVideoFilename('podcast.mp3'), false)
})

test('ABR initial bandwidth estimate prefers saved throughput, then connection downlink, then broadband default, with bounds', () => {
  const store = new Map()
  const storage = {
    getItem: (k) => store.get(k) ?? null,
    setItem: (k, v) => store.set(k, v),
  }

  // 1. Default when nothing stored and no Network Information API
  assert.equal(readInitialBandwidthEstimate(storage, null), DEFAULT_INITIAL_BANDWIDTH_BPS)

  // 2. Uses navigator.connection.downlink with 0.75 safety factor when no history exists
  assert.equal(readInitialBandwidthEstimate(storage, { downlink: 10 }), 7_500_000)

  // 3. Saved real measured throughput takes priority over downlink and clamps extremes
  saveBandwidthEstimate(4_200_000, storage)
  assert.equal(store.get(BANDWIDTH_STORAGE_KEY), '4200000')
  assert.equal(readInitialBandwidthEstimate(storage, { downlink: 1 }), 4_200_000)

  saveBandwidthEstimate(10_000, storage)
  assert.equal(readInitialBandwidthEstimate(storage, null), 250_000)

  saveBandwidthEstimate(999_000_000, storage)
  assert.equal(readInitialBandwidthEstimate(storage, null), 50_000_000)
})

test('parseSeekSec treats 0 as valid and rejects empty or negative values', () => {
  assert.equal(parseSeekSec(0), 0)
  assert.equal(parseSeekSec('0'), 0)
  assert.equal(parseSeekSec('7.5'), 7.5)
  assert.equal(parseSeekSec(['12.25']), 12.25)
  assert.equal(parseSeekSec(''), null)
  assert.equal(parseSeekSec(null), null)
  assert.equal(parseSeekSec(undefined), null)
  assert.equal(parseSeekSec('-1'), null)
  assert.equal(parseSeekSec('abc'), null)
})

test('video AI label helpers match backend contract terminology', () => {
  assert.equal(analysisModeLabel('asr'), '语音转写')
  assert.equal(analysisModeLabel('ocr'), '画面文字')
  assert.equal(analysisModeLabel('vision'), '视觉描述')

  assert.equal(analysisSummaryTitle('extract'), '内容摘录')
  assert.equal(analysisSummaryTitle('model'), 'AI 摘要')
  assert.equal(analysisSummaryTitle('empty'), '内容概览')

  assert.equal(askModeLabel('model'), '生成回答')
  assert.equal(askModeLabel('extract'), '片段摘录')
  assert.equal(askModeLabel('empty'), '证据不足')

  assert.equal(segmentKindLabel('speech'), '语音')
  assert.equal(segmentKindLabel('frame'), '画面')
  assert.equal(segmentKindLabel('mixed'), '语音+画面')
})

import assert from 'node:assert/strict'
import test from 'node:test'
import {
  formatFeedDate,
  mapUnifiedFeedItems,
  mergeFeedbackPreferences,
  mergeUnifiedFeedEntries,
} from '../src/utils/unifiedFeed.ts'

test('mapUnifiedFeedItems preserves backend order, string IDs, outer reason, and deduplicates by kind+id', () => {
  const entries = mapUnifiedFeedItems([
    {
      kind: 'video',
      id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
      reason: '与你近期阅读、观看或互动相关',
      item: {
        id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
        authorId: '9007199254740993',
        authorName: '视频作者',
        title: 'Redis 缓存',
        topic: '后端',
        summary: '视频简介',
        tags: ['Redis'],
        duration: 36,
        views: 10,
        hls: true,
        publishedAt: 1767225600000,
        coverUrl: '/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/content/cover',
        streamUrl: '/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/content/stream',
        playbackUrl: '/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/content/master.m3u8',
      },
    },
    {
      kind: 'article',
      id: '9007199254740995',
      reason: '近期发布',
      item: {
        articleId: '9007199254740995',
        userId: '9007199254740999',
        title: '缓存设计',
        authorName: '文章作者',
        publishedAt: 1767225600000,
        viewCount: 13,
        readableNow: true,
      },
    },
    // Duplicate video should be ignored
    {
      kind: 'video',
      id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
      reason: '重复项',
      item: {
        id: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
        authorId: '9007199254740993',
        title: 'Redis 缓存重复',
        topic: '后端',
        summary: '',
        duration: 36,
        views: 10,
        hls: true,
        publishedAt: 1767225600000,
        coverUrl: '/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/content/cover',
        streamUrl: '/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/content/stream',
        playbackUrl: '/api/media/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa/content/master.m3u8',
      },
    },
  ])

  assert.equal(entries.length, 2)
  assert.equal(entries[0].kind, 'video')
  assert.equal(entries[0].key, 'v:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa')
  assert.equal(entries[0].recommendationReason, '与你近期阅读、观看或互动相关')
  assert.equal(entries[0].video.authorId, '9007199254740993')
  assert.equal(entries[1].kind, 'article')
  assert.equal(entries[1].key, 'a:9007199254740995')
  assert.equal(entries[1].article.articleId, '9007199254740995')
  assert.equal(entries[1].article.recommendationReason, '近期发布')
  assert.equal(formatFeedDate(entries[1].article.publishedAt), new Date(1767225600000).toLocaleDateString('zh-CN'))
})

test('mergeUnifiedFeedEntries appends unique entries while preserving existing order', () => {
  const first = mapUnifiedFeedItems([
    {
      kind: 'article',
      id: '101',
      reason: '近期发布',
      item: { articleId: '101', title: 'A1', publishedAt: 1767225600000 },
    },
  ])
  const second = mapUnifiedFeedItems([
    {
      kind: 'article',
      id: '101',
      reason: '重复',
      item: { articleId: '101', title: 'A1-dup', publishedAt: 1767225600000 },
    },
    {
      kind: 'article',
      id: '102',
      reason: '热门推荐',
      item: { articleId: '102', title: 'A2', publishedAt: 1767225600000 },
    },
  ])

  const merged = mergeUnifiedFeedEntries(first, second)
  assert.deepEqual(
    merged.map((e) => e.key),
    ['a:101', 'a:102'],
  )
})

test('mergeFeedbackPreferences merges article and video records sorted by createdAt descending', () => {
  const merged = mergeFeedbackPreferences(
    [
      { articleId: '101', kind: 'not_interested', title: '旧文章', authorName: '甲', createdAt: 1000 },
      { articleId: '102', kind: 'hide_author', title: '新文章', authorName: '乙', createdAt: 3000 },
    ],
    [
      { id: 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', kind: 'not_interested', title: null, authorId: '42', createdAt: 2000 },
      { id: 'cccccccccccccccccccccccccccccccc', kind: 'hide_author', title: '最新视频', authorId: '43', createdAt: 4000 },
    ],
  )

  assert.deepEqual(
    merged.map((row) => [row.type, row.id, row.kind]),
    [
      ['video', 'cccccccccccccccccccccccccccccccc', 'hide_author'],
      ['article', '102', 'hide_author'],
      ['video', 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb', 'not_interested'],
      ['article', '101', 'not_interested'],
    ],
  )
})

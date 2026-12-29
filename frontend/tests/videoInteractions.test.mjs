import test from 'node:test'
import assert from 'node:assert/strict'
import {
  clampDanmakuAtMs,
  danmakuWindowStart,
  mergeDanmakuList,
  normalizeDanmakuColor,
  sanitizeDanmakuText,
  videoWsUrl,
} from '../src/utils/videoInteractions.ts'
import { notificationPath } from '../src/utils/notificationTarget.ts'

test('normalizeDanmakuColor accepts 6-digit hex and falls back to white', () => {
  assert.equal(normalizeDanmakuColor('#aabbcc'), '#AABBCC')
  assert.equal(normalizeDanmakuColor('#00AEEC'), '#00AEEC')
  assert.equal(normalizeDanmakuColor('red'), '#FFFFFF')
  assert.equal(normalizeDanmakuColor('#fff'), '#FFFFFF')
  assert.equal(normalizeDanmakuColor(null), '#FFFFFF')
})

test('sanitizeDanmakuText strips line breaks and trims whitespace', () => {
  assert.equal(sanitizeDanmakuText('  这一步\n很清楚\r\n '), '这一步 很清楚')
})

test('clampDanmakuAtMs stays strictly below video duration in milliseconds', () => {
  assert.equal(clampDanmakuAtMs(0, 15), 0)
  assert.equal(clampDanmakuAtMs(7.5, 15), 7500)
  assert.equal(clampDanmakuAtMs(15, 15), 14999)
  assert.equal(clampDanmakuAtMs(20, 14.959), 14958)
  assert.equal(clampDanmakuAtMs(1, 0), null)
})

test('danmakuWindowStart aligns to 60s windows and videoWsUrl matches protocol without token', () => {
  assert.equal(danmakuWindowStart(0), 0)
  assert.equal(danmakuWindowStart(59999), 0)
  assert.equal(danmakuWindowStart(60000), 60000)
  assert.equal(danmakuWindowStart(125000), 120000)

  const id = 'a'.repeat(32)
  assert.equal(videoWsUrl(id, { protocol: 'http:', host: 'localhost:8088' }), `ws://localhost:8088/ws/video/${id}`)
  assert.equal(videoWsUrl(id, { protocol: 'https:', host: 'easyjob.dev' }), `wss://easyjob.dev/ws/video/${id}`)
})

test('mergeDanmakuList deduplicates by ID, preserves sticky removals, and sorts by atMs', () => {
  const removed = new Set(['2'])
  const existing = [
    { id: '1', userId: '8', text: 'later', atMs: 12000, color: '#ffffff' },
    { id: '2', userId: '9', text: 'should drop', atMs: 5000, color: '#ffffff' },
  ]
  const incoming = [
    { id: '3', userId: '7', text: 'first', atMs: 3000, color: '#00aeec', mine: true },
    { id: '1', userId: '8', text: 'later', atMs: 12000, color: '#ffffff' },
    { id: '2', userId: '9', text: 'stale revive attempt', atMs: 5000, color: '#ffffff' },
  ]
  const merged = mergeDanmakuList(existing, incoming, removed)
  assert.deepEqual(
    merged.map((d) => ({ id: d.id, atMs: d.atMs, color: d.color, mine: d.mine })),
    [
      { id: '3', atMs: 3000, color: '#00AEEC', mine: true },
      { id: '1', atMs: 12000, color: '#FFFFFF', mine: false },
    ],
  )
})

test('notificationPath routes video comment and like notifications to /video/:id?comment=:targetId', () => {
  const vid = '0359802dae494a77ad9e4fa7acb7eb89'
  assert.equal(notificationPath({ type: 1, videoId: vid, targetId: '43' }), `/video/${vid}?comment=43`)
  assert.equal(notificationPath({ type: 2, videoId: vid, targetId: '43' }), `/video/${vid}?comment=43`)
  assert.equal(notificationPath({ type: 1, videoId: vid, targetId: null }), `/video/${vid}`)
})

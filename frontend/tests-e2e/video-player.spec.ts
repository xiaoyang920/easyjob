import { expect, test, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { execFileSync, spawnSync } from 'node:child_process'

const id = 'c'.repeat(32)
const video = {
  id,
  title: '手机播放测试',
  authorId: '7',
  duration: 23,
  views: 0,
  hls: true,
  coverUrl: `/api/media/${id}/content/cover`,
  tags: [],
}
const master = `#EXTM3U
#EXT-X-VERSION:4
#EXT-X-STREAM-INF:BANDWIDTH=970000,RESOLUTION=640x360
v0.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2420000,RESOLUTION=1280x720
v1.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4420000,RESOLUTION=1920x1080
v2.m3u8
`

async function openPlayer(page: Page) {
  await page.routeWebSocket(/\/ws\/video\//, () => {})
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (/\/content\/v[0-2]\.(ts|m3u8)$/.test(path)) return route.fallback()
    if (path.endsWith('/master.m3u8')) {
      return route.fulfill({ body: master, contentType: 'application/vnd.apple.mpegurl' })
    }
    if (path.endsWith('/cover')) return route.fulfill({ status: 204 })
    const data =
      path === '/api/media/videos/' + id
        ? video
        : path.endsWith('/analysis')
          ? { status: 'disabled' }
          : path.endsWith('/list')
            ? { records: [], pages: 1 }
            : { items: [], more: false, total: 0 }
    return route.fulfill({ json: { code: 200, data } })
  })
  await page.goto('/video/' + id)
  await page.getByRole('button', { name: '播放 ' + video.title }).tap()
}

test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } })

// Model a native HLS browser in Chromium. Loading a playlist resets playback and position.
async function nativeHls(page: Page, rejectFullscreen: boolean) {
  await page.addInitScript((reject) => {
    Object.defineProperty(window, 'MediaSource', { value: undefined })
    Object.defineProperty(window, 'ManagedMediaSource', { value: undefined })
    if (reject)
      HTMLElement.prototype.requestFullscreen = async () => {
        throw new Error('WebView')
      }
    let position = 0
    let paused = true
    let source = ''
    const proto = HTMLVideoElement.prototype
    Object.defineProperties(proto, {
      canPlayType: { value: () => 'probably' },
      src: {
        get: () => source,
        set(this: HTMLVideoElement, url: string) {
          source = url
          position = 0
          paused = true
          queueMicrotask(() => this.dispatchEvent(new Event('loadedmetadata')))
        },
      },
      currentSrc: { get: () => source },
      currentTime: {
        get: () => position,
        set: (value) => {
          position = value
        },
      },
      paused: { get: () => paused },
      duration: { get: () => 23 },
      play: {
        value: async function () {
          paused = false
          this.dispatchEvent(new Event('playing'))
        },
      },
      pause: {
        value: function () {
          paused = true
          this.dispatchEvent(new Event('pause'))
        },
      },
    })
  }, rejectFullscreen)
}

for (const fallback of [true, false]) {
  test(`touch quality and playback state across ${fallback ? 'web' : 'native'} fullscreen`, async ({
    page,
  }) => {
    if (fallback) await page.setViewportSize({ width: 320, height: 640 })
    await nativeHls(page, fallback)
    await openPlayer(page)
    const stage = page.locator('.player-stage')
    const media = stage.locator('video')
    const button = (name: string) => stage.getByRole('button', { name, exact: true })
    const quality = button('清晰度')
    await expect(quality).toBeVisible()
    await media.evaluate((el: HTMLVideoElement) => {
      el.currentTime = 13
    })
    await quality.tap()
    await expect(button('1080p')).toBeInViewport({ ratio: 1 })
    await button('720p').tap()
    await expect(media).toHaveJSProperty('src', `/api/media/${id}/content/v1.m3u8`)
    await expect(media).toHaveJSProperty('currentTime', 13)
    await expect(media).toHaveJSProperty('paused', false)
    await expect(button('全屏')).toBeInViewport({ ratio: 1 })
    await button('全屏').tap()
    await expect(button('退出全屏')).toBeVisible()
    await expect
      .poll(() => stage.evaluate((el) => document.fullscreenElement === el))
      .toBe(!fallback)
    await expect
      .poll(() =>
        stage.evaluate(
          (el) =>
            el.clientWidth === innerWidth &&
            el.clientHeight === innerHeight &&
            el.contains(document.elementFromPoint(innerWidth / 2, 32)),
        ),
      )
      .toBe(true)
    await button('暂停').tap()
    if (fallback) await page.setViewportSize({ width: 844, height: 390 })
    await button('倍速').tap()
    await button('1.5x').tap()
    await quality.tap()
    await button('1080p').tap()
    await expect(media).toHaveJSProperty('src', `/api/media/${id}/content/v2.m3u8`)
    await expect(media).toHaveJSProperty('currentTime', 13)
    await expect(media).toHaveJSProperty('paused', true)
    await expect(media).toHaveJSProperty('playbackRate', 1.5)
    await quality.tap()
    await button('自动').tap()
    await expect(media).toHaveJSProperty('src', `/api/media/${id}/content/master.m3u8`)
    await button('退出全屏').tap()
    await expect(button('全屏')).toBeVisible()
    await expect(page.locator('html')).not.toHaveClass(/video-web-fullscreen/)
    await expect(media).toHaveJSProperty('currentTime', 13)
  })
}

test('manual HLS switch changes decoded resolution on a buffered short video', async ({
  page,
}, info) => {
  const ffmpeg = process.env.FFMPEG_PATH || 'ffmpeg'
  test.skip(spawnSync(ffmpeg, ['-version']).status !== 0, 'Requires FFmpeg with libx264')
  for (const [index, height] of [360, 720, 1080].entries()) {
    execFileSync(
      ffmpeg,
      [
        '-loglevel',
        'error',
        '-f',
        'lavfi',
        '-i',
        `color=blue:size=${(height * 16) / 9}x${height}:rate=10:duration=23`,
        '-c:v',
        'libx264',
        '-preset',
        'ultrafast',
        '-threads',
        '2',
        '-g',
        '30',
        '-f',
        'hls',
        '-hls_time',
        '3',
        '-hls_playlist_type',
        'vod',
        '-hls_flags',
        'single_file',
        '-hls_segment_filename',
        `v${index}.ts`,
        `v${index}.m3u8`,
      ],
      { cwd: info.outputPath() },
    )
  }
  await page.route(/\/content\/v[0-2]\.(ts|m3u8)$/, (route) => {
    const file = route.request().url().split('/').pop()!
    const data = readFileSync(info.outputPath(file))
    if (file.endsWith('m3u8'))
      return route.fulfill({ body: data, contentType: 'application/vnd.apple.mpegurl' })
    const range = route
      .request()
      .headers()
      .range?.match(/bytes=(\d+)-(\d+)/)
    if (!range) return route.fulfill({ body: data, contentType: 'video/mp2t' })
    return route.fulfill({
      status: 206,
      contentType: 'video/mp2t',
      body: data.subarray(Number(range[1]), Number(range[2]) + 1),
      headers: { 'Content-Range': `bytes ${range[1]}-${range[2]}/${data.length}` },
    })
  })
  await openPlayer(page)
  const stage = page.locator('.player-stage')
  const media = stage.locator('video')
  const button = (name: string) => stage.getByRole('button', { name, exact: true })
  await expect.poll(() => media.evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(2)
  await button('暂停').tap()
  await media.evaluate((el: HTMLVideoElement) => {
    el.currentTime = 13
  })
  await button('全屏').tap()
  await expect(button('退出全屏')).toBeVisible()
  for (const height of [360, 1080, 720]) {
    await button('清晰度').tap()
    await button(height + 'p').tap()
    await expect(media).toHaveJSProperty('videoHeight', height)
    await expect(media).toHaveJSProperty('paused', true)
    await expect
      .poll(() => media.evaluate((v: HTMLVideoElement) => v.currentTime))
      .toBeCloseTo(13, 0)
  }
  await button('播放').tap()
  await expect
    .poll(() => media.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThan(13.1)
  await expect(stage).not.toHaveClass(/controls-visible/)
  await media.tap()
  await expect(stage).toHaveClass(/controls-visible/)
  await expect(media).toHaveJSProperty('paused', false)
  await button('清晰度').tap()
  await button('1080p').tap()
  await expect(media).toHaveJSProperty('videoHeight', 1080)
  await expect(media).toHaveJSProperty('paused', false)
})

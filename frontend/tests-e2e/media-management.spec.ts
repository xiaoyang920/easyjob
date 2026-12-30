import { test, expect } from '@playwright/test'

test.beforeEach(async ({page}) => {
  await page.addInitScript(() => {
    localStorage.setItem('userId','7')
    localStorage.setItem('token', 'qa.' + btoa(JSON.stringify({ sub: '7', exp: Date.now() / 1000 + 3600 })) + '.test')
    localStorage.setItem('nickName','测试')
  })
})

test('media dashboard shows only task metadata and can retry a failed job', async ({page}) => {
  let retries = 0
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url())
    let data: unknown = []
    if (url.pathname === '/api/admin/me') data = { userId: '7', role: 2, permissions: ['overview.read'] }
    if (url.pathname === '/api/admin/overview') data = {}
    if (url.pathname === '/api/media/admin/tasks') {
      const row = { id:'7'.repeat(32),created:1760000000000,size:104857600,storedBytes:104857600,
        status:'failed',attempts:3,error:'分片读取或产物存储失败',retryable:true }
      const tasks = [row,{...row,id:'8'.repeat(32),status:'processing',progress:64,attempts:1,retryable:false,error:''}]
        .filter(item => !url.searchParams.get('status') || item.status===url.searchParams.get('status'))
      data = {storage:'minio',count:tasks.length,tasks,overview:{total:2,storedBytes:209715200,queued:0,processing:1,ready:0,failed:1}}
    }
    if (url.pathname.endsWith('/retry')) { expect(route.request().method()).toBe('POST'); retries++; data=true }
    if (url.pathname.endsWith('unread-count')) data=0
    await route.fulfill({json:{code:200,data}})
  })
  await page.goto('/admin?section=media')
  await expect(page.getByRole('heading',{name:'媒体管理'})).toBeVisible()
  await expect(page.getByText('200.0 MiB')).toBeVisible()
  await expect(page.locator('article.storage')).toHaveCSS('background-color', 'rgb(219, 234, 255)')
  await expect(page.getByText('64%')).toBeVisible()
  await page.getByRole('button',{name:'失败',exact:true}).click()
  await expect(page.getByRole('button',{name:'失败',exact:true})).toHaveCSS('background-color', 'rgb(219, 234, 255)')
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await page.getByRole('button',{name:'重新入队'}).click()
  await expect.poll(()=>retries).toBe(1)
  await page.setViewportSize({width:390,height:844})
  await expect(page.getByText('200.0 MiB')).toBeVisible()
  expect(await page.evaluate(()=>document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})

test('HLS video displays quality menu and requests the selected rendition', async ({page}) => {
  let selected = false
  await page.route('**/api/**',async route=>{
    const path = new URL(route.request().url()).pathname
    if(path.endsWith('/master.m3u8')) return route.fulfill({contentType:'application/vnd.apple.mpegurl',
      body:'#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-STREAM-INF:BANDWIDTH=970000,RESOLUTION=640x360\nv0.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=2420000,RESOLUTION=1280x720\nv1.m3u8\n'})
    if(path.endsWith('/v1.m3u8')) selected = true
    if(path.endsWith('.m3u8')) return route.fulfill({contentType:'application/vnd.apple.mpegurl',
      body:'#EXTM3U\n#EXT-X-VERSION:4\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\n#EXT-X-BYTERANGE:1024@0\nv0.ts\n#EXT-X-ENDLIST\n'})
    if(path.endsWith('.ts')) { await new Promise(resolve=>setTimeout(resolve,3000)); return route.fulfill({status:204}) }
    const data = path==='/api/media' ? [{id:'7'.repeat(32),name:'课堂视频.mp4',kind:'video',status:'ready',size:30000,hls:true}] : []
    return route.fulfill({json:{code:200,data}})
  })
  await page.goto('/my-media')
  await page.getByRole('button',{name:'播放',exact:true}).click()
  const select = page.getByRole('combobox',{name:'清晰度'})
  await expect(select).toBeVisible()
  await expect(select.locator('option')).toHaveText(['自动','360p','720p'])
  await select.selectOption({label:'720p'})
  await expect.poll(()=>selected).toBe(true)
})

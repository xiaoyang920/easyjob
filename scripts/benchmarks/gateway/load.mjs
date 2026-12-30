// Run inside the disposable Docker client. No write, login or external endpoints.
import http from 'node:http'
import {performance} from 'node:perf_hooks'
import {setTimeout as sleep} from 'node:timers/promises'

const [profile, rateText, secondsText, nodesText, seedText] = process.argv.slice(2)
const rate = Number(rateText), seconds = Number(secondsText), nodes = Number(nodesText)
const paths = {
  article: '/api/article/list?pageNo=1&pageSize=10',
  search: '/api/search?keyword=Redis&pageNo=1&pageSize=10',
  auth: '/api/auth/jwks'
}
const mixes = {
  authHot: ['article','auth'],
  searchHot: ['search','search','article','search','search'],
  mixed: ['article','search','article','auth','article','search','article','search','article','article']
}
const mix = mixes[profile]
if (!(profile in paths || mix || profile === 'single') || !(rate > 0 && rate <= 2000 && seconds >= 1 && seconds <= 60 && [1,2].includes(nodes))) throw Error('bad arguments')
const agent = new http.Agent({keepAlive:true, maxSockets:128, maxFreeSockets:128})
let pending = 0, peak = 0, skipped = 0, cursor = 0
const results = {}, latencies = [], delays = [], totals = {}, perRoute = {}, retryAfter = {}
const start = performance.now()
function send(i, due) {
  const name = mix ? mix[i % mix.length] : profile === 'single' ? 'article' : profile
  const host = 'ej-load-gw' + (1 + (Math.floor(i / 3) % nodes))
  const client = (i + Number(seedText)) % 8192
  const ip = profile === 'single' ? '198.19.255.99' : '198.18.' + Math.floor(client / 256) + '.' + (client % 256)
  const ts = performance.now()
  delays.push(ts - due)
  pending++
  peak = Math.max(peak,pending)
  let finished = false
  const done = status => {
    if (finished) return
    finished = true
    clearTimeout(timer)
    pending--
    results[status] = (results[status] || 0)+1
    const key = name + '/' + host + '/' + status
    perRoute[key] = (perRoute[key] || 0)+1
    if (status === 200) latencies.push(performance.now()-due)
  }
  const req = http.get({host, port:8090, path:paths[name], agent, headers:{'X-Easyjob-Client-IP':ip}}, res=>{
    let body = ''
    res.setEncoding('utf8')
    res.on('data',c=>{body+=c})
    res.on('error',()=>done('readError'))
    res.on('end',()=>{
      if (res.statusCode===429) {
        const delay = res.headers['retry-after'] || 'missing'
        retryAfter[delay] = (retryAfter[delay] || 0)+1
      }
      if (res.statusCode!==200) return done(res.statusCode)
      try {
        const obj = JSON.parse(body)
        if (name === 'auth' ? !obj.keys?.length : obj.code!==200 || !Array.isArray(obj.data?.records)) return done('badPayload')
        if (name !== 'auth') totals[name] = obj.data.total
        done(200)
      } catch {done('badPayload')}
    })
  })
  const timer = setTimeout(()=>{done('timeout'); req.destroy()},3000)
  req.on('error',()=>done('networkError'))
}
while (cursor < rate*seconds) {
  const now = performance.now()
  while(cursor < rate*seconds && start+cursor*1000/rate <= now) {
    const due = start+cursor*1000/rate
    if(pending>=128 || now-due>100) skipped++
    else send(cursor,due)
    cursor++
  }
  await sleep(1)
}
while(pending>0) await sleep(2)
agent.destroy()
function stats(a) {
  a.sort((a,b)=>a-b)
  return [0.5,0.95,0.99,1].map(q=>a.length ? +a[Math.ceil(q*a.length)-1].toFixed(2) : null)
}
console.log(JSON.stringify({profile,rate,seconds,nodes,results,skipped,peak,ms:stats(latencies),dispatchMs:stats(delays),totals,perRoute,retryAfter}))

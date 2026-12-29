<template>
  <section class="media">
    <p v-if="error" role="alert">{{ error }} <button @click="reload">重试</button></p>
    <template v-if="report">
      <div class="cards">
        <article class="storage">
          <span>媒体文件占用 · {{ report.storage === 'minio' ? 'MinIO' : '本地磁盘' }}</span>
          <strong>{{ size(report.overview.storedBytes) }}</strong>
          <small>{{ report.overview.total }} 个文件 · 不含临时转码文件</small>
        </article>
        <article v-for="key in metrics" :key="key">
          <span>{{ labels[key] }}</span>
          <strong>{{ report.overview[key] }}</strong>
          <div class="scale"><i :class="key" :style="{ width: 100 * report.overview[key] / Math.max(1,report.overview.total) + '%' }" /></div>
        </article>
      </div>
      <section class="table">
        <header><h2>处理任务</h2><div class="filters">
          <button v-for="(label,key) in filters" :key="key" :aria-pressed="filter === key" @click="apply(key)">{{ label }}</button>
        </div></header>
        <div class="scroll">
          <table>
            <thead><tr><th>媒体编号 / 上传时间</th><th>原文件</th><th>存储占用</th><th>状态</th><th>处理记录</th><th>操作</th></tr></thead>
            <tbody><tr v-for="item in report.tasks" :key="item.id">
              <td><code :title="item.id">{{ item.id.slice(0, 12) }}</code><small>{{ item.created ? new Date(item.created).toLocaleString() : '—' }}</small></td>
              <td>{{ size(item.size) }}</td><td>{{ size(item.storedBytes) }}</td>
              <td><b :class="item.status">{{ labels[item.status] }}</b>
                <template v-if="['uploading','processing'].includes(item.status)">
                  <small>{{ percent(item) }}%</small><progress :value="percent(item)" max="100" aria-label="进度" />
                </template>
              </td>
              <td class="reason">{{ item.error || (item.hls ? 'HLS + MP4' : item.kind === 'audio' ? 'AAC' : '—') }}
                <small v-if="item.attempts">已处理 {{ item.attempts }} 次<span v-if="item.retryAt"> · {{ new Date(item.retryAt).toLocaleTimeString() }} 重试</span></small>
              </td>
              <td><button v-if="item.retryable" :disabled="!!retrying" @click="retry(item)">重新入队</button><span v-else>—</span></td>
            </tr></tbody>
          </table>
        </div>
        <p v-if="!report.tasks.length" class="empty">暂无符合条件的任务</p>
        <footer>共 {{ report.count }} 项 · 每 5 秒刷新
          <div><button :disabled="page === 1" @click="turn(-1)">上一页</button>
            {{ page }} / {{ Math.max(1,Math.ceil(report.count / 20)) }}
            <button :disabled="page * 20 >= report.count" @click="turn(1)">下一页</button>
          </div>
        </footer>
      </section>
    </template>
    <p v-else-if="!error">正在读取媒体任务…</p>
  </section>
</template>
<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import request from '@/utils/request'

const labels = { uploading:'上传中', queued:'排队中', processing:'转码中', ready:'已就绪', failed:'失败' }
const metrics = ['queued','processing','ready','failed'] as const
const filters = { '':'全部', ...labels }
type Item = {id:string; status:keyof typeof labels; size:number; storedBytes:number; received:number; progress:number;
  created:number; attempts:number; retryable:boolean; retryAt:number; hls:boolean; kind:string; error:string}
type Report = {storage:string; overview:Record<typeof metrics[number] | 'total' | 'storedBytes', number>; tasks:Item[]; count:number}
const report = ref<Report>()
const filter = ref<keyof typeof filters>('')
const page = ref(1)
const error = ref('')
const retrying = ref('')
let timer: number
let sequence = 0
function size(n:number) {
  if (!n) return '0 B'
  const index = Math.min(4,Math.floor(Math.log(n) / Math.log(1024)))
  return (n / 1024 ** index).toFixed(index ? 1 : 0) + ' ' + ['B','KiB','MiB','GiB','TiB'][index]
}
const percent = (item: Item) => item.status === 'uploading' ? Math.floor(100 * item.received / item.size) : item.progress
async function reload() {
  const ticket = ++sequence
  try {
    const result = await request.get<Report>('/media/admin/tasks', {params:{page:page.value, status:filter.value}})
    if (ticket !== sequence) return
    report.value = result.data
    error.value = ''
    if (!result.data.tasks.length && page.value > 1) turn(-1)
  } catch (failure) {
    if (ticket === sequence) error.value = failure instanceof Error ? failure.message : '媒体任务读取失败'
  }
}
function apply(key: keyof typeof filters) { filter.value=key; page.value=1; void reload() }
function turn(by:number) { page.value+=by; void reload() }
async function retry(item:Item) {
  retrying.value=item.id
  try {
    await request.post('/media/admin/tasks/' + item.id + '/retry')
    await reload()
  } catch (failure) { error.value=failure instanceof Error ? failure.message : '重新入队失败' }
  finally { retrying.value='' }
}
onMounted(() => {
  void reload()
  timer=window.setInterval(() => { if (!document.hidden && !retrying.value) void reload() },5000)
})
onUnmounted(() => { sequence++; window.clearInterval(timer) })
defineExpose({ reload })
</script>
<style scoped>
.media {display:grid;gap:24px;min-width:0}
.cards {display:grid;grid-template-columns:1.8fr repeat(4,1fr);gap:12px}
article,.table {background:var(--ej-surface);border:1px solid var(--ej-ink);border-radius:20px;padding:22px;min-width:0;box-shadow:var(--ej-shadow)}
article {display:grid;gap:14px;font-size:14px}
strong {font-size:clamp(24px,2.2vw,36px);font-variant-numeric:tabular-nums;line-height:1.2}
.storage {background:var(--studio-lime);color:var(--ej-on-color)}
.scale,.scale i,progress {display:block;height:6px;border-radius:6px;background:var(--ej-line)}
progress {width:86px;margin-top:6px;accent-color:var(--ej-ink)}
.scale i,b {background:#e6ddff;color:var(--ej-on-color)}
.scale .failed,b.failed {background:#ffb3a3}
.scale .ready,b.ready {background:var(--studio-lime)}
.scale .processing,b.processing {background:#ffdb8f}
b {display:inline-block;padding:5px 10px;font-size:13px;border-radius:30px;white-space:nowrap}
h2 {font-size:22px;margin:0}
header,footer,.filters {display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:6px}
button {cursor:pointer;color:inherit;background:none;border:1px solid var(--ej-line);border-radius:24px;padding:8px 14px}
button[aria-pressed=true],button:enabled:hover {color:var(--ej-on-color);background:var(--studio-lime);border-color:currentColor}
button:disabled {opacity:.5;cursor:default}
.scroll {overflow:auto;margin:20px 0}
table {text-align:left;border-collapse:collapse;width:100%;font-size:14px;white-space:nowrap}
td,th {padding:14px 10px;border-bottom:1px solid var(--ej-line)}
small {display:block;font-size:12px}
td small,th,footer,.empty {color:var(--ej-muted);font-size:13px}
td small {margin-top:5px}
.reason {white-space:normal;min-width:160px;max-width:290px}
.empty {text-align:center;padding:42px 0}
@media(max-width:1050px){.cards{grid-template-columns:1fr 1fr}.storage{grid-column:span 2} article,.table{padding:16px}header{gap:14px}}
</style>

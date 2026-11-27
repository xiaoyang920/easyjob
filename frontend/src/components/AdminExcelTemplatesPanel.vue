<template>
  <section class="excel-templates" aria-label="报表模板">
    <p v-if="error" class="template-error" role="alert">{{ error }}</p>
    <ContentState v-if="loading && !reports.length" kind="loading" title="正在加载报表模板" />
    <template v-if="report">
      <div class="template-bar">
        <label for="excel-report-code">报表</label>
        <select id="excel-report-code" v-model="code" :disabled="!!busy" @change="selectReport">
          <option v-for="item in reports" :key="item.code" :value="item.code">{{ item.label }}</option>
        </select>
        <span class="template-version">在用 v{{ report.activeVersion }}</span>
        <button class="template-button" type="button" :disabled="!!busy" @click="downloadStarter">下载模板示例</button>
      </div>

      <div class="template-card">
        <h2>发布模板</h2>
        <p>上传不超过 1 MB 的 .xlsx。把明细占位符放在每张 Sheet 最后一个有内容的行，例如 <code>{data.date}</code>。</p>
        <label class="template-file" for="excel-template-file">
          <span>模板文件</span>
          <input id="excel-template-file" :key="fileInputKey" type="file" accept=".xlsx" :disabled="!!busy" @change="inspect" />
        </label>
        <p v-if="busy === 'inspect'" role="status">正在检查模板…</p>
        <div v-if="sheets.length" class="template-mapping">
          <div v-for="sheet in sheets" :key="sheet.name" class="template-sheet">
            <div>
              <strong>{{ sheet.name }}</strong>
              <p v-if="sheet.alias" class="template-fields">{{ sheet.fields.join('、') }}</p>
              <p v-else class="template-fields">{{ sheet.fixedFields.length ? `固定字段 ${sheet.fixedFields.join('、')}` : '静态工作表' }}</p>
            </div>
            <select v-if="sheet.alias" v-model="bindings[sheet.name]" :aria-label="`${sheet.name}的数据集`" :disabled="!!busy">
              <option value="">选择数据集</option>
              <option v-for="dataset in compatible(sheet)" :key="dataset.code" :value="dataset.code">{{ dataset.label }}</option>
            </select>
            <p v-if="sheet.alias && !compatible(sheet).length" class="template-error">当前报表的数据集缺少这些字段。</p>
          </div>
        </div>
        <div class="template-actions">
          <button class="template-button" type="button" :disabled="!ready || !!busy" @click="preview">
            {{ busy === 'preview' ? '正在生成…' : '下载样例预览' }}
          </button>
          <button class="template-button primary" type="button" :disabled="!ready || !!busy" @click="publish">
            {{ busy === 'publish' ? '正在发布…' : '发布为新版本' }}
          </button>
        </div>
        <p v-if="notice" role="status" class="template-note">{{ notice }}</p>
      </div>

      <div class="template-card">
        <h2>发布记录</h2>
        <ul class="template-history">
          <li v-for="version in versions" :key="version.version">
            <div><strong>v{{ version.version }}</strong><span>{{ version.fileName }}</span></div>
            <small v-if="version.publishedAt">{{ formatTime(version.publishedAt) }} · 管理员 {{ version.publishedBy }}</small>
            <span v-if="version.version === report.activeVersion" class="template-version">在用</span>
            <button v-else class="template-button" type="button" :disabled="!!busy || loading"
              :aria-label="`将 v${version.version} 设为在用`" @click="activate(version)">设为在用</button>
            <button v-if="!version.builtIn" class="template-button" type="button" :disabled="!!busy" @click="downloadVersion(version)">
              下载模板
            </button>
          </li>
        </ul>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import request from '@/utils/request'
import { spreadsheetBlob } from '@/utils/statistics'
import ContentState from './ContentState.vue'

type Dataset = { code: string; label: string; fields: string[] }
type Report = { code: string; label: string; activeVersion: number; datasets: Dataset[] }
type Sheet = { name: string; alias?: string | null; fields: string[]; fixedFields: string[] }
type Version = { version: number; fileName: string; publishedAt?: string; publishedBy?: string; builtIn: boolean }
type Envelope<T> = { data: T }

const base = '/admin/statistics/templates'
const reports = ref<Report[]>([])
const versions = ref<Version[]>([])
const code = ref('')
const file = ref<File>()
const fileInputKey = ref(0)
const sheets = ref<Sheet[]>([])
const bindings = ref<Record<string, string>>(Object.create(null))
const loading = ref(false)
const busy = ref('')
const error = ref('')
const notice = ref('')
let revision = 0

const report = computed(() => reports.value.find(item => item.code === code.value))
const ready = computed(() => !!file.value && sheets.value.some(sheet => !!sheet.alias)
  && sheets.value.every(sheet => !sheet.alias || !!bindings.value[sheet.name]))
const beijingTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
const formatTime = (value: string) => `${beijingTime.format(new Date(`${value}Z`))} 北京时间`
const message = (cause: unknown) => cause instanceof Error ? cause.message : '模板操作失败，请重试'

function compatible(sheet: Sheet) {
  return report.value?.datasets.filter(dataset => sheet.fields.every(field => dataset.fields.includes(field))) ?? []
}

function clearDraft() {
  file.value = undefined
  fileInputKey.value++
  sheets.value = []
  bindings.value = Object.create(null)
}

async function loadHistory(selected: string, generation: number) {
  const result = await request.get<unknown, Envelope<Version[]>>(`${base}/${selected}`)
  if (generation === revision) versions.value = result.data
}

async function reload() {
  const generation = ++revision
  loading.value = true
  error.value = ''
  try {
    const result = await request.get<unknown, Envelope<Report[]>>(base)
    if (generation !== revision) return
    reports.value = result.data
    if (!report.value) code.value = reports.value[0]?.code ?? ''
    if (code.value) await loadHistory(code.value, generation)
  } catch (cause) {
    if (generation === revision) error.value = message(cause)
  } finally {
    if (generation === revision) loading.value = false
  }
}

async function selectReport() {
  clearDraft()
  versions.value = []
  notice.value = ''
  await reload()
}

async function inspect(event: Event) {
  const picked = (event.target as HTMLInputElement).files?.[0]
  file.value = picked
  sheets.value = []
  bindings.value = Object.create(null)
  notice.value = ''
  await run('inspect', async () => {
    if (!picked) return
    if (!picked.name.toLowerCase().endsWith('.xlsx') || picked.size > 1024 * 1024) {
      throw new Error('请选择不超过 1 MB 的 .xlsx 文件')
    }
    const data = new FormData()
    data.append('file', picked)
    const result = await request.post<unknown, Envelope<Sheet[]>>(`${base}/${code.value}/inspect`, data)
    if (!result.data.some(sheet => !!sheet.alias)) throw new Error('模板至少需要一张含明细占位符的工作表')
    sheets.value = result.data
    for (const sheet of result.data) {
      if (!sheet.alias) continue
      const choices = compatible(sheet)
      bindings.value[sheet.name] = choices.length === 1 ? choices[0].code : ''
    }
  })
}

async function run(operation: string, task: () => Promise<void>) {
  if (busy.value) return
  error.value = ''
  busy.value = operation
  try { await task() }
  catch (cause) { error.value = message(cause) }
  finally { busy.value = '' }
}

function upload() {
  const data = new FormData()
  if (file.value) data.append('file', file.value)
  data.append('bindings', JSON.stringify(sheets.value.filter(sheet => sheet.alias)
    .map(sheet => ({ sheet: sheet.name, dataset: bindings.value[sheet.name] }))))
  return data
}

async function saveDownload(result: unknown, name: string) {
  const blob = await spreadsheetBlob(result)
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

const downloadStarter = () => run('download', async () => {
  await saveDownload(await request.get(`${base}/${code.value}/starter`, { responseType: 'blob' }), `${report.value?.label}-模板示例.xlsx`)
})

const downloadVersion = (version: Version) => run('download', async () => {
  await saveDownload(await request.get(`${base}/${code.value}/${version.version}/file`, { responseType: 'blob' }), version.fileName)
})

const preview = () => run('preview', async () => {
  await saveDownload(await request.post(`${base}/${code.value}/preview`, upload(), { responseType: 'blob' }), `${report.value?.label}-样例预览.xlsx`)
})

const publish = () => run('publish', async () => {
  if (!report.value || !ready.value) return
  const data = upload()
  data.append('expectedVersion', String(report.value.activeVersion))
  const result = await request.post<unknown, Envelope<{ version: number }>>(`${base}/${code.value}/publish`, data)
  notice.value = `已发布 v${result.data.version}，新导出将使用这个版本。`
  clearDraft()
  await reload()
})

const activate = (version: Version) => run('activate', async () => {
  if (!report.value) return
  const result = await request.post<unknown, Envelope<{ version: number }>>(`${base}/${code.value}/activate`, {
    version: version.version, expectedVersion: report.value.activeVersion,
  })
  notice.value = `已切换到 v${result.data.version}，新导出将使用这个版本。`
  await reload()
})

defineExpose({ reload })
onMounted(reload)
</script>

<style scoped>
.excel-templates{display:grid;gap:16px;color:var(--ej-ink)}
.template-bar,.template-actions,.template-history li{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.template-card{padding:22px;border:1px solid var(--ej-line);border-radius:18px;background:var(--ej-surface)}
.template-card h2{font-size:18px;margin:0 0 12px}
.template-card p,.template-history small{margin:0 0 12px;font-size:13px;color:var(--ej-muted);line-height:1.6}
.excel-templates select,.template-button,.template-file input{font:inherit;color:var(--ej-ink);background:var(--ej-surface);border:1px solid var(--ej-line);border-radius:10px;padding:8px 12px}
.template-button{cursor:pointer;font-size:13px;white-space:nowrap}
.template-button.primary{background:var(--studio-lime);color:var(--ej-on-color)}
.template-button:disabled{opacity:.55;cursor:not-allowed}
.template-version{color:var(--ej-muted);font-size:13px}
.template-file{display:flex;align-items:center;gap:12px;flex-wrap:wrap;font-size:13px}
.template-file input{max-width:100%}
.template-actions{margin-top:16px}
.template-mapping{margin-top:16px;border-top:1px solid var(--ej-line)}
.template-sheet{display:grid;grid-template-columns:minmax(120px,1fr) minmax(140px,auto);gap:8px 12px;align-items:center;padding:11px 0;border-bottom:1px solid var(--ej-line)}
.template-sheet p,.template-card .template-note{margin:4px 0 0;overflow-wrap:anywhere}
.template-card .template-error,.template-error{color:var(--ej-danger,#a64034);font-size:13px}
.template-history{margin:0;padding:0;list-style:none}
.template-history li{padding:10px 0;border-bottom:1px solid var(--ej-line)}
.template-history li div{flex:1;min-width:0;display:flex;gap:8px;flex-wrap:wrap;overflow-wrap:anywhere}
.template-history small{margin:0}
@media(max-width:600px){.template-sheet{grid-template-columns:1fr}.template-bar,.template-history li{align-items:flex-start}.template-card{padding:16px}}
</style>

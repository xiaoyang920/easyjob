<template>
  <section class="admin-panel mcp-panel">
    <p v-if="error" role="alert" class="mcp-feedback error">{{ error }}</p>
    <p v-if="notice" role="status" class="mcp-feedback">{{ notice }}</p>
    <section class="published-plugins review-queue">
      <div class="mcp-section-heading">
        <h2>连接器与技能审核</h2>
        <span v-if="queue.length" class="mcp-count">{{ queue.length }} 条待处理</span>
      </div>
      <p v-if="!queue.length" class="mcp-empty">本页没有待审核的提交。</p>
      <article v-for="submission in queue" :key="submission.id" class="mcp-row" :class="{ active: reviewing?.id === submission.id }">
        <div class="mcp-row-main">
          <h3><img v-if="submission.icon" :src="submission.icon" alt="" class="review-icon">{{ submission.name }}</h3>
          <p><span class="mcp-pill" :class="{ public: submission.marketplace || submission.builtin }">{{ submission.builtin ? '平台内置' : submission.marketplace ? '公开上架' : '仅提交者使用' }}</span> {{ submission.kind === 'skill' ? '技能 · ' : '' }}{{ submission.description }}</p>
        </div>
        <button class="admin-button" :disabled="busy" @click="openReview(submission)">审核</button>
      </article>
      <div v-if="page > 1 || queue.length === 30" class="actions">
        <button class="admin-button" :disabled="busy || page === 1" @click="pageQueue(page - 1)">上一页</button>
        <button class="admin-button" :disabled="busy || queue.length < 30" @click="pageQueue(page + 1)">下一页</button>
      </div>
    </section>
    <section v-if="reviewing" class="plugin-form">
      <fieldset :disabled="busy">
        <legend>审核 {{ reviewing.name }}</legend>
        <div class="review-facts">
          <p>{{ reviewing.description }}</p>
          <p v-if="reviewing.endpoint" class="mono">MCP 地址 · {{ reviewing.endpoint }}</p>
          <template v-if="reviewing.marketplace">
            <p>公开上架 · {{ reviewing.marketplace.category }} · {{ reviewing.marketplace.coinPrice }} 硬币</p>
            <p>使用示例 · {{ reviewing.marketplace.example }}</p>
          </template>
          <p v-else-if="reviewing.builtin">审核后在硬币商城开放。工具包括 {{ reviewing.builtinTools?.join('、') }}。</p>
          <p v-else-if="reviewing.existingConnector">迁移前已存在的连接器，审核后恢复使用。</p>
          <p v-else>仅提交者使用</p>
        </div>
        <details v-if="reviewing.skill" :open="reviewing.kind === 'skill'" class="skill-details">
          <summary>工作流程 · {{ reviewing.skill.name }}</summary>
          <p>{{ reviewing.skill.description }}</p>
          <p class="skill-instructions">{{ reviewing.skill.instructions }}</p>
        </details>
        <p v-if="reviewing.hasReviewCredential">已提供审核凭据，可直接读取工具清单。</p>
        <label v-else-if="reviewing.authMode && reviewing.authMode !== 'none'">审核用访问凭据
          <input v-model="reviewToken" type="password" maxlength="2048" autocomplete="off">
        </label>
        <label>审核意见 <textarea v-model.trim="reviewNote" maxlength="500" rows="3"></textarea></label>
        <div class="actions">
          <button v-if="reviewing.builtin || reviewing.kind === 'skill'" class="admin-button primary" type="button" @click="review('approve')">通过审核</button>
          <button v-else class="admin-button primary" type="button" @click="inspect">读取工具</button>
          <button class="admin-button danger" type="button" :disabled="!reviewNote" @click="review('reject')">退回</button>
          <button class="admin-button" type="button" @click="reset()">关闭审核</button>
        </div>
      </fieldset>
    </section>
    <form v-else-if="form.version" class="plugin-form" @submit.prevent="inspect">
      <fieldset :disabled="busy">
        <legend>发布新版本</legend>
        <label>插件标识 <input v-model.trim="form.id" required pattern="[a-z][a-z0-9_]{0,39}" maxlength="40" :readonly="!!form.version"></label>
        <label>名称 <input v-model.trim="form.name" required maxlength="80"></label>
        <label>用途 <input v-model.trim="form.description" required maxlength="240"></label>
        <label>MCP 地址 <input v-model.trim="form.endpoint" type="url" required maxlength="512"></label>
        <label>鉴权方式
          <select v-model="form.authMode">
            <option value="none">无需凭据</option><option value="bearer">Bearer Token</option><option value="api_key">API Key 请求头</option>
          </select>
        </label>
        <label v-if="form.authMode === 'api_key'">请求头名称 <input v-model.trim="form.authHeader" maxlength="64" required></label>
        <label v-if="form.authMode !== 'none'">审核用访问凭据 <input v-model="reviewToken" type="password" maxlength="2048" autocomplete="off" required></label>
        <label class="skill-toggle"><input v-model="form.includeSkill" type="checkbox"> 附带工作流程（Skill）</label>
        <div v-if="form.includeSkill" class="skill-fields">
          <label>流程名称 <input v-model.trim="form.skill.name" required maxlength="80"></label>
          <label>适用场景 <input v-model.trim="form.skill.description" required maxlength="240"></label>
          <label>流程步骤 <textarea v-model.trim="form.skill.instructions" required maxlength="1600" rows="5"></textarea></label>
        </div>
        <div class="actions">
          <button class="admin-button primary" type="submit">读取工具</button>
          <button class="admin-button" type="button" @click="reset()">关闭编辑</button>
        </div>
      </fieldset>
    </form>
    <fieldset v-if="preview" :disabled="busy" class="tool-list">
      <legend>选择可发布的工具</legend>
      <p class="tool-hint">{{ reviewAllowsConfirmation ? '请核对个人连接器可以使用的工具。' : '公开目录仅发布已核验的只读工具。' }}<span>已选 {{ selected.length }} / 16</span></p>
      <p v-if="!preview.tools.length" class="mcp-empty">服务没有返回工具。</p>
      <label v-for="(tool, index) in preview.tools" :key="index" class="tool-card"
             :class="{ ineligible: !tool.eligible, checked: selected.includes(tool.name) }">
        <input v-model="selected" type="checkbox" :value="tool.name" :disabled="!tool.eligible">
        <strong>{{ tool.name }}</strong>
        <span>{{ tool.description }}</span>
        <span v-if="tool.reason" class="tool-reason">{{ tool.reason }}</span>
        <details v-if="tool.schema">
          <summary>查看参数</summary>
          <pre>{{ JSON.stringify(tool.schema, null, 2) }}</pre>
        </details>
      </label>
      <button class="admin-button primary" :disabled="!selected.length || selected.length > 16 || previewEndpoint !== form.endpoint"
              type="button" @click="reviewing ? review('approve') : publish()">
        {{ reviewing ? '通过并发布所选工具' : '发布所选工具' }}
      </button>
    </fieldset>
  </section>
  <section class="admin-panel published-plugins">
    <div class="mcp-section-heading">
      <h2>插件目录</h2>
      <span v-if="plugins.length" class="mcp-count">共 {{ plugins.length }} 个</span>
    </div>
    <p v-if="!plugins.length" class="mcp-empty">暂无已登记插件。</p>
    <article v-for="plugin in plugins" :key="plugin.id" class="mcp-row" :class="{ inactive: !plugin.published }">
      <div class="mcp-row-main">
        <h3>{{ plugin.name }}</h3>
        <p class="mono">{{ plugin.id }} · 第 {{ plugin.version }} 版 · {{ plugin.published ? '可用' : '已停用' }}</p>
        <div class="tool-chips"><code v-for="name in plugin.toolNames" :key="name">{{ name }}</code></div>
        <p v-if="plugin.skill">工作流程 · {{ plugin.skill.name }}</p>
      </div>
      <div class="actions">
        <button class="admin-button" :disabled="busy" @click="reset(plugin)">
          {{ plugin.published ? '编辑' : '编辑并重新发布' }}
        </button>
        <button v-if="plugin.published" class="admin-button danger" :disabled="busy" @click="unpublish(plugin)">停用</button>
      </div>
    </article>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import request from '@/utils/request'

type Skill = { name: string; description: string; instructions: string }
type Entry = { id: string; name: string; description: string; endpoint: string; version: number;
  published: boolean; toolNames: string[]; skill?: Skill; authMode?: 'none' | 'bearer' | 'api_key'; authHeader?: string;
  personal?: boolean }
type Submission = Pick<Entry, 'id' | 'name' | 'description' | 'skill' | 'authMode' | 'authHeader'> & {
  endpoint?: string; kind?: 'skill'; icon?: string | null
  marketplace?: { category: string; example: string; coinPrice: number } | null
  builtin?: boolean; builtinTools?: string[]; existingConnector?: boolean; personal?: boolean; hasReviewCredential?: boolean
}
type Tool = { name: string; description: string; eligible: boolean; reason?: string; schema?: unknown }
type Preview = { fingerprint: string; tools: Tool[] }

const path = '/agent/admin/mcp-plugins'
const plugins = ref<Entry[]>([])
const queue = ref<Submission[]>([])
const page = ref(1)
const reviewing = ref<Submission>()
const reviewNote = ref('')
const reviewToken = ref('')
const preview = ref<Preview>()
const previewEndpoint = ref('')
const selected = ref<string[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')
const emptySkill = () => ({ name: '', description: '', instructions: '' })
const form = reactive({ id: '', name: '', description: '', endpoint: '', authMode: 'none', authHeader: '', version: 0,
  personal: false, includeSkill: false, skill: emptySkill() })
const reviewAllowsConfirmation = computed(() => reviewing.value
  ? (reviewing.value.existingConnector ? !!reviewing.value.personal : !reviewing.value.marketplace)
  : form.personal)

watch([reviewToken, () => form.authMode, () => form.authHeader], () => { preview.value = undefined; selected.value = [] })

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await action() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : 'MCP 插件操作失败' }
  finally { busy.value = false }
}

function reset(plugin?: Entry) {
  reviewing.value = undefined
  reviewNote.value = ''
  reviewToken.value = ''
  Object.assign(form, { id: plugin?.id || '', name: plugin?.name || '', description: plugin?.description || '',
    endpoint: plugin?.endpoint || '', version: plugin?.version || 0, includeSkill: !!plugin?.skill,
    authMode: plugin?.authMode || 'none', authHeader: plugin?.authHeader || '',
    personal: !!plugin?.personal,
    skill: plugin?.skill ? { ...plugin.skill } : emptySkill() })
  preview.value = undefined
  previewEndpoint.value = ''
  selected.value = []
}

async function loadQueue(target = page.value) {
  queue.value = (await request.get<Submission[]>(path + '/submissions', { params: { page: target } })).data
  page.value = target
}

const pageQueue = (target: number) => run(() => loadQueue(target))

async function loadPlugins() {
  plugins.value = (await request.get<Entry[]>(path)).data
}

function reload() {
  return run(async () => { await Promise.all([loadPlugins(), loadQueue()]) })
}

function openReview(submission: Submission) {
  reset()
  reviewing.value = submission
  form.endpoint = submission.endpoint || ''
}

const review = (decision: 'approve' | 'reject') => run(async () => {
  if (!reviewing.value) return
  const needsToolReview = decision === 'approve' && !reviewing.value.builtin && reviewing.value.kind !== 'skill'
  if (needsToolReview && (!preview.value || previewEndpoint.value !== form.endpoint)) return
  const body = needsToolReview ? { fingerprint: preview.value?.fingerprint, toolNames: selected.value,
    ...(reviewToken.value ? { token: reviewToken.value } : {}) } : {}
  await request.post(path + '/submissions/' + encodeURIComponent(reviewing.value.id) + '/review',
    { decision, note: reviewNote.value, ...body }, { timeout: 25000 })
  const target = page.value > 1 && queue.value.length === 1 ? page.value - 1 : page.value
  const label = reviewing.value.kind === 'skill' ? '技能' : '插件'
  reset()
  notice.value = decision === 'approve' ? label + '审核已通过。' : label + '已退回。'
  await Promise.all([loadPlugins(), loadQueue(target)])
})

const inspect = () => run(async () => {
  preview.value = undefined
  selected.value = []
  const token = reviewToken.value
  const auth = reviewing.value?.authMode ?? form.authMode
  const header = reviewing.value?.authHeader ?? (form.authHeader || undefined)
  const result = reviewing.value
    ? await request.post<Preview>(path + '/submissions/' + reviewing.value.id + '/inspect', token ? { token } : {}, { timeout: 25000 })
    : await request.post<Preview>(path + '/inspect', { endpoint: form.endpoint,
      ...(reviewAllowsConfirmation.value ? { allowConfirmed: true } : {}),
      ...(auth !== 'none' ? { authMode: auth, header, token } : {})
    }, { timeout: 25000 })
  if (token !== reviewToken.value) return
  preview.value = result.data
  previewEndpoint.value = form.endpoint
  const prior = plugins.value.find(plugin => plugin.id === form.id)
  selected.value = (prior?.toolNames || []).filter(name => result.data.tools.some(tool => tool.eligible && tool.name === name))
})

const publish = () => run(async () => {
  if (!preview.value || previewEndpoint.value !== form.endpoint) return
  if (!form.id || !form.name || !form.description) throw new Error('请填写标识、名称和用途')
  if (form.includeSkill && Object.values(form.skill).some(value => !value)) {
    throw new Error('请填写流程名称、适用场景和步骤')
  }
  plugins.value = (await request.put<Entry[]>(path + '/' + encodeURIComponent(form.id), {
    name: form.name, description: form.description, endpoint: form.endpoint, expectedVersion: form.version,
    fingerprint: preview.value.fingerprint, toolNames: selected.value, skill: form.includeSkill ? form.skill : null,
    ...(form.authMode !== 'none' ? { authMode: form.authMode, token: reviewToken.value } : {}),
    ...(form.authMode === 'api_key' ? { authHeader: form.authHeader } : {}),
  }, { timeout: 25000 })).data
  reset()
  notice.value = '插件已发布，用户可以在智能助手中启用。'
})

const unpublish = (plugin: Entry) => run(async () => {
  plugins.value = (await request.post<Entry[]>(path + '/' + encodeURIComponent(plugin.id) + '/unpublish', {
    expectedVersion: plugin.version,
  })).data
  if (form.id === plugin.id) reset()
  notice.value = '插件已停用。'
})

onMounted(reload)
defineExpose({ reload })
</script>

<style scoped>
.review-icon { inline-size: 24px; block-size: 24px; object-fit: contain; margin-inline-end: 8px; vertical-align: middle; }

/* 多根组件拿不到 AdminConsole 的 scoped 样式，这里自带一份同风格的面板、按钮和表单。 */
.admin-panel { background: var(--ej-surface); border: 1px solid var(--ej-line); border-radius: 18px; padding: 24px; color: var(--ej-ink); min-width: 0; }
.admin-panel + .admin-panel { margin-top: 20px; }
.admin-panel h2 { margin: 0; font-size: 17px; }
.admin-panel h3 { margin: 0; font-size: 14px; overflow-wrap: anywhere; }
.admin-panel p { margin: 0; font-size: 12px; line-height: 1.8; color: var(--ej-muted); overflow-wrap: anywhere; }
.admin-button { display: inline-flex; align-items: center; justify-content: center; gap: 8px; padding: 9px 16px; border: 1px solid var(--ej-ink); border-radius: 99px; background: var(--ej-surface); color: var(--ej-ink); font: inherit; font-size: 12px; white-space: nowrap; cursor: pointer; transition: transform .18s, box-shadow .18s, background .18s; }
.admin-button:hover:enabled { transform: translateY(-2px); box-shadow: var(--ej-shadow); }
.admin-button.primary { background: var(--ej-ink); color: var(--ej-surface); }
.admin-button.primary:hover:enabled { background: var(--studio-lime); color: var(--ej-on-color); }
.admin-button.danger { border-color: var(--ej-line); color: var(--ej-coral-text); }
.admin-button.danger:hover:enabled { background: var(--studio-coral-soft); color: var(--ej-on-color); border-color: var(--ej-ink); }
.admin-button:disabled { opacity: .4; cursor: not-allowed; }

.mcp-feedback { margin: 0 0 16px !important; padding: 11px 14px; border-radius: 12px; background: var(--studio-lime-soft); color: var(--ej-on-color) !important; font-size: 13px !important; }
.mcp-feedback.error { background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface)); color: var(--ej-coral-text) !important; }
.mcp-section-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 6px; }
.mcp-count { font-size: 11px; color: var(--ej-muted); padding: 3px 9px; border: 1px solid var(--ej-line); border-radius: 99px; white-space: nowrap; }
.mcp-empty { padding: 18px; margin-top: 10px !important; text-align: center; border: 1px dashed var(--ej-line); border-radius: 12px; }
.mcp-row { display: flex; justify-content: space-between; align-items: center; gap: 16px; padding: 14px 0; border-top: 1px solid var(--ej-hairline); }
.mcp-row:first-of-type { margin-top: 8px; }
.mcp-row.active { margin-inline: -12px; padding-inline: 12px; border-radius: 12px; background: var(--studio-lime-soft); }
.mcp-row.active :is(h3, p) { color: var(--ej-on-color); }
.mcp-row.inactive h3 { color: var(--ej-muted); }
.mcp-row-main { display: grid; gap: 4px; min-width: 0; }
.mcp-pill { display: inline-block; margin-right: 6px; padding: 1px 8px; border-radius: 99px; font-size: 11px; background: var(--ej-canvas); border: 1px solid var(--ej-line); color: var(--ej-body); }
.mcp-pill.public { background: var(--ej-accent-soft); border-color: transparent; color: var(--ej-ink); }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px !important; }
.tool-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.tool-chips code { padding: 2px 8px; border-radius: 6px; background: var(--ej-canvas); border: 1px solid var(--ej-hairline); font-size: 11px; color: var(--ej-body); }

.review-queue { padding-bottom: 20px; margin-bottom: 20px; border-bottom: 1px solid var(--ej-line); }
.review-queue .actions { margin-top: 12px; }
.plugin-form fieldset, .tool-list { border: 0; margin: 0; padding: 0; display: grid; gap: 14px; min-width: 0; }
legend { padding: 0; margin-bottom: 14px; font-size: 16px; font-weight: 750; color: var(--ej-ink); }
.plugin-form label { display: grid; gap: 6px; max-width: 40rem; font-size: 13px; font-weight: 600; color: var(--ej-ink); }
.plugin-form input:not([type=checkbox]), .plugin-form textarea {
  width: 100%; box-sizing: border-box; font: inherit; font-size: 13px; font-weight: 400; color: var(--ej-ink);
  background: var(--ej-canvas); padding: 10px 12px; border: 1px solid var(--ej-line); border-radius: 10px; transition: border-color .16s, box-shadow .16s;
}
.plugin-form input:not([type=checkbox]):focus, .plugin-form textarea:focus { outline: none; background: var(--ej-surface); border-color: var(--ej-ink); box-shadow: var(--ej-shadow); }
.plugin-form input:read-only { color: var(--ej-muted); cursor: not-allowed; }
.plugin-form textarea { resize: vertical; line-height: 1.6; }
.plugin-form .skill-toggle { display: inline-flex; align-items: center; gap: 10px; width: fit-content; cursor: pointer; }
.skill-fields { display: grid; gap: 14px; padding: 16px; border-radius: 14px; background: color-mix(in srgb, var(--ej-accent-soft) 40%, var(--ej-surface)); border: 1px solid var(--ej-hairline); }
.review-facts { display: grid; gap: 4px; padding: 14px 16px; border-radius: 12px; background: var(--ej-canvas); border: 1px solid var(--ej-hairline); }
.review-facts p:first-child { color: var(--ej-body); font-size: 13px; }
.skill-details { padding: 12px 14px; border-radius: 12px; border: 1px solid var(--ej-hairline); }
.skill-details summary { cursor: pointer; font-size: 13px; font-weight: 600; }
.skill-details p { margin-top: 8px; }
.skill-instructions { white-space: pre-wrap; color: var(--ej-body) !important; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; }

.tool-list { margin-top: 20px; padding-top: 20px; border-top: 1px solid var(--ej-line); }
.tool-hint { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.tool-hint span { color: var(--ej-ink); font-weight: 600; }
.tool-card { display: grid; grid-template-columns: 18px minmax(0, 1fr); column-gap: 12px; row-gap: 4px; align-items: start; padding: 12px 14px; border: 1px solid var(--ej-line); border-radius: 12px; background: var(--ej-surface); cursor: pointer; overflow-wrap: anywhere; transition: border-color .16s, background .16s; }
.tool-card > input { grid-row: 1 / span 4; margin-top: 2px; }
.tool-card > :not(input) { grid-column: 2; }
.tool-card strong { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; }
.tool-card span { font-size: 12px; color: var(--ej-body); }
.tool-card.checked { border-color: var(--ej-ink); background: color-mix(in srgb, var(--studio-lime-soft) 45%, var(--ej-surface)); }
.tool-card.ineligible { cursor: not-allowed; background: var(--ej-canvas); }
.tool-card.ineligible strong { color: var(--ej-muted); }
.tool-card .tool-reason { width: fit-content; padding: 1px 8px; border-radius: 99px; font-size: 11px; color: var(--ej-coral-text); background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface)); }
.tool-card details summary { cursor: pointer; font-size: 12px; color: var(--ej-muted); }
.tool-list pre { overflow: auto; max-height: 14rem; margin: 8px 0 0; padding: 10px 12px; border-radius: 8px; background: var(--ej-canvas); font-size: 11px; line-height: 1.6; color: var(--ej-body); }
.tool-list > .admin-button { justify-self: start; }

@media (max-width: 760px) {
  .admin-panel { padding: 18px; }
  .mcp-row { flex-direction: column; align-items: flex-start; }
}
@media (prefers-reduced-motion: reduce) { .admin-button { transition: none; } }
</style>

<template>
  <section class="admin-panel">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <form class="plugin-form" @submit.prevent="inspect">
      <fieldset :disabled="busy">
        <legend>{{ form.version ? '发布新版本' : '登记 MCP 服务' }}</legend>
        <label>插件标识 <input v-model.trim="form.id" required pattern="[a-z][a-z0-9_]{0,39}" maxlength="40" :readonly="!!form.version"></label>
        <label>名称 <input v-model.trim="form.name" required maxlength="80"></label>
        <label>用途 <input v-model.trim="form.description" required maxlength="240"></label>
        <label>MCP 地址 <input v-model.trim="form.endpoint" type="url" required maxlength="512"></label>
        <label class="skill-toggle"><input v-model="form.includeSkill" type="checkbox"> 附带工作流程（Skill）</label>
        <template v-if="form.includeSkill">
          <label>流程名称 <input v-model.trim="form.skill.name" required maxlength="80"></label>
          <label>适用场景 <input v-model.trim="form.skill.description" required maxlength="240"></label>
          <label>流程步骤 <textarea v-model.trim="form.skill.instructions" required maxlength="1600" rows="5"></textarea></label>
        </template>
        <div class="actions">
          <button class="admin-button" type="submit">读取工具</button>
          <button v-if="form.version" class="admin-button" type="button" @click="reset()">登记另一个插件</button>
        </div>
      </fieldset>
    </form>
    <fieldset v-if="preview" :disabled="busy" class="tool-list">
      <legend>选择可发布的工具</legend>
      <p>仅发布你信任服务提供方的只读工具。工具声明供审核使用。</p>
      <p v-if="!preview.tools.length">服务没有返回工具。</p>
      <label v-for="(tool, index) in preview.tools" :key="index">
        <input v-model="selected" type="checkbox" :value="tool.name" :disabled="!tool.eligible">
        <strong>{{ tool.name }}</strong>
        <span>{{ tool.description }}</span>
        <span v-if="tool.reason">{{ tool.reason }}</span>
        <details v-if="tool.schema">
          <summary>查看参数</summary>
          <pre>{{ JSON.stringify(tool.schema, null, 2) }}</pre>
        </details>
      </label>
      <button class="admin-button primary" :disabled="!selected.length || selected.length > 16 || previewEndpoint !== form.endpoint"
              type="button" @click="publish">发布所选工具</button>
    </fieldset>
  </section>
  <section class="admin-panel published-plugins">
    <h2>插件目录</h2>
    <p v-if="!plugins.length">暂无已登记插件。</p>
    <article v-for="plugin in plugins" :key="plugin.id">
      <div>
        <h3>{{ plugin.name }}</h3>
        <p>{{ plugin.id }} · 第 {{ plugin.version }} 版 · {{ plugin.published ? '已发布' : '已下架' }}</p>
        <p>{{ plugin.toolNames.join('、') }}</p>
        <p v-if="plugin.skill">工作流程 · {{ plugin.skill.name }}</p>
      </div>
      <div class="actions">
        <button class="admin-button" :disabled="busy" @click="reset(plugin)">编辑</button>
        <button v-if="plugin.published" class="admin-button" :disabled="busy" @click="unpublish(plugin)">下架</button>
      </div>
    </article>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import request from '@/utils/request'

type Skill = { name: string; description: string; instructions: string }
type Entry = { id: string; name: string; description: string; endpoint: string; version: number;
  published: boolean; toolNames: string[]; skill?: Skill }
type Tool = { name: string; description: string; eligible: boolean; reason?: string; schema?: unknown }
type Preview = { fingerprint: string; tools: Tool[] }

const path = '/agent/admin/mcp-plugins'
const plugins = ref<Entry[]>([])
const preview = ref<Preview>()
const previewEndpoint = ref('')
const selected = ref<string[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')
const emptySkill = () => ({ name: '', description: '', instructions: '' })
const form = reactive({ id: '', name: '', description: '', endpoint: '', version: 0,
  includeSkill: false, skill: emptySkill() })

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
  Object.assign(form, { id: plugin?.id || '', name: plugin?.name || '', description: plugin?.description || '',
    endpoint: plugin?.endpoint || '', version: plugin?.version || 0, includeSkill: !!plugin?.skill,
    skill: plugin?.skill ? { ...plugin.skill } : emptySkill() })
  preview.value = undefined
  previewEndpoint.value = ''
  selected.value = []
}

function reload() {
  return run(async () => { plugins.value = (await request.get<Entry[]>(path)).data })
}

const inspect = () => run(async () => {
  preview.value = undefined
  selected.value = []
  const result = await request.post<Preview>(path + '/inspect', { endpoint: form.endpoint }, { timeout: 25000 })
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
  }, { timeout: 25000 })).data
  reset()
  notice.value = '插件已发布，用户可以在智能助手中启用。'
})

const unpublish = (plugin: Entry) => run(async () => {
  plugins.value = (await request.post<Entry[]>(path + '/' + encodeURIComponent(plugin.id) + '/unpublish', {
    expectedVersion: plugin.version,
  })).data
  if (form.id === plugin.id) reset()
  notice.value = '插件已下架。'
})

onMounted(reload)
defineExpose({ reload })
</script>

<style scoped>
.plugin-form fieldset, .tool-list { border: 0; padding: 0; display: grid; gap: .8rem; min-width: 0; }
.plugin-form label { display: grid; gap: .25rem; max-width: 38rem; }
.plugin-form input:not([type=checkbox]), .plugin-form textarea {
  background: transparent; color: inherit; padding: .6rem .75rem; border: 1px solid currentColor; border-radius: .4rem;
}
.plugin-form .skill-toggle { display: flex; align-items: center; gap: .5rem; }
.plugin-form textarea { font: inherit; resize: vertical; }
legend { font-size: 1.1rem; font-weight: 650; margin-bottom: .75rem; }
.tool-list { margin-top: 1.25rem; }
.tool-list label { display: block; overflow-wrap: anywhere; }
.tool-list label span { display: block; margin-left: 1.5rem; }
.tool-list pre { overflow: auto; max-height: 14rem; }
.actions { display: flex; gap: .5rem; flex-wrap: wrap; }
.published-plugins { margin-top: 1rem; }
.published-plugins article { display: flex; justify-content: space-between; align-items: center; gap: 1rem; margin-top: 1rem; border-top: 1px solid currentColor; padding-top: .75rem; }
</style>

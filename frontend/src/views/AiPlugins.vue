<template>
  <main class="plugins-page">
    <RouterLink to="/ai-chat" class="back-link">← 返回智能助手</RouterLink>
    <h1>AI 插件</h1>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading" role="status">正在加载插件…</p>
    <section v-for="plugin in plugins" :key="plugin.id" class="plugin-card">
      <h2>{{ plugin.name }}</h2>
      <p>{{ plugin.description }}</p>
      <p v-if="plugin.skill"><strong>{{ plugin.skill.name }}</strong> · {{ plugin.skill.description }}</p>
      <p v-if="!plugin.available">站点尚未配置 GitHub 连接。</p>
      <template v-else>
        <p v-if="plugin.id === 'github'">{{ plugin.connected ? '已连接 GitHub' : '未连接 GitHub' }}</p>
        <p v-else>远程 MCP · 第 {{ plugin.version }} 版</p>
        <div class="actions">
          <button :disabled="busy" @click="toggle(plugin)">{{ plugin.enabled ? '停用' : '启用' }}</button>
          <button v-if="plugin.id === 'github' && plugin.enabled" :disabled="busy" @click="connect">
            {{ plugin.connected ? '重新授权' : '连接 GitHub' }}
          </button>
          <button v-if="plugin.id === 'github' && plugin.connected" :disabled="busy" @click="disconnect">解除连接</button>
        </div>
      </template>
    </section>
  </main>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import request from '@/utils/request'

type Plugin = {
  id: string
  version?: string
  name: string
  description: string
  skill?: { name: string; description: string }
  available: boolean
  enabled: boolean
  connected: boolean
}

const router = useRouter()
const plugins = ref<Plugin[]>([])
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const notice = ref('')
const pluginUrl = '/agent/plugins/github'

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await action() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '插件操作失败，请稍后重试' }
  finally { busy.value = false }
}

const toggle = (plugin: Plugin) => run(async () => {
  const endpoint = '/agent/plugins/' + encodeURIComponent(plugin.id)
  plugins.value = (await request.put<Plugin[]>(endpoint, { enabled: !plugin.enabled })).data
})
const connect = () => run(async () => {
  const { data } = await request.post<{ authorizationUrl: string }>(pluginUrl + '/oauth/start')
  const target = new URL(data.authorizationUrl)
  if (target.origin !== 'https://github.com' || target.pathname !== '/login/oauth/authorize') {
    throw new Error('GitHub 授权地址无效')
  }
  window.location.assign(target.href)
})
const disconnect = () => run(async () => {
  plugins.value = (await request.delete<Plugin[]>(pluginUrl + '/connection')).data
})

onMounted(async () => {
  if (router.currentRoute.value.name === 'AiPluginCallback') {
    const query = new URLSearchParams(window.location.search)
    const code = query.get('code')
    const state = query.get('state')
    window.history.replaceState(window.history.state, '', window.location.pathname)
    await run(async () => {
      if (!code || !state) throw new Error('GitHub 授权未完成，请重新连接')
      plugins.value = (await request.post<Plugin[]>(pluginUrl + '/oauth/finish', { code, state })).data
      notice.value = 'GitHub 已连接'
    })
    // The app keys route views by path. Keep the callback result visible here.
    // The URL has already been cleared of the authorization code and state.
  }
  if (!plugins.value.length) {
    const callbackError = error.value
    await run(async () => { plugins.value = (await request.get<Plugin[]>('/agent/plugins')).data })
    if (callbackError) error.value = callbackError
  }
  loading.value = false
})
</script>

<style scoped>
.plugins-page { width: min(100% - 2rem, 46rem); margin: 2rem auto; }
h1 { margin: 1rem 0; }
.back-link { color: inherit; }
.plugin-card { border: 1px solid currentColor; border-radius: 1rem; padding: 1.25rem; }
.plugin-card h2 { margin-top: 0; }
.actions { display: flex; flex-wrap: wrap; gap: .6rem; }
.actions button { color: inherit; background: transparent; border: 1px solid currentColor; border-radius: .5rem; padding: .55rem .85rem; cursor: pointer; }
.actions button:disabled { opacity: .6; cursor: default; }
.error { color: var(--el-color-danger); }
</style>

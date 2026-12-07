<template>
  <div class="plugins-shell">
    <main class="plugins-page">
      <div class="plugins-topbar">
        <RouterLink to="/ai-chat" class="back-link">← 返回智能助手</RouterLink>
      </div>

      <header class="plugins-header">
        <div class="plugins-heading">
          <h1>AI 插件</h1>
          <p>管理已添加的外部工具与工作流程（Skill）。启用后，智能助手可在对话中按需调用。</p>
        </div>
        <RouterLink to="/growth-shop?tab=plugins" class="studio-btn primary">去硬币商城添加插件 ↗</RouterLink>
      </header>

      <p v-if="error" role="alert" class="feedback-banner error">{{ error }}</p>
      <p v-if="notice" role="status" class="feedback-banner notice">{{ notice }}</p>

      <ContentState v-if="loading" kind="loading" title="正在加载插件…" />
      <ContentState
        v-else-if="!error && !plugins.length"
        kind="empty"
        title="你还没有添加插件。"
        description="可以先去硬币商城浏览公开插件，或在下方提交自己的只读 MCP 服务。"
      >
        <RouterLink to="/growth-shop?tab=plugins" class="studio-btn primary">浏览硬币商城 ↗</RouterLink>
      </ContentState>

      <div v-else-if="plugins.length" class="plugin-grid">
        <section
          v-for="plugin in plugins"
          :key="plugin.id"
          class="plugin-card"
          :class="{ enabled: plugin.available && plugin.enabled, unavailable: !plugin.available }"
        >
          <div class="plugin-card-head">
            <div class="plugin-title-group">
              <h2>{{ plugin.name }}</h2>
              <span v-if="!plugin.available" class="status-badge warn">未配置</span>
              <span v-else class="status-badge" :class="plugin.enabled ? 'active' : 'muted'">
                {{ plugin.enabled ? '已启用' : '未启用' }}
              </span>
            </div>
            <p v-if="plugin.available && plugin.id === 'github'" class="plugin-meta" :class="{ connected: plugin.connected }">
              {{ plugin.connected ? '已连接 GitHub' : '未连接 GitHub' }}
            </p>
            <p v-else-if="plugin.available" class="plugin-meta">远程 MCP · 第 {{ plugin.version }} 版</p>
          </div>

          <p class="plugin-desc">{{ plugin.description }}</p>

          <div v-if="plugin.skill" class="plugin-skill">
            <span class="skill-kicker">内置工作流程</span>
            <p class="skill-line">
              <strong>{{ plugin.skill.name }}</strong>
              <span class="skill-sep" aria-hidden="true">·</span>
              <span>{{ plugin.skill.description }}</span>
            </p>
          </div>

          <p v-if="!plugin.available" class="unavailable-note">站点尚未配置 GitHub 连接。</p>

          <div v-else class="actions">
            <button
              type="button"
              class="studio-btn"
              :class="plugin.enabled ? 'secondary' : 'primary'"
              :disabled="busy"
              @click="toggle(plugin)"
            >
              {{ plugin.enabled ? '停用' : '启用' }}
            </button>
            <button
              v-if="plugin.id === 'github' && plugin.enabled"
              type="button"
              class="studio-btn"
              :class="plugin.connected ? 'secondary' : 'ink'"
              :disabled="busy"
              @click="connect"
            >
              {{ plugin.connected ? '重新授权' : '连接 GitHub' }}
            </button>
            <button
              v-if="plugin.id === 'github' && plugin.connected"
              type="button"
              class="studio-btn danger"
              :disabled="busy"
              @click="disconnect"
            >
              解除连接
            </button>
          </div>
        </section>
      </div>

      <PluginSubmissionForm />
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import request from '@/utils/request'
import ContentState from '@/components/ContentState.vue'
import PluginSubmissionForm from '@/components/PluginSubmissionForm.vue'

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
.plugins-shell {
  min-height: 100vh;
  padding-top: var(--ej-header-height);
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-family: var(--ej-font);
}

.plugins-page {
  max-width: 1040px;
  margin: 0 auto;
  padding: 28px 28px 80px;
}

.plugins-topbar {
  margin-bottom: 18px;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--ej-muted);
  font-size: 13px;
  font-weight: 500;
  text-decoration: none;
  transition: color 180ms ease;
}

.back-link:hover {
  color: var(--ej-ink);
}

.plugins-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
  margin-bottom: 28px;
}

.plugins-heading h1 {
  margin: 0 0 8px;
  font-size: clamp(26px, 3vw, 34px);
  font-weight: 850;
  letter-spacing: -0.04em;
  color: var(--ej-ink);
}

.plugins-heading h1::before {
  content: '✳';
  color: var(--studio-coral);
  margin-right: 10px;
  font-size: 0.92em;
}

.plugins-heading p {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--ej-muted);
}

.feedback-banner {
  margin: 0 0 18px;
  padding: 13px 16px;
  border-radius: 14px;
  font-size: 13px;
  line-height: 1.6;
  border: 1px solid var(--ej-line);
}

.feedback-banner.notice {
  background: var(--studio-lime-soft);
  border-color: var(--ej-ink);
  color: var(--ej-on-color);
}

.feedback-banner.error {
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  border-color: color-mix(in srgb, var(--ej-coral-text) 45%, var(--ej-line));
  color: var(--ej-coral-text);
}

.plugin-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(min(100%, 420px), 1fr));
  gap: 20px;
}

.plugin-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 22px 24px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: var(--ej-radius);
  box-shadow: var(--ej-shadow);
  transition: transform 240ms var(--studio-spring), box-shadow 240ms ease;
}

.plugin-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--ej-shadow-lift);
}

.plugin-card.unavailable {
  border-color: var(--ej-line);
  opacity: 0.85;
}

.plugin-card-head {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.plugin-title-group {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.plugin-card h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 750;
  letter-spacing: -0.02em;
  color: var(--ej-ink);
  overflow-wrap: anywhere;
}

.status-badge {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 650;
  border: 1px solid var(--ej-line);
  white-space: nowrap;
}

.status-badge.active {
  background: var(--studio-lime-soft);
  border-color: var(--ej-ink);
  color: var(--ej-on-color);
}

.status-badge.muted {
  background: var(--ej-canvas);
  color: var(--ej-muted);
}

.status-badge.warn {
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  color: var(--ej-coral-text);
  border-color: color-mix(in srgb, var(--ej-coral-text) 35%, var(--ej-line));
}

.plugin-meta {
  margin: 0;
  font-size: 12px;
  color: var(--ej-muted);
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.plugin-meta.connected {
  color: var(--ej-ink);
  font-weight: 600;
}

.plugin-desc {
  margin: 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--ej-body);
  overflow-wrap: anywhere;
}

.plugin-skill {
  padding: 12px 14px;
  border-radius: 12px;
  background: color-mix(in srgb, var(--ej-accent-soft) 55%, var(--ej-surface));
  border: 1px solid var(--ej-hairline);
}

.skill-kicker {
  display: inline-block;
  margin-bottom: 4px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--ej-accent);
}

.skill-line {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--ej-body);
  overflow-wrap: anywhere;
}

.skill-line strong {
  color: var(--ej-ink);
}

.skill-sep {
  margin: 0 6px;
  color: var(--ej-muted);
}

.unavailable-note {
  margin: 0;
  padding: 10px 12px;
  border-radius: 10px;
  background: var(--ej-canvas);
  border: 1px dashed var(--ej-line);
  font-size: 13px;
  color: var(--ej-muted);
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px solid var(--ej-hairline);
}

.studio-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 9px 18px;
  border-radius: 999px;
  border: 1px solid var(--ej-ink);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  text-decoration: none;
  cursor: pointer;
  white-space: nowrap;
  transition: background 180ms ease, color 180ms ease, transform 220ms var(--studio-spring), box-shadow 220ms ease;
}

.studio-btn.primary {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font-weight: 700;
}

.studio-btn.ink {
  background: var(--ej-ink);
  color: var(--ej-surface);
}

.studio-btn.secondary {
  background: var(--ej-surface);
  color: var(--ej-ink);
}

.studio-btn.danger {
  border-color: var(--ej-line);
  color: var(--ej-coral-text);
  background: transparent;
}

.studio-btn:hover:not(:disabled) {
  transform: translateY(-2px);
  box-shadow: var(--ej-shadow);
}

.studio-btn.ink:hover:not(:disabled),
.studio-btn.secondary:hover:not(:disabled) {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}

.studio-btn.danger:hover:not(:disabled) {
  background: var(--studio-coral-soft);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}

.studio-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
  transform: none;
  box-shadow: none;
}

@media (max-width: 720px) {
  .plugins-page {
    padding: 20px 16px 60px;
  }

  .plugins-header {
    flex-direction: column;
    align-items: flex-start;
  }

  .plugin-card {
    padding: 18px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .plugin-card,
  .studio-btn {
    transition: none;
  }

  .plugin-card:hover,
  .studio-btn:hover:not(:disabled) {
    transform: none;
  }
}
</style>

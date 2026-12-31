<template>
  <section class="admin-panel cap-panel">
    <p v-if="error" role="alert" class="cap-feedback error">{{ error }}</p>
    <p v-if="notice" role="status" class="cap-feedback">{{ notice }}</p>

    <div class="cap-intro">
      <div>
        <h2>全局工具能力开关</h2>
        <p>关闭某个能力标签后，对应的工具将立即从大模型菜单中隐藏，并在执行前被服务端拦截。若服务端环境变量未开启某项能力，无法在控制台强制打开。</p>
      </div>
    </div>

    <ContentState v-if="loading" kind="loading" title="正在加载能力开关…" />
    <div v-else class="cap-list">
      <article v-for="item in items" :key="item.key" class="cap-card" :class="{ disabled: !item.effectiveEnabled }">
        <div class="cap-main">
          <div class="cap-title-row">
            <h3>{{ item.label }}</h3>
            <code class="cap-key">{{ item.key }}</code>
            <span class="cap-pill" :class="'vis-' + item.visibility">{{ visibilityLabels[item.visibility] || item.visibility }}</span>
            <span v-if="!item.envEnabled" class="cap-pill warn">服务端未配置</span>
            <span v-else-if="!item.enabled" class="cap-pill off">已禁用</span>
            <span v-else-if="!item.effectiveEnabled" class="cap-pill warn">受私有总开关影响</span>
            <span v-else class="cap-pill on">运行中</span>
          </div>
          <p class="cap-desc">{{ item.description }}</p>
          <div v-if="item.tools.length" class="cap-tools">
            <span class="cap-tools-label">受控工具：</span>
            <span v-for="tool in item.tools" :key="tool.name" class="cap-tool-chip" :title="tool.name">{{ tool.label }}</span>
          </div>
        </div>
        <div class="cap-actions">
          <button
            type="button"
            class="admin-button"
            :class="{ primary: !item.enabled && item.envEnabled, danger: item.enabled && item.envEnabled }"
            :disabled="busy === item.key || !item.envEnabled"
            :aria-pressed="item.enabled"
            @click="toggle(item)"
          >
            {{ busy === item.key ? '处理中…' : item.enabled ? '禁用能力' : '启用能力' }}
          </button>
        </div>
      </article>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import request from '@/utils/request'
import { errorMessage } from '@/utils/feedback'
import ContentState from '@/components/ContentState.vue'

type CapabilityItem = {
  key: string
  label: string
  description: string
  visibility: 'public' | 'run_only' | 'private'
  envEnabled: boolean
  enabled: boolean
  effectiveEnabled: boolean
  tools: { name: string; label: string }[]
}

const visibilityLabels: Record<string, string> = {
  public: '公开',
  run_only: '仅本轮',
  private: '私有',
}

const items = ref<CapabilityItem[]>([])
const loading = ref(true)
const busy = ref('')
const error = ref('')
const notice = ref('')

async function reload() {
  loading.value = !items.value.length
  error.value = ''
  try {
    const res = await request.get<CapabilityItem[]>('/agent/admin/capabilities')
    items.value = Array.isArray(res.data) ? res.data : []
  } catch (cause) {
    error.value = errorMessage(cause, '能力开关加载失败')
  } finally {
    loading.value = false
  }
}

async function toggle(item: CapabilityItem) {
  if (busy.value || !item.envEnabled) return
  busy.value = item.key
  error.value = ''
  notice.value = ''
  const next = !item.enabled
  try {
    const res = await request.put<CapabilityItem[]>('/agent/admin/capabilities/' + encodeURIComponent(item.key), { enabled: next })
    items.value = Array.isArray(res.data) ? res.data : items.value
    notice.value = `已${next ? '启用' : '禁用'}「${item.label}」，新对话将在 2 秒内全局生效。`
  } catch (cause) {
    error.value = errorMessage(cause, '更新能力开关失败')
  } finally {
    busy.value = ''
  }
}

onMounted(reload)
defineExpose({ reload })
</script>

<style scoped>
.cap-panel {
  display: grid;
  gap: 18px;
}

.cap-intro h2 {
  margin: 0 0 6px;
  font-size: 17px;
  font-weight: 700;
  color: var(--ej-ink);
}

.cap-intro p {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--ej-muted);
}

.cap-feedback {
  margin: 0;
  padding: 11px 14px;
  border-radius: 12px;
  font-size: 13px;
  border: 1px solid color-mix(in srgb, #4f7a28 32%, var(--ej-line));
  background: color-mix(in srgb, var(--studio-lime-soft) 65%, var(--ej-surface));
  color: var(--ej-on-color);
}

.cap-feedback.error {
  border-color: color-mix(in srgb, var(--ej-coral-text) 40%, var(--ej-line));
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  color: var(--ej-coral-text);
}

.cap-list {
  display: grid;
  gap: 12px;
}

.cap-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 18px;
  border-radius: 14px;
  border: 1px solid var(--ej-hairline);
  background: var(--ej-surface);
  transition: border-color 150ms ease, background 150ms ease;
}

.cap-card:hover {
  border-color: var(--ej-line);
}

.cap-card.disabled {
  background: color-mix(in srgb, var(--ej-canvas) 70%, var(--ej-surface));
}

.cap-main {
  flex: 1;
  min-width: 0;
}

.cap-title-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.cap-title-row h3 {
  margin: 0;
  font-size: 15px;
  font-weight: 650;
  color: var(--ej-ink);
}

.cap-key {
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  font-size: 11.5px;
  color: var(--ej-muted);
}

.cap-pill {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  border: 1px solid transparent;
}

.cap-pill.vis-public {
  background: color-mix(in srgb, #dff1f3 var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #146a74 var(--ej-shade), var(--ej-ink));
}

.cap-pill.vis-run_only {
  background: color-mix(in srgb, #ebe5ff var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #5336d6 var(--ej-shade), var(--ej-ink));
}

.cap-pill.vis-private {
  background: var(--ej-canvas);
  border-color: var(--ej-hairline);
  color: var(--ej-muted);
}

.cap-pill.on {
  background: color-mix(in srgb, var(--studio-lime-soft) 72%, var(--ej-surface));
  color: var(--ej-on-color);
  border-color: color-mix(in srgb, #4f7a28 32%, var(--ej-line));
}

.cap-pill.off {
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  color: var(--ej-coral-text);
  border-color: color-mix(in srgb, var(--ej-coral-text) 35%, var(--ej-line));
}

.cap-pill.warn {
  background: color-mix(in srgb, #f6e7c8 var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #8c5a08 var(--ej-shade), var(--ej-ink));
}

.cap-desc {
  margin: 6px 0 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ej-muted);
}

.cap-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}

.cap-tools-label {
  font-size: 12px;
  color: var(--ej-muted);
}

.cap-tool-chip {
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  font-size: 11.5px;
  color: var(--ej-body);
}

.cap-actions {
  flex-shrink: 0;
}

@media (max-width: 720px) {
  .cap-card {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>

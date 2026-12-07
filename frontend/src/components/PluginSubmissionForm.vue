<template>
  <section class="submission-panel">
    <div class="submission-head">
      <div>
        <span class="submission-eyebrow">自定义接入</span>
        <h2>我的插件提交</h2>
        <p class="submission-subtitle">提交自己的只读 MCP 服务，审核通过后可自用或公开上架到硬币商城。</p>
      </div>
    </div>

    <p v-if="error" role="alert" class="feedback-banner error">{{ error }}</p>
    <p v-if="notice" role="status" class="feedback-banner notice">{{ notice }}</p>

    <details ref="entry" class="submit-drawer">
      <summary class="submit-trigger">提交插件</summary>
      <form class="submit-form" @submit.prevent="submit">
        <fieldset :disabled="busy">
          <div class="import-box">
            <label class="field">
              <span class="field-label">上传 JSON 插件配置（可选）</span>
              <input type="file" accept=".json,application/json" class="file-input" @change="importConfig">
              <small>可导入 name、description、endpoint 和可选的 skill。发布方式在这里选择。</small>
            </label>
          </div>

          <div class="field-grid">
            <label class="field">
              <span class="field-label">插件名称</span>
              <input v-model.trim="form.name" required maxlength="80" placeholder="例如：团队文档检索">
            </label>
            <label class="field">
              <span class="field-label">发布方式</span>
              <select v-model="form.visibility">
                <option value="private">仅自己使用</option>
                <option value="public">公开到硬币商城</option>
              </select>
            </label>
          </div>

          <label class="field">
            <span class="field-label">用途简介</span>
            <textarea v-model.trim="form.description" required maxlength="240" rows="2" placeholder="说明插件适合解决什么问题"></textarea>
          </label>

          <label class="field">
            <span class="field-label">MCP 服务地址</span>
            <input v-model.trim="form.endpoint" type="url" required maxlength="512" placeholder="https://…">
          </label>

          <div v-if="form.visibility === 'public'" class="sub-section">
            <p class="sub-section-title">硬币商城展示信息</p>
            <div class="field-grid">
              <label class="field">
                <span class="field-label">商城分类</span>
                <input v-model.trim="form.category" required maxlength="40" placeholder="例如：开发工具">
              </label>
              <label class="field">
                <span class="field-label">价格（硬币）</span>
                <input v-model.number="form.coinPrice" type="number" required min="0" max="100000" step="1">
                <small>填 0 可免费添加。</small>
              </label>
            </div>
            <label class="field">
              <span class="field-label">使用示例</span>
              <textarea v-model.trim="form.example" rows="2" required maxlength="500" placeholder="展示一句用户在对话中可以直接提问的示例"></textarea>
            </label>
          </div>

          <label class="check">
            <input v-model="form.includeSkill" type="checkbox">
            <span>附带工作流程（Skill）</span>
          </label>

          <div v-if="form.includeSkill" class="sub-section">
            <p class="sub-section-title">工作流程定义</p>
            <div class="field-grid">
              <label class="field">
                <span class="field-label">流程名称</span>
                <input v-model.trim="form.skill.name" required maxlength="80" placeholder="例如：项目周报整理">
              </label>
              <label class="field">
                <span class="field-label">适用场景</span>
                <input v-model.trim="form.skill.description" required maxlength="240" placeholder="告诉助手什么时候加载该流程">
              </label>
            </div>
            <label class="field">
              <span class="field-label">流程步骤</span>
              <textarea v-model.trim="form.skill.instructions" required maxlength="1600" rows="5" placeholder="按步骤写出调用工具和整理输出的要求"></textarea>
            </label>
          </div>

          <div class="form-footer">
            <button type="submit" class="submit-btn-primary">{{ busy ? '正在提交…' : '提交审核' }}</button>
          </div>
        </fieldset>
      </form>
    </details>

    <ul v-if="submissions.length" class="submission-list">
      <li v-for="item in submissions" :key="item.id" class="submission-item">
        <div class="submission-row">
          <strong>{{ item.name }}</strong>
          <span class="status-pill" :class="item.status">{{ item.marketplace ? '公开上架' : '仅自己使用' }} · {{ statusLabels[item.status] }}</span>
        </div>
        <p v-if="item.reviewNote" class="review-note">{{ item.reviewNote }}</p>
      </li>
    </ul>
    <p v-else class="empty-hint">暂无提交记录，点击上方「提交插件」发起审核。</p>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import request from '@/utils/request'
import { errorMessage } from '@/utils/feedback'

type Submission = { id: string; name: string; status: 'pending' | 'approved' | 'rejected';
  marketplace?: object | null; reviewNote?: string }

const statusLabels = { pending: '待审核', approved: '审核通过', rejected: '未通过' }
const path = '/agent/plugins/submissions'
const initial = () => ({ name: '', description: '', endpoint: '', visibility: 'private', category: '', example: '',
  coinPrice: 0, includeSkill: false, skill: { name: '', description: '', instructions: '' } })
const form = reactive(initial())
const submissions = ref<Submission[]>([])
const entry = ref<HTMLDetailsElement>()
const busy = ref(false)
const error = ref('')
const notice = ref('')

async function importConfig(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  error.value = ''
  try {
    if (file.size > 32_768) throw new Error('JSON 配置不能超过 32 KB')
    const config = JSON.parse(await file.text())
    if (!config || typeof config !== 'object' ||
        !['name', 'description', 'endpoint'].every(key => typeof config[key] === 'string' && config[key].trim())) {
      throw new Error('JSON 配置需要包含 name、description 和 endpoint')
    }
    const skill = config.skill
    if (skill != null && (!skill || typeof skill !== 'object' ||
        !['name', 'description', 'instructions'].every(key => typeof skill[key] === 'string' && skill[key].trim()))) {
      throw new Error('skill 需要包含 name、description 和 instructions')
    }
    form.name = config.name.trim()
    form.description = config.description.trim()
    form.endpoint = config.endpoint.trim()
    form.includeSkill = skill != null
    form.skill = skill ? { name: skill.name.trim(), description: skill.description.trim(),
      instructions: skill.instructions.trim() } : initial().skill
  } catch (cause) {
    error.value = cause instanceof SyntaxError ? '无法读取 JSON 配置' : errorMessage(cause, '插件配置导入失败')
  }
}

async function load() {
  try {
    submissions.value = (await request.get<Submission[]>(path)).data
  } catch (cause) {
    error.value = errorMessage(cause, '提交记录加载失败')
  }
}

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await request.post(path, {
      name: form.name, description: form.description, endpoint: form.endpoint,
      skill: form.includeSkill ? form.skill : null,
      marketplace: form.visibility === 'public' ? {
        category: form.category, example: form.example, coinPrice: form.coinPrice,
      } : null,
    })
    Object.assign(form, initial())
    if (entry.value) entry.value.open = false
    notice.value = '已提交审核。'
    await load()
  } catch (cause) {
    error.value = errorMessage(cause, '插件提交失败')
  } finally {
    busy.value = false
  }
}

onMounted(load)
</script>

<style scoped>
.submission-panel {
  margin-top: 32px;
  padding: 24px 26px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: var(--ej-radius);
  box-shadow: var(--ej-shadow);
}

.submission-head {
  margin-bottom: 18px;
}

.submission-eyebrow {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ej-muted);
}

.submission-head h2 {
  margin: 6px 0 6px;
  font-size: 20px;
  font-weight: 800;
  letter-spacing: -0.02em;
  color: var(--ej-ink);
}

.submission-subtitle {
  margin: 0;
  font-size: 13px;
  line-height: 1.65;
  color: var(--ej-muted);
}

.feedback-banner {
  margin: 0 0 16px;
  padding: 12px 15px;
  border-radius: 12px;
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

.submit-drawer {
  margin-bottom: 18px;
}

.submit-trigger {
  list-style: none;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 9px 18px;
  border: 1px solid var(--ej-ink);
  border-radius: 999px;
  background: var(--ej-ink);
  color: var(--ej-surface);
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
  user-select: none;
  transition: background 180ms ease, color 180ms ease, transform 220ms var(--studio-spring), box-shadow 220ms ease;
}

.submit-trigger::-webkit-details-marker {
  display: none;
}

.submit-trigger::after {
  content: '＋';
  font-size: 14px;
  line-height: 1;
}

.submit-drawer[open] .submit-trigger {
  background: var(--ej-canvas);
  color: var(--ej-ink);
}

.submit-drawer[open] .submit-trigger::after {
  content: '−';
}

.submit-trigger:hover {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  transform: translateY(-2px);
  box-shadow: var(--ej-shadow);
}

.submit-form {
  margin-top: 18px;
  padding-top: 18px;
  border-top: 1px solid var(--ej-hairline);
}

fieldset {
  border: 0;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 16px;
}

.import-box {
  padding: 14px 16px;
  border-radius: 14px;
  background: var(--ej-canvas);
  border: 1px dashed var(--ej-line);
}

.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.field {
  display: grid;
  gap: 6px;
  min-width: 0;
}

.field-label {
  font-size: 13px;
  font-weight: 650;
  color: var(--ej-ink);
}

.field small {
  font-size: 12px;
  line-height: 1.5;
  color: var(--ej-muted);
}

.field input:not([type="checkbox"]):not([type="file"]),
.field textarea,
.field select {
  width: 100%;
  box-sizing: border-box;
  font: inherit;
  font-size: 13px;
  color: var(--ej-ink);
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
  border-radius: 12px;
  padding: 10px 12px;
  transition: border-color 160ms ease, box-shadow 180ms ease, background 160ms ease;
}

.field textarea {
  resize: vertical;
  line-height: 1.6;
}

.field input:not([type="checkbox"]):not([type="file"]):focus,
.field textarea:focus,
.field select:focus {
  outline: none;
  background: var(--ej-surface);
  border-color: var(--ej-ink);
  box-shadow: var(--ej-shadow);
}

.file-input {
  font: inherit;
  font-size: 12px;
  color: var(--ej-body);
}

.file-input::file-selector-button {
  margin-right: 10px;
  padding: 6px 12px;
  border: 1px solid var(--ej-ink);
  border-radius: 999px;
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.file-input::file-selector-button:hover {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}

.sub-section {
  display: grid;
  gap: 14px;
  padding: 16px 18px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--ej-canvas) 75%, var(--ej-surface));
  border: 1px solid var(--ej-hairline);
}

.sub-section-title {
  margin: 0;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--ej-muted);
}

.check {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  width: fit-content;
  font-size: 13px;
  font-weight: 600;
  color: var(--ej-ink);
  cursor: pointer;
}

.form-footer {
  display: flex;
  justify-content: flex-start;
  padding-top: 4px;
}

.submit-btn-primary {
  padding: 10px 22px;
  border: 1px solid var(--ej-ink);
  border-radius: 999px;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font: inherit;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
  transition: transform 200ms var(--studio-spring), box-shadow 200ms ease;
}

.submit-btn-primary:hover:not(:disabled) {
  transform: translateY(-2px);
  box-shadow: var(--ej-shadow);
}

.submit-btn-primary:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.submission-list {
  list-style: none;
  margin: 18px 0 0;
  padding: 18px 0 0;
  border-top: 1px solid var(--ej-hairline);
  display: grid;
  gap: 10px;
}

.submission-item {
  padding: 13px 16px;
  border-radius: 14px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
}

.submission-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.submission-row strong {
  font-size: 14px;
  color: var(--ej-ink);
  overflow-wrap: anywhere;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 650;
  border: 1px solid var(--ej-line);
  white-space: nowrap;
}

.status-pill.pending {
  background: var(--ej-accent-soft);
  color: var(--ej-ink);
  border-color: transparent;
}

.status-pill.approved {
  background: var(--studio-lime-soft);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}

.status-pill.rejected {
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  color: var(--ej-coral-text);
  border-color: color-mix(in srgb, var(--ej-coral-text) 35%, var(--ej-line));
}

.review-note {
  margin: 8px 0 0;
  padding-top: 8px;
  border-top: 1px dashed var(--ej-hairline);
  font-size: 12px;
  line-height: 1.6;
  color: var(--ej-muted);
  overflow-wrap: anywhere;
}

.empty-hint {
  margin: 14px 0 0;
  font-size: 13px;
  color: var(--ej-muted);
}

@media (max-width: 680px) {
  .submission-panel {
    padding: 18px;
  }

  .field-grid {
    grid-template-columns: 1fr;
  }
}
</style>

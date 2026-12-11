<template>
  <section class="submission-panel">
    <div class="submission-head">
      <div>
        <span class="submission-eyebrow">自定义接入</span>
        <h2>我的插件提交</h2>
        <p class="submission-subtitle">所有连接器须先提交审核，通过后才能启用。</p>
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
              <span class="field-label">上传 JSON 插件配置（可选）<span class="optional-tag" aria-hidden="true">选填</span></span>
              <input type="file" accept=".json,application/json" class="file-input" @change="importConfig">
              <small>可导入 name、description、endpoint 和可选的 skill。</small>
            </label>
          </div>

          <div class="icon-upload">
            <img v-if="form.icon" :src="form.icon" alt="插件图标预览" class="plugin-icon preview">
            <label class="field">
              <span class="field-label">上传插件图标</span>
              <input type="file" accept="image/png,image/jpeg,image/webp" class="file-input" @change="chooseIcon">
              <small>支持 PNG、JPG、WebP，最大 2 MB。</small>
            </label>
            <button v-if="form.icon" type="button" class="submit-trigger" @click="removeIcon">移除图标</button>
          </div>

          <p class="required-legend"><span class="req" aria-hidden="true">*</span> 为必填项</p>

          <div class="field-grid">
            <label class="field">
              <span class="field-label">插件名称<span class="req" aria-hidden="true">*</span></span>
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
            <span class="field-label">用途简介<span class="req" aria-hidden="true">*</span></span>
            <textarea v-model.trim="form.description" required maxlength="240" rows="2" placeholder="说明插件适合解决什么问题"></textarea>
          </label>

          <label class="field">
            <span class="field-label">MCP 服务地址<span class="req" aria-hidden="true">*</span></span>
            <input v-model.trim="form.endpoint" type="url" required maxlength="512" placeholder="https://…">
          </label>
          <div :class="form.authMode === 'api_key' ? 'field-grid' : undefined">
            <label class="field">
              <span class="field-label">鉴权方式</span>
              <select v-model="form.authMode">
                <option value="none">无需凭据</option>
                <option value="bearer">Bearer Token</option>
                <option value="api_key">API Key 请求头</option>
              </select>
            </label>
            <label v-if="form.authMode === 'api_key'" class="field">
              <span class="field-label">请求头名称<span class="req" aria-hidden="true">*</span></span>
              <input v-model.trim="form.authHeader" required maxlength="64" placeholder="X-API-Key">
            </label>
          </div>
          <label v-if="needsReviewCredential" class="field">
            <span class="field-label">审核凭据<span class="req" aria-hidden="true">*</span></span>
            <input v-model="form.reviewCredential" type="password" autocomplete="off" required maxlength="2048"
              :placeholder="form.authMode === 'bearer' ? 'Token 或 Bearer …' : '请输入 API Key'">
            <small>服务端只用它读取所填地址的工具清单。审核员看不到凭据，审核结束后会清除。</small>
          </label>

          <div v-if="form.visibility === 'public'" class="sub-section">
            <p class="sub-section-title">硬币商城展示信息</p>
            <div class="field-grid">
              <label class="field">
                <span class="field-label">商城分类<span class="req" aria-hidden="true">*</span></span>
                <input v-model.trim="form.category" required maxlength="40" placeholder="例如：开发工具">
              </label>
              <label class="field">
                <span class="field-label">价格（硬币）<span class="req" aria-hidden="true">*</span></span>
                <input v-model.number="form.coinPrice" type="number" required min="0" max="100000" step="1">
                <small>填 0 可免费添加。</small>
              </label>
            </div>
            <label class="field">
              <span class="field-label">使用示例<span class="req" aria-hidden="true">*</span></span>
              <textarea v-model.trim="form.example" rows="2" required maxlength="500" placeholder="展示一句用户在对话中可以直接提问的示例"></textarea>
            </label>
          </div>

          <label class="check">
            <input v-model="form.includeSkill" type="checkbox">
            <span>附带工作流程（Skill）</span>
            <span class="optional-tag" aria-hidden="true">选填</span>
          </label>

          <div v-if="form.includeSkill" class="sub-section">
            <p class="sub-section-title">工作流程定义</p>
            <div class="field-grid">
              <label class="field">
                <span class="field-label">流程名称<span class="req" aria-hidden="true">*</span></span>
                <input v-model.trim="form.skill.name" required maxlength="80" placeholder="例如：项目周报整理">
              </label>
              <label class="field">
                <span class="field-label">适用场景<span class="req" aria-hidden="true">*</span></span>
                <input v-model.trim="form.skill.description" required maxlength="240" placeholder="告诉助手什么时候加载该流程">
              </label>
            </div>
            <label class="field">
              <span class="field-label">流程步骤<span class="req" aria-hidden="true">*</span></span>
              <textarea v-model.trim="form.skill.instructions" required maxlength="1600" rows="5" placeholder="按步骤写出调用工具和整理输出的要求"></textarea>
            </label>
          </div>

          <div class="form-footer">
            <button type="submit" class="submit-btn-primary" :disabled="processingIcon">{{ busy ? '正在提交…' : '提交审核' }}</button>
          </div>
        </fieldset>
      </form>
    </details>

    <ul v-if="submissions.length" class="submission-list">
      <li v-for="item in submissions" :key="item.id" class="submission-item">
        <div class="submission-row">
          <strong class="submission-name"><img v-if="item.icon" :src="item.icon" class="plugin-icon" alt="">{{ item.name }}</strong>
          <span class="status-pill" :class="item.status">{{ item.marketplace ? '公开上架' : '仅自己使用' }} · {{ statusLabels[item.status] }}</span>
        </div>
        <p v-if="item.reviewNote" class="review-note">{{ item.reviewNote }}</p>
      </li>
    </ul>
    <p v-else class="empty-hint">暂无提交记录，点击上方「提交插件」发起审核。</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import request from '@/utils/request'
import { errorMessage } from '@/utils/feedback'

type Submission = { id: string; name: string; status: 'pending' | 'approved' | 'rejected';
  marketplace?: object | null; reviewNote?: string; icon?: string | null }

const statusLabels = { pending: '待审核', approved: '审核通过', rejected: '未通过' }
const path = '/agent/plugins/submissions'
const emit = defineEmits<{ submitted: [] }>()
const initial = () => ({ name: '', description: '', endpoint: '', authMode: 'none', authHeader: '', reviewCredential: '', visibility: 'private', category: '', example: '',
  coinPrice: 0, icon: '', includeSkill: false, skill: { name: '', description: '', instructions: '' } })
const form = reactive(initial())
const needsReviewCredential = computed(() => form.visibility === 'private' && form.authMode !== 'none')
const submissions = ref<Submission[]>([])
const entry = ref<HTMLDetailsElement>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const processingIcon = ref(false)
let iconSelection = 0

function removeIcon() {
  iconSelection += 1
  processingIcon.value = false
  form.icon = ''
}

async function chooseIcon(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const selection = ++iconSelection
  processingIcon.value = true
  error.value = ''
  try {
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 2 * 1024 * 1024) {
      throw new Error('请选择 2 MB 以内的 PNG、JPG 或 WebP 图片')
    }
    const image = await createImageBitmap(file)
    try {
      if (selection !== iconSelection) return
      const canvas = document.createElement('canvas')
      const scale = Math.min(1, 128 / Math.max(image.width, image.height))
      canvas.width = Math.max(1, Math.round(image.width * scale))
      canvas.height = Math.max(1, Math.round(image.height * scale))
      const context = canvas.getContext('2d')
      if (!context) throw new Error('无法处理图标，请重试')
      context.drawImage(image, 0, 0, canvas.width, canvas.height)
      const icon = canvas.toDataURL('image/webp', 0.85)
      if (!/^data:image\/(?:webp|png);base64,/.test(icon) || icon.length > 90_000) throw new Error('无法处理图标，请更换图片')
      form.icon = icon
    } finally {
      image.close()
    }
  } catch {
    if (selection === iconSelection) error.value = '请选择 2 MB 以内的有效 PNG、JPG 或 WebP 图片'
  } finally {
    if (selection === iconSelection) processingIcon.value = false
  }
}

function open(preset?: { name: string; description: string; endpoint?: string; authMode: string }) {
  if (!entry.value) return
  if (preset) {
    removeIcon()
    Object.assign(form, initial(), { name: preset.name, description: preset.description,
      endpoint: preset.endpoint ?? '', authMode: preset.authMode })
  }
  entry.value.open = true
  entry.value.scrollIntoView({ block: 'nearest' })
  entry.value.querySelector<HTMLInputElement>('input:not([type=file])')?.focus({ preventScroll: true })
}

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
  if (busy.value || processingIcon.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try {
    await request.post(path, {
      name: form.name, description: form.description, endpoint: form.endpoint,
      ...(form.icon ? { icon: form.icon } : {}),
      ...(form.authMode !== 'none' ? { authMode: form.authMode } : {}),
      ...(form.authMode === 'api_key' ? { authHeader: form.authHeader } : {}),
      ...(needsReviewCredential.value ? { reviewCredential: form.reviewCredential } : {}),
      skill: form.includeSkill ? form.skill : null,
      marketplace: form.visibility === 'public' ? {
        category: form.category, example: form.example, coinPrice: form.coinPrice,
      } : null,
    })
    Object.assign(form, initial())
    if (entry.value) entry.value.open = false
    notice.value = '已提交审核。'
    emit('submitted')
    await load()
  } catch (cause) {
    error.value = errorMessage(cause, '插件提交失败')
  } finally {
    busy.value = false
  }
}

onMounted(load)
defineExpose({ open })
</script>

<style scoped>
.icon-upload, .submission-name {
  display: flex;
  align-items: center;
  gap: 10px;
}
.icon-upload { flex-wrap: wrap; }
.plugin-icon { inline-size: 20px; block-size: 20px; flex: none; object-fit: contain; }
.plugin-icon.preview { inline-size: 44px; block-size: 44px; border-radius: 8px; }

.submission-panel {
  margin-top: 0;
  padding: clamp(18px, 3vw, 24px) clamp(18px, 3vw, 28px);
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 20px;
  box-shadow: 0 2px 12px rgb(17 17 15 / 0.04);
}

.submission-head {
  margin-bottom: 16px;
}

.submission-eyebrow {
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: var(--ej-muted);
}

.submission-head h2 {
  margin: 4px 0 4px;
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--ej-ink);
}

.submission-subtitle {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--ej-muted);
}

.feedback-banner {
  margin: 0 0 14px;
  padding: 11px 14px;
  border-radius: 12px;
  font-size: 13px;
  line-height: 1.55;
  border: 1px solid var(--ej-line);
}

.feedback-banner.notice {
  background: color-mix(in srgb, var(--studio-lime-soft) 65%, var(--ej-surface));
  border-color: color-mix(in srgb, #4f7a28 32%, var(--ej-line));
  color: var(--ej-on-color);
}

.feedback-banner.error {
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  border-color: color-mix(in srgb, var(--ej-coral-text) 40%, var(--ej-line));
  color: var(--ej-coral-text);
}

.submit-drawer {
  margin-bottom: 14px;
}

.submit-trigger {
  list-style: none;
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 7px 15px;
  border: 1px solid var(--ej-line);
  border-radius: 999px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  user-select: none;
  transition: background 160ms ease, color 160ms ease, border-color 160ms ease;
}

.submit-trigger::-webkit-details-marker {
  display: none;
}

.submit-trigger::after {
  content: '＋';
  font-size: 13px;
  line-height: 1;
}

.submit-drawer[open] .submit-trigger {
  background: var(--ej-surface);
  border-color: var(--ej-ink);
  color: var(--ej-ink);
}

.submit-drawer[open] .submit-trigger::after {
  content: '−';
}

.submit-trigger:hover {
  background: var(--ej-ink);
  border-color: var(--ej-ink);
  color: var(--ej-surface);
}

.submit-form {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px solid var(--ej-hairline);
}

fieldset {
  border: 0;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 14px;
}

.import-box {
  padding: 13px 15px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--ej-canvas) 72%, var(--ej-surface));
  border: 1px dashed var(--ej-line);
}

.field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.field {
  display: grid;
  gap: 6px;
  min-width: 0;
}

.field-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 13px;
  font-weight: 600;
  color: var(--ej-ink);
}

.req {
  color: var(--ej-coral-text);
  font-weight: 700;
  line-height: 1;
}

.required-legend {
  margin: -2px 0 -4px;
  font-size: 12px;
  color: var(--ej-muted);
}

.optional-tag {
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  font-size: 10.5px;
  font-weight: 550;
  color: var(--ej-muted);
  line-height: 1.4;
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
  padding: 9px 12px;
  transition: border-color 160ms ease, box-shadow 160ms ease, background 160ms ease;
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
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--ej-accent) 14%, transparent);
}

.field input:not([type="checkbox"]):not([type="file"]):user-invalid,
.field textarea:user-invalid {
  border-color: color-mix(in srgb, var(--ej-coral-text) 60%, var(--ej-line));
}

.file-input {
  font: inherit;
  font-size: 12px;
  color: var(--ej-body);
}

.file-input::file-selector-button {
  margin-right: 10px;
  padding: 5px 12px;
  border: 1px solid var(--ej-line);
  border-radius: 999px;
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: background 160ms ease, border-color 160ms ease, color 160ms ease;
}

.file-input::file-selector-button:hover {
  background: var(--ej-ink);
  border-color: var(--ej-ink);
  color: var(--ej-surface);
}

.sub-section {
  display: grid;
  gap: 12px;
  padding: 15px 16px;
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
  gap: 9px;
  width: fit-content;
  font-size: 13px;
  font-weight: 600;
  color: var(--ej-ink);
  cursor: pointer;
}

.form-footer {
  display: flex;
  justify-content: flex-start;
  padding-top: 2px;
}

.submit-btn-primary {
  padding: 9px 20px;
  border: 1px solid var(--ej-ink);
  border-radius: 999px;
  background: var(--ej-ink);
  color: var(--ej-surface);
  font: inherit;
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
  transition: background 160ms ease, transform 180ms var(--ej-ease), box-shadow 180ms ease;
}

.submit-btn-primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--ej-ink) 86%, var(--ej-accent));
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgb(17 17 15 / 0.12);
}

.submit-btn-primary:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}

.submission-list {
  list-style: none;
  margin: 16px 0 0;
  padding: 16px 0 0;
  border-top: 1px solid var(--ej-hairline);
  display: grid;
  gap: 10px;
}

.submission-item {
  padding: 12px 15px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--ej-canvas) 62%, var(--ej-surface));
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
  font-weight: 650;
  color: var(--ej-ink);
  overflow-wrap: anywhere;
}

.status-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 650;
  border: 1px solid transparent;
  white-space: nowrap;
}

.status-pill.pending {
  background: color-mix(in srgb, #f6e7c8 var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #8c5a08 var(--ej-shade), var(--ej-ink));
}

.status-pill.approved {
  background: color-mix(in srgb, var(--studio-lime-soft) 72%, var(--ej-surface));
  color: var(--ej-on-color);
  border-color: color-mix(in srgb, #4f7a28 32%, var(--ej-line));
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
  margin: 8px 0 0;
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

<template>
  <ElDialog :model-value="true" title="上传技能" class="ej-dialog skill-dialog" width="min(620px, calc(100vw - 28px))"
    append-to-body align-center :close-on-click-modal="!busy" @close="emit('dismiss')">
    <form class="skill-form" @submit.prevent="submit">
      <fieldset :disabled="busy">
        <div class="import-box">
          <label class="field">
            <span class="field-label">导入 SKILL.md<span class="optional-tag" aria-hidden="true">选填</span></span>
            <input type="file" accept=".md,.markdown,text/markdown" class="file-input" @change="readFile">
            <small>文件顶部填写 name 和 description，正文写工作步骤；也可以跳过导入，直接填写下方表单。</small>
          </label>
        </div>

        <p class="required-legend"><span class="req" aria-hidden="true">*</span> 为必填项，审核通过后即可启用</p>

        <div class="field-grid">
          <label class="field">
            <span class="field-label is-required">名称</span>
            <input v-model.trim="skill.name" required maxlength="80" placeholder="例如：Java 面试复盘">
          </label>
          <label class="field">
            <span class="field-label">发布方式</span>
            <select v-model="visibility">
              <option value="private">仅自己使用</option>
              <option value="public">公开上架硬币商城</option>
            </select>
          </label>
        </div>

        <label class="field">
          <span class="field-label is-required">适用场景</span>
          <textarea v-model.trim="skill.description" required maxlength="240" rows="2"
            placeholder="告诉智能助手在什么场景下加载该技能，例如：整理项目周报、复盘技术面试"></textarea>
        </label>

        <label class="field">
          <span class="field-label is-required">工作步骤</span>
          <textarea v-model.trim="skill.instructions" required maxlength="8000" rows="5"
            placeholder="按步骤写清触发后的处理流程、注意事项和期望的输出格式"></textarea>
        </label>

        <div v-if="visibility === 'public'" class="sub-section">
          <p class="sub-section-title">硬币商城展示信息</p>
          <div class="market-fields">
            <label class="field">
              <span class="field-label is-required">分类</span>
              <input v-model.trim="marketplace.category" maxlength="40" required placeholder="例如：开发工具、办公">
            </label>
            <label class="field">
              <span class="field-label is-required">硬币价格</span>
              <input v-model.number="marketplace.coinPrice" type="number" required min="0" max="100000" step="1">
              <small>填 0 可免费添加。</small>
            </label>
          </div>
          <label class="field">
            <span class="field-label is-required">使用示例</span>
            <textarea v-model.trim="marketplace.example" maxlength="500" rows="2" required
              placeholder="展示一句用户在对话中可以直接提问的示例"></textarea>
          </label>
        </div>
      </fieldset>

      <p v-if="error" role="alert" class="form-error">{{ error }}</p>

      <div class="form-actions">
        <button type="button" class="dialog-btn" :disabled="busy" @click="emit('dismiss')">取消</button>
        <button type="submit" class="dialog-btn primary" :disabled="busy">{{ busy ? '正在提交…' : '提交审核' }}</button>
      </div>
    </form>
  </ElDialog>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'
import { ElDialog } from 'element-plus'
import request from '@/utils/request'
import { errorMessage } from '@/utils/feedback'

type Skill = { name: string; description: string; instructions: string }
const emit = defineEmits<{ dismiss: []; submitted: [] }>()
const skill = reactive<Skill>({ name: '', description: '', instructions: '' })
const marketplace = reactive({ category: '', coinPrice: 0, example: '' })
const visibility = ref<'private' | 'public'>('private')
const busy = ref(false)
const error = ref('')

async function readFile(event: Event) {
  const input = event.currentTarget as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (file.size > 48_000) throw new Error('SKILL.md 文件不能超过 48 KB')
    const { data } = await request.post<Skill>('/agent/plugins/skills/import', { markdown: await file.text() })
    Object.assign(skill, data)
  } catch (cause) {
    error.value = errorMessage(cause, 'SKILL.md 导入失败')
  } finally {
    busy.value = false
  }
}

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await request.post('/agent/plugins/skill-submissions', {
      skill,
      marketplace: visibility.value === 'public' ? marketplace : null,
    })
    emit('submitted')
  } catch (cause) {
    error.value = errorMessage(cause, '技能提交失败')
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.skill-form fieldset {
  display: grid;
  gap: 14px;
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.import-box {
  padding: 13px 15px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--ej-canvas) 75%, var(--ej-surface));
  border: 1px dashed var(--ej-line);
}

.required-legend {
  margin: -2px 0 -4px;
  font-size: 12px;
  color: var(--ej-muted);
}

.field-grid,
.market-fields {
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
  gap: 5px;
  font-size: 13px;
  font-weight: 600;
  color: var(--ej-ink);
}

.field-label.is-required::after,
.req {
  content: '*';
  color: var(--ej-coral-text);
  font-weight: 700;
  line-height: 1;
}

.optional-tag {
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-hairline);
  font-size: 10.5px;
  font-weight: 550;
  color: var(--ej-muted);
  line-height: 1.4;
}

.skill-form input:not([type="file"]),
.skill-form textarea,
.skill-form select {
  box-sizing: border-box;
  width: 100%;
  padding: 9px 12px;
  border: 1px solid var(--ej-line);
  border-radius: 12px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 400;
  transition: border-color 160ms ease, background 160ms ease, box-shadow 160ms ease;
}

.skill-form textarea {
  resize: vertical;
  line-height: 1.6;
}

.skill-form select {
  padding-right: 28px;
  cursor: pointer;
}

.skill-form input:not([type="file"]):focus,
.skill-form textarea:focus,
.skill-form select:focus {
  outline: none;
  background: var(--ej-surface);
  border-color: var(--ej-ink);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--ej-accent) 14%, transparent);
}

.skill-form input:not([type="file"]):user-invalid,
.skill-form textarea:user-invalid {
  border-color: color-mix(in srgb, var(--ej-coral-text) 60%, var(--ej-line));
}

.file-input {
  font: inherit;
  font-size: 12px;
  color: var(--ej-body);
}

.file-input::file-selector-button {
  margin-right: 10px;
  padding: 6px 13px;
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

.skill-form small {
  font-size: 12px;
  line-height: 1.5;
  color: var(--ej-muted);
  font-weight: 400;
}

.sub-section {
  display: grid;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 14px;
  background: color-mix(in srgb, var(--ej-canvas) 72%, var(--ej-surface));
  border: 1px solid var(--ej-hairline);
}

.sub-section-title {
  margin: 0;
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.04em;
  color: var(--ej-muted);
}

.form-error {
  margin: 14px 0 0;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  border: 1px solid color-mix(in srgb, var(--ej-coral-text) 40%, var(--ej-line));
  color: var(--ej-coral-text);
}

.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--ej-hairline);
}

.dialog-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 8px 18px;
  border-radius: 999px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease, border-color 160ms ease, transform 180ms var(--ej-ease), box-shadow 180ms ease;
}

.dialog-btn:hover:not(:disabled) {
  border-color: var(--ej-ink);
  background: var(--ej-canvas);
}

.dialog-btn.primary {
  background: var(--ej-ink);
  border-color: var(--ej-ink);
  color: var(--ej-surface);
}

.dialog-btn.primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--ej-ink) 86%, var(--ej-accent));
  color: var(--ej-surface);
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgb(17 17 15 / 0.12);
}

.dialog-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

@media (max-width: 560px) {
  .field-grid,
  .market-fields {
    grid-template-columns: 1fr;
  }
}
</style>

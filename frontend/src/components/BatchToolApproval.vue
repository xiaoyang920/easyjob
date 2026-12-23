<script setup lang="ts">
import { computed, ref } from 'vue'

type Choice = 'approve' | 'reject'
type Item = {
  approvalId: string
  toolLabel: string
  targetLabel: string
  operation: string
  arguments: Record<string, unknown>
}
const props = defineProps<{ items: Item[], summary?: string, busy: boolean }>()
const emit = defineEmits<{ submit: [decisions: Record<string, Choice>] }>()
const choices = ref<Record<string, Choice>>({})
const pending = computed(() => props.items.filter(item => !choices.value[item.approvalId]).length)
const approvals = computed(() => props.items.filter(item => choices.value[item.approvalId] === 'approve').length)
const labels: Record<string, string> = { title: '标题', body: '正文', subject: '标题', to: '收件人' }

function chooseAll(choice: Choice) {
  choices.value = Object.fromEntries(props.items.map(item => [item.approvalId, choice]))
}

function submit() {
  if (!pending.value && !props.busy) emit('submit', { ...choices.value })
}
</script>

<template>
  <section class="approval-batch" aria-label="外部操作审批">
    <div v-if="summary || $slots.summary" class="summary">
      <strong>查询结果</strong>
      <div v-if="$slots.summary" class="summary-rich"><slot name="summary" /></div>
      <p v-else>{{ summary }}</p>
    </div>
    <header>
      <strong>待确认的操作 · {{ items.length }}</strong>
      <div v-if="items.length > 1" class="actions">
        <button type="button" :disabled="busy" @click="chooseAll('approve')">全部允许</button>
        <button type="button" :disabled="busy" @click="chooseAll('reject')">全部拒绝</button>
      </div>
    </header>
    <article v-for="(item, i) in items" :key="item.approvalId">
      <h3>{{ i + 1 }}. {{ item.toolLabel }}</h3>
      <small>{{ item.targetLabel }}</small>
      <template v-for="(value, key) in item.arguments" :key="key">
        <div v-if="item.operation !== 'github.create_issue' || !['owner','repo'].includes(key)" class="field">
          <small>{{ labels[key] || key }}</small>
          <p>{{ value }}</p>
        </div>
      </template>
      <div class="actions" role="group" :aria-label="'第 ' + (i + 1) + ' 项审批'">
        <button type="button" class="choice-approve" :aria-pressed="choices[item.approvalId] === 'approve'" :disabled="busy"
          @click="choices[item.approvalId] = 'approve'">允许</button>
        <button type="button" class="choice-reject" :aria-pressed="choices[item.approvalId] === 'reject'" :disabled="busy"
          @click="choices[item.approvalId] = 'reject'">拒绝</button>
      </div>
    </article>
    <footer>
      <span aria-live="polite">{{ pending ? '还有 ' + pending + ' 项待选择' : '允许 ' + approvals + ' 项，拒绝 ' + (items.length - approvals) + ' 项' }}</span>
      <button class="submit" type="button" :disabled="busy || pending > 0" @click="submit">确认提交</button>
    </footer>
  </section>
</template>

<style scoped>
.approval-batch {
  max-width: 580px;
  padding: 18px 20px;
  color: var(--ej-ink);
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 18px;
  box-shadow: 0 2px 12px rgb(17 17 15 / 0.05);
  overflow-wrap: anywhere;
  font-size: 14px;
}

header,
footer,
.actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

header,
footer {
  justify-content: space-between;
}

article,
footer {
  border-top: 1px solid var(--ej-hairline);
  padding-top: 14px;
  margin-top: 14px;
}

h3 {
  margin: 0 0 3px;
  font-size: 15px;
  font-weight: 650;
}

small,
footer span {
  font-size: 12.5px;
  color: var(--ej-muted);
}

.field,
.summary {
  background: color-mix(in srgb, var(--ej-canvas) 78%, var(--ej-surface));
  border: 1px solid var(--ej-hairline);
  padding: 10px 13px;
  border-radius: 12px;
  margin: 8px 0;
}

.summary {
  margin: 0 0 14px;
}

.summary > strong {
  display: block;
  font-size: 12px;
  font-weight: 700;
  color: var(--ej-muted);
  margin-bottom: 4px;
}

.summary-rich {
  max-height: 260px;
  overflow: auto;
  font-size: 13.5px;
  line-height: 1.6;
}

.summary-rich :deep(p:first-child) {
  margin-top: 0;
}

.summary-rich :deep(p:last-child) {
  margin-bottom: 0;
}

p {
  white-space: pre-wrap;
  max-height: 220px;
  overflow: auto;
  margin: 4px 0 0;
  line-height: 1.6;
}

button {
  padding: 6px 14px;
  border-radius: 999px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 550;
  cursor: pointer;
  transition: background 150ms ease, color 150ms ease, border-color 150ms ease, transform 160ms var(--ej-ease);
}

button:hover:not(:disabled) {
  border-color: var(--ej-ink);
  background: var(--ej-canvas);
}

.choice-approve[aria-pressed="true"] {
  background: color-mix(in srgb, var(--studio-lime-soft) 78%, var(--ej-surface));
  color: var(--ej-on-color);
  border-color: color-mix(in srgb, #4f7a28 45%, var(--ej-ink));
  font-weight: 650;
}

.choice-reject[aria-pressed="true"] {
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  color: var(--ej-coral-text);
  border-color: color-mix(in srgb, var(--ej-coral-text) 55%, var(--ej-line));
  font-weight: 650;
}

.submit {
  background: var(--ej-ink);
  border-color: var(--ej-ink);
  color: var(--ej-surface);
  font-weight: 600;
}

.submit:hover:not(:disabled) {
  background: color-mix(in srgb, var(--ej-ink) 86%, var(--ej-accent));
  border-color: var(--ej-ink);
  color: var(--ej-surface);
}

button:disabled {
  opacity: 0.48;
  cursor: not-allowed;
}
</style>

<template>
  <Teleport to="body">
    <dialog
      ref="panel"
      aria-labelledby="versions-heading"
      @cancel="busy && $event.preventDefault()"
    >
      <header>
        <h2 id="versions-heading">版本历史</h2>
        <button aria-label="关闭版本历史" :disabled="busy" @click="panel?.close()">
          <X :size="18" />
        </button>
      </header>
      <template v-if="!selected">
        <p>正文自动同步。本次协作最多保留 100 个命名版本和最近 20 份恢复前备份。</p>
        <button v-if="previous" :disabled="busy" @click="preview(previous)">
          查看并撤销上次恢复
        </button>
        <form @submit.prevent="save">
          <input
            v-model.trim="title"
            aria-label="版本名称"
            maxlength="80"
            placeholder="版本名称，如「初稿」"
          />
          <button class="primary" :disabled="busy || !title || !head || saved">保存版本</button>
        </form>
        <p v-if="saved">当前版本已保留</p>
        <p v-else-if="!head">等待正文同步…</p>
        <ul>
          <li v-for="row in rows" :key="row.version">
            <button class="item" :disabled="busy" @click="preview(row)">
              <span
                ><strong>{{ row.title }}</strong
                ><small>{{ row.createdAt }}</small></span
              >
              <ChevronRight :size="18" />
            </button>
          </li>
        </ul>
        <p v-if="!rows.length && !busy && !error">还没有保存过版本。</p>
        <button v-if="more" :disabled="busy" @click="loadMore">更早的版本</button>
      </template>
      <template v-else>
        <button :disabled="busy" @click="back">返回列表</button>
        <h3>{{ selected.title }}</h3>
        <small>{{ selected.createdAt }} · 文字预览</small>
        <pre>{{ text || '此版本没有文字' }}</pre>
        <p v-if="selected.hash === head?.hash">与当前内容相同</p>
        <template v-else-if="!confirmation">
          <button :disabled="busy || !head" @click="confirmation = head">恢复此版本</button>
        </template>
        <template v-else>
          <p>
            将替换所有人的正文，并自动保留恢复前的内容。所有可编辑成员需在线，恢复期间将暂停编辑。
          </p>
          <button :disabled="busy" @click="confirmation = null">取消</button>
          <button class="primary" :disabled="busy || !head" @click="restore">确认恢复</button>
        </template>
      </template>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="busy" role="status">正在处理…</p>
    </dialog>
  </Teleport>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import { ChevronRight, X } from '@lucide/vue'
import { ElMessage } from 'element-plus'
import request from '@/utils/request'
import { schema } from '@/editor/tiptap/schema'
import type { Confirmed } from '@/collab/client'

type Version = { version: number; title: string; createdAt: string; hash: string }
const props = defineProps<{ session: string; head: Confirmed | null }>()
const url = '/collab/' + encodeURIComponent(props.session) + '/versions'
const panel = ref<HTMLDialogElement>()
const title = ref(''),
  text = ref(''),
  error = ref('')
const busy = ref(false),
  more = ref(false)
const rows = ref<Version[]>([])
const selected = ref<Version | null>(null)
const confirmation = ref<Confirmed | null>(null)
const lastRestore = ref<{ before: number; after: number }>()
const previous = computed(() => {
  const last = lastRestore.value
  if (!last || props.head?.version !== last.after) return
  return rows.value.find((row) => row.version === last.before)
})
const saved = computed(() => rows.value.some((row) => row.version === props.head?.version))
async function perform(fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await fn()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '版本操作失败，请重试'
  } finally {
    busy.value = false
  }
}
function back() {
  selected.value = null
  confirmation.value = null
  error.value = ''
  text.value = ''
}
async function list(before?: number) {
  const { data } = await request.get<Version[]>(url, { params: { before } })
  rows.value = before === undefined ? data : [...rows.value, ...data]
  more.value = data.length === 20
}
function loadMore() {
  void perform(() => list(rows.value.at(-1)?.version))
}
function open() {
  back()
  title.value = ''
  rows.value = []
  more.value = false
  panel.value?.showModal()
  void perform(() => list())
}
function save() {
  const head = props.head
  if (!head || !title.value) return
  void perform(async () => {
    await request.post(url, { version: head.version, hash: head.hash, title: title.value })
    title.value = ''
    await list()
  })
}
function preview(row: Version) {
  void perform(async () => {
    const { data } = await request.get<{ doc: string }>(url + '/' + row.version)
    const doc = schema.nodeFromJSON(JSON.parse(data.doc))
    text.value = doc.textBetween(0, doc.content.size, '\n', (node) =>
      node.type.name === 'image' ? '[图片]' : '\n',
    )
    selected.value = row
  })
}
function restore() {
  const head = confirmation.value,
    target = selected.value
  if (!head || !target) return
  if (head.version !== props.head?.version || head.hash !== props.head.hash) {
    confirmation.value = null
    error.value = '正文已变化，请核对最新内容后重新确认'
    return
  }
  void perform(async () => {
    await request.post(
      url + '/' + target.version + '/restore',
      { version: head.version, hash: head.hash },
      { timeout: 25000 },
    )
    lastRestore.value = { before: head.version, after: head.version + 1 }
    panel.value?.close()
    ElMessage.success('版本已恢复，原内容已保留')
  })
}
defineExpose({ open })
</script>
<style scoped>
dialog {
  inset: 0 0 0 auto;
  margin: 0;
  width: min(480px, 100vw);
  max-width: 100vw;
  height: 100dvh;
  max-height: 100dvh;
  box-sizing: border-box;
  overflow: auto;
  background: var(--ej-surface);
  color: var(--ej-ink);
  font: 14px var(--ej-font);
  padding: 22px;
  border: 1.5px solid var(--ej-ink);
  border-radius: 22px 0 0 22px;
  box-shadow: var(--ej-shadow-lift);
  overflow-wrap: anywhere;
}
dialog::backdrop {
  background: #15141233;
}
header,
form,
.item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
header {
  margin-bottom: 16px;
}
h2 {
  font-size: 21px;
  margin: 0;
}
h3 {
  margin-bottom: 4px;
}
p,
pre {
  line-height: 1.65;
}
button,
input {
  font: inherit;
  color: inherit;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  padding: 9px 14px;
  border-radius: 24px;
}
button {
  cursor: pointer;
}
button:disabled {
  opacity: 0.55;
  cursor: default;
}
button:enabled:hover {
  border-color: var(--ej-ink);
}
input {
  min-width: 0;
  flex: 1;
}
.primary {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
  margin-left: 6px;
}
ul {
  padding: 0;
  list-style: none;
}
li {
  border-top: 1px solid var(--ej-line);
}
.item {
  width: 100%;
  text-align: left;
  padding: 14px 8px;
  border: 0;
  border-radius: 10px;
}
.item:hover,
pre {
  background: var(--ej-canvas);
}
small {
  display: block;
  opacity: 0.72;
  margin-top: 4px;
  font-size: 13px;
}
pre {
  font-family: inherit;
  white-space: pre-wrap;
  overflow: auto;
  max-height: 32dvh;
  padding: 14px;
  border-radius: 12px;
}
[role='alert'] {
  color: var(--el-color-danger);
}
</style>

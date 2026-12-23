<template>
  <main class="network article-editor-page" :class="{ standalone: preview }">
    <header v-if="preview">
      <a href="./tiptap.html" class="logo">EasyJob</a><strong>协同试写</strong><ThemeModeControl />
    </header>
    <article>
      <div class="row">
        <output aria-live="polite">{{ status }}</output>
        <span
          v-for="peer in participants"
          :key="peer.user"
          class="peer"
          :style="{ '--peer': peerColor(peer.user) }"
          >{{ peer.name || peer.user }}</span
        >
        <button v-if="editor" @click="download">导出 HTML</button>
        <slot name="actions" :confirmed="confirmed" :peers="participants" />
      </div>
      <slot name="members" />
      <div
        v-if="editor && state && editor.isEditable"
        class="tools"
        @mousedown="($event.target as Element).closest('button') && $event.preventDefault()"
      >
        <button @click="editor.commands.undo()">撤销</button>
        <button @click="editor.commands.redo()">重做</button>
        <button
          v-if="!editor.isActive('codeBlock')"
          @click="editor.chain().focus().toggleCodeBlock().run()"
        >
          代码块
        </button>
        <template v-else>
          <select
            aria-label="代码语言"
            :value="editor.getAttributes('codeBlock').language || ''"
            @change="language"
          >
            <option value="">纯文本</option>
            <option
              v-for="lang in [
                'java',
                'python',
                'typescript',
                'javascript',
                'sql',
                'html',
                'css',
                'go',
                'rust',
                'json',
                'bash',
                'xml',
              ]"
              :key="lang"
            >
              {{ lang }}
            </option>
          </select>
          <button @click="editor.chain().focus().toggleCodeBlock().run()">转为正文</button>
        </template>
        <TiptapTableTools :editor="editor" :state="state" />
      </div>
      <section ref="host" />
    </article>
    <p>
      {{
        preview ? '本地联调文档。' : '正文自动同步，作者结束协作后写回草稿。'
      }}离线时请保留本页，刷新前先导出未同步的内容。
    </p>
  </main>
</template>
<script setup lang="ts">
import { ref, shallowRef, onMounted, onBeforeUnmount, computed } from 'vue'
import type { Editor } from '@tiptap/core'
import type { EditorState } from '@tiptap/pm/state'
import { sendableSteps } from 'prosemirror-collab'
import ThemeModeControl from '../ThemeModeControl.vue'
import TiptapTableTools from './TiptapTableTools.vue'
import { connectDraft, type Confirmed } from '../../collab/client'
import { peerColor, type Peer } from '../../collab/presence'
const props = defineProps<{ session: string; preview?: boolean }>()
const confirmed = shallowRef<Confirmed | null>(null)
const peers = shallowRef<Peer[]>([])
const participants = computed(() => [...new Map(peers.value.map((p) => [p.user, p])).values()])
defineExpose({
  unsaved: () => !!editor.value && !!sendableSteps(editor.value.state),
  confirmed: () => confirmed.value,
})
const host = ref<HTMLElement>(),
  editor = shallowRef<Editor>(),
  state = shallowRef<EditorState>()
const status = ref('正在连接…')
let disconnect: () => void
function language(event: Event) {
  const e = editor.value
  if (!e?.isEditable || e.view.composing || !e.isActive('codeBlock')) return
  const { $head } = e.state.selection
  if ($head.parent.type.name !== 'codeBlock') return
  const value = (event.target as HTMLSelectElement).value || null
  e.view.dispatch(e.state.tr.setNodeAttribute($head.before(), 'language', value))
  e.view.focus()
}
function guard(event: BeforeUnloadEvent) {
  if (editor.value && sendableSteps(editor.value.state)) {
    event.preventDefault()
    event.returnValue = true
  }
}
onMounted(() => {
  window.addEventListener('beforeunload', guard)
  disconnect = connectDraft(
    host.value!,
    props.session,
    (text) => (status.value = text),
    (e) => {
      editor.value = e
      state.value = e.state
      e.on('transaction', () => (state.value = e.state))
    },
    (head) => (confirmed.value = head),
    (list) => (peers.value = list),
  )
})
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', guard)
  disconnect?.()
})
function download() {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(
    new Blob(['<!doctype html><meta charset="utf-8">', editor.value!.getHTML()], {
      type: 'text/html',
    }),
  )
  link.download = 'EasyJob-协同试写.html'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 500)
}
</script>
<style scoped>
.network:not(.standalone) {
  padding-top: calc(var(--ej-header-height) + 16px);
}
.network .peer {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  overflow-wrap: anywhere;
}
.network .peer::before {
  content: '';
  background: var(--peer);
  height: 9px;
  width: 9px;
  border-radius: 50%;
}
.network :deep(.peer-caret) {
  position: relative;
  border-left: 2px solid var(--peer);
  pointer-events: none;
  margin-left: -1px;
  margin-right: -1px;
}
.network :deep(.peer-caret::before) {
  position: absolute;
  content: attr(data-name);
  bottom: 100%;
  left: -2px;
  color: white;
  background: var(--peer);
  font: 600 11px/1.6 var(--ej-font);
  padding: 0 5px;
  border-radius: 5px 5px 5px 0;
  max-width: 120px;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}

.network {
  min-height: 100vh;
  padding: 12px clamp(10px, 4vw, 48px);
  box-sizing: border-box;
}
.network header,
.row,
.tools {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.network .logo {
  text-decoration: none;
}
.network .theme-mode,
.row button {
  margin-left: auto;
}
.network header,
.network article {
  padding: 14px 24px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 40px;
  box-shadow: var(--ej-shadow);
}
.network article {
  max-width: 900px;
  margin: 32px auto 0;
  border-color: var(--ej-ink);
  border-radius: 22px;
}
.network output {
  font-size: 14px;
  font-weight: 650;
}
.network .tools {
  position: relative;
  padding: 10px 0;
  border-block: 1px solid var(--ej-line);
  margin-top: 12px;
}
.network select,
.network .row button,
.network .tools > button:not([aria-label]) {
  cursor: pointer;
  border: 1px solid var(--ej-ink);
  border-radius: 20px;
  background: var(--ej-canvas);
  color: inherit;
  padding: 7px 14px;
}
.network .row button {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.network :deep(.ProseMirror) {
  outline: none;
  min-height: 55vh;
  line-height: 1.75;
  overflow-wrap: anywhere;
}
.network > p {
  text-align: center;
  color: var(--ej-muted);
  font-size: 13px;
}
.network :deep(.tableWrapper) {
  overflow: auto;
}
.network :deep(table) {
  width: 100%;
  table-layout: fixed;
  border-collapse: collapse;
}
.network :deep(:is(td, th)) {
  border: 1px solid var(--ej-line);
  padding: 8px;
}
.network :deep(:is(td, th) p) {
  margin: 0;
}
.network :deep(th) {
  background: var(--ej-canvas);
}
.network :deep(.selectedCell) {
  background: var(--ej-accent-soft);
}
</style>

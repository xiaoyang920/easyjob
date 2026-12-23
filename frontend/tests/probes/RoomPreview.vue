<template>
  <div class="room article-editor-page">
    <header>
      <a class="logo" href="./tiptap-writing.html" title="返回单人试写页">EasyJob</a>
      <strong>双人协同试写</strong>
      <ThemeModeControl />
    </header>
    <div class="controls">
      <output aria-live="polite">{{ status }}</output>
      <label><input v-model="auto" type="checkbox" :disabled="blocked" />自动同步</label>
      <button id="sync" type="button" :disabled="blocked" @click="sync">
        <RefreshCw />同步两端
      </button>
    </div>
    <p class="note">
      在两份文档中分别编辑，点「同步两端」查看合并结果。仅在当前页模拟，刷新后清空。
    </p>
    <div v-if="blocked" role="alert" class="warning">
      <strong>已暂停同步，两个版本都留在本页。</strong>
      <span>请先导出需要的内容，再选一份作为新一轮试写的起点。</span>
    </div>
    <main>
      <article v-for="(author, index) in authors" :key="author">
        <nav>
          <b
            ><span>{{ author }}</span
            >编辑者 {{ author }}</b
          >
          <small>{{ pending[index] ? pending[index] + ' 步待同步' : '已同步' }}</small>
          <button title="导出当前版本" @click="download(index)"><Download />导出</button>
        </nav>
        <div v-if="states[index] && !blocked" class="tools" @mousedown.prevent>
          <button @click="room.editors[index].commands.undo()"><Undo2 />撤销</button>
          <button @click="room.editors[index].commands.redo()"><Redo2 />重做</button>
          <TiptapTableTools :editor="room.editors[index]" :state="states[index]" />
        </div>
        <button v-if="blocked" class="resume" @click="resume(index)">
          用{{ author }}版重新开始
        </button>
        <section
          :ref="
            (el) => {
              if (el) hosts[index] = el as HTMLElement
            }
          "
        />
        <div v-if="!blocked" class="suggestion">
          <button @click="mark(index)">标记选区</button>
          <input
            v-model="suggestions[index]"
            aria-label="模拟建议"
            placeholder="输入模拟建议的替换文字"
          />
          <button @click="apply(index)">应用建议</button>
        </div>
      </article>
    </main>
  </div>
</template>
<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { RefreshCw, Undo2, Redo2, Download } from '@lucide/vue'
import { sendableSteps } from 'prosemirror-collab'
import type { EditorState } from '@tiptap/pm/state'
import ThemeModeControl from '../../src/components/ThemeModeControl.vue'
import TiptapTableTools from '../../src/components/editor/TiptapTableTools.vue'
import { createRoom, capture, applySuggestion } from '../../src/editor/tiptap/room'
const authors = ['甲', '乙']
const hosts: HTMLElement[] = []
const states = shallowRef<EditorState[]>([])
const suggestions = ref(['', '']),
  pending = ref([0, 0])
const auto = ref(false),
  blocked = ref(false),
  status = ref('已就绪')
let timer: number | undefined
let room: ReturnType<typeof createRoom>
function queue() {
  if (auto.value && !blocked.value && timer === undefined) timer = window.setTimeout(sync, 300)
}
function stopTimer() {
  window.clearTimeout(timer)
  timer = undefined
}
watch(auto, (enabled) => (enabled ? queue() : stopTimer()))
function sync() {
  stopTimer()
  if (blocked.value) return
  try {
    if (!room.sync()) {
      status.value = '请先完成输入法组词'
      queue()
      return
    }
    status.value = '已同步 · 版本 ' + room.version
  } catch {
    auto.value = false
    blocked.value = true
    status.value = '合并冲突'
    room.editors.forEach((e) => e.setEditable(false, false))
  }
}
function start(content: string | Record<string, unknown>) {
  room = createRoom(content, hosts, () => {
    status.value = '已阻止操作，撤销或重做会删除另一方的修改'
  })
  Object.assign(window, { probeRoom: room })
  states.value = room.editors.map((e) => e.state)
  room.editors.forEach((editor, i) => {
    editor.on('transaction', ({ transaction }) => {
      const next = states.value.slice()
      next[i] = editor.state
      states.value = next
      const count = sendableSteps(editor.state)?.steps.length ?? 0
      pending.value[i] = count
      if (count && transaction.docChanged && !blocked.value) {
        status.value = '有修改待同步'
        queue()
      }
    })
  })
}
function resume(index: number) {
  const chosen = room.editors[index].getJSON()
  room.destroy()
  blocked.value = false
  suggestions.value = ['', '']
  pending.value = [0, 0]
  start(chosen)
  status.value = '已用' + authors[index] + '版重新开始'
}
function download(i: number) {
  const a = document.createElement('a')
  const content = '<!doctype html><meta charset="utf-8">' + room.editors[i].getHTML()
  a.href = URL.createObjectURL(new Blob([content], { type: 'text/html' }))
  a.download = 'EasyJob-试写-' + authors[i] + '.html'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 500)
}
function mark(i: number) {
  status.value = capture(room.editors[i]) ? '已标记' : '请同步后选择同一段中的文字'
}
function apply(i: number) {
  status.value = applySuggestion(room.editors[i], suggestions.value[i])
    ? '已应用'
    : '选区已变动或尚未就绪，请同步后重新选择'
}
onMounted(() => start('<h2>春日观察</h2><p>窗外的树发芽了。</p>'))
onBeforeUnmount(() => {
  stopTimer()
  room.destroy()
})
</script>
<style>
* {
  box-sizing: border-box;
}
body {
  margin: 0;
}
.room {
  min-height: 100vh;
  padding: 10px clamp(10px, 3vw, 48px) 48px;
}
.room :is(header, nav, .tools, .controls, .suggestion, .warning) {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.room header {
  padding: 10px 22px;
  border: 1px solid var(--ej-line);
  border-radius: 40px;
  background: var(--ej-surface);
  box-shadow: var(--ej-shadow);
  margin-bottom: 36px;
}
.room header strong {
  font-size: 15px;
  border-left: 1px solid var(--ej-line);
  padding-left: 18px;
  margin-left: 8px;
}
.room .logo {
  text-decoration: none;
}
.room .theme-mode {
  margin-left: auto;
}
.room :is(main, .note, .controls, .warning) {
  max-width: 1280px;
  margin-inline: auto;
}
.room .note,
.room small {
  font-size: 13px;
  color: var(--ej-muted);
}
.room output {
  margin-right: auto;
  font-weight: 750;
  font-size: 18px;
}
.room output::before {
  content: '';
  display: inline-block;
  width: 8px;
  height: 8px;
  margin-right: 8px;
  border-radius: 50%;
  background: var(--studio-coral);
  vertical-align: middle;
}
.room label {
  font-size: 14px;
  display: flex;
  gap: 4px;
  align-items: center;
  cursor: pointer;
}
.room [type='checkbox'] {
  accent-color: var(--ej-accent);
  width: 17px;
  height: 17px;
}
.room main {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(445px, 100%), 1fr));
  gap: 24px;
  margin-top: 24px;
  align-items: start;
}
.room article {
  min-width: 0;
  background: var(--ej-surface);
  border: 1.5px solid var(--ej-ink);
  border-radius: 20px;
  box-shadow: var(--ej-shadow-lift);
}
.room nav,
.room .tools,
.room .suggestion {
  padding: 12px 18px;
}
.room nav,
.room .tools {
  border-bottom: 1px solid var(--ej-line);
}
.room .tools {
  position: relative;
  gap: 6px;
}
.room nav b {
  margin-right: auto;
  font-size: 15px;
}
.room nav b span {
  display: inline-grid;
  place-items: center;
  color: var(--ej-on-color);
  width: 30px;
  height: 30px;
  border-radius: 50%;
  border: 1px solid;
  margin-right: 8px;
  background: var(--studio-violet);
}
.room article + article b span {
  background: var(--studio-lime);
}
.room .suggestion {
  border-top: 1px solid var(--ej-line);
}
.room .suggestion input {
  min-width: 100px;
  flex: 1;
  padding: 10px 8px;
  border: 0;
  border-radius: 8px;
  background: var(--ej-canvas);
  color: var(--ej-ink);
}
.room :is(nav, .tools, .controls, .suggestion) > button:not([aria-label]),
.room .resume {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: transparent;
  border: 1px solid var(--ej-line);
  color: inherit;
  border-radius: 30px;
  font: 600 13px var(--ej-font);
  padding: 7px 12px;
  cursor: pointer;
}
.room button svg {
  width: 16px;
  height: 16px;
}
.room :is(nav, .tools, .controls, .suggestion) > button:hover,
.room .controls #sync,
.room .resume {
  color: var(--ej-on-color);
  border-color: currentColor;
  background: var(--studio-lime);
}
.room .controls #sync {
  box-shadow: 2px 2px 0 currentColor;
  padding: 9px 16px;
}
.room #sync:disabled {
  opacity: 0.45;
}
.room .resume {
  margin: 12px 20px;
}
.room .warning {
  padding: 14px 20px;
  background: var(--ej-accent-soft);
  border-radius: 14px;
  font-size: 14px;
}
.room .ProseMirror {
  padding: 12px 24px 32px;
  min-height: 320px;
  outline: 0;
  overflow-wrap: anywhere;
  line-height: 1.7;
}
.room .tableWrapper {
  overflow: auto;
}
.room table {
  width: 100%;
  border-collapse: collapse;
  table-layout: fixed;
}
.room :is(td, th) {
  border: 1px solid var(--ej-line);
  padding: 8px;
  font-size: 14px;
}
.room th {
  background: var(--ej-canvas);
}
.room :is(td, th) p {
  margin: 0;
}
.room :is(.target, .selectedCell) {
  background: var(--ej-accent-soft);
  box-shadow: inset 0 0 0 2px var(--ej-accent);
}
@media (max-width: 540px) {
  .room header {
    padding-inline: 12px;
    margin-bottom: 18px;
  }
  .room header strong {
    font-size: 13px;
    padding-left: 10px;
    margin-left: 0;
  }
  .room output {
    width: 100%;
    font-size: 16px;
  }
  .room :is(nav, .tools, .suggestion) {
    gap: 5px;
    padding: 9px;
  }
  .room .suggestion input {
    order: -1;
    flex-basis: 100%;
  }
}
</style>

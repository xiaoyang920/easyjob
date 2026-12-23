<template>
  <div
    class="desk article-editor-page"
    :class="{ wide, outline }"
    :style="{ '--body-size': size + 'px' }"
  >
    <header class="docbar" @keydown.esc="panel = ''">
      <a class="logo" href="/" aria-label="EasyJob 首页"><span>EasyJob</span></a>
      <div class="nav-actions">
        <button
          title="文档目录"
          aria-label="文档目录"
          :aria-pressed="outline"
          @click="outline = !outline"
        >
          <ListTree />
        </button>
      </div>
      <div class="breadcrumbs">
        <div>
          <span>写文章</span><ChevronRight /><strong>{{ title || '未命名文档' }}</strong
          ><button
            :title="pinned ? '取消固定标题' : '固定标题'"
            aria-label="固定标题"
            :aria-pressed="pinned"
            @click="pinned = !pinned"
          >
            <Pin />
          </button>
        </div>
      </div>
      <div class="actions">
        <ThemeModeControl @click="panel = ''" />
        <button class="mode" aria-label="文档模式" @click="toggle('mode')">
          <Eye v-if="readonly" /><PencilLine v-else />{{ readonly ? '阅读' : '编辑'
          }}<ChevronDown />
        </button>
        <button class="primary" @click="toggle('share')"><Share2 />分享</button>
        <button class="profile" title="本地试写" @click="toggle('about')">
          <span class="avatar">我</span>
        </button>
        <button title="更多操作" aria-label="更多操作" @click="toggle('more')"><Ellipsis /></button>
        <span class="rule"></span>
        <button title="查找" aria-label="查找" @click="toggle('find')"><Search /></button>
        <button
          title="添加段落"
          aria-label="添加段落"
          :disabled="readonly"
          @click="editor?.addParagraph()"
        >
          <Plus />
        </button>
        <span class="rule"></span>
        <button title="页面设置" aria-label="页面设置" @click="toggle('settings')">
          <Settings />
        </button>
      </div>
      <div v-if="panel" class="panel">
        <template v-if="panel === 'mode'">
          <button
            @click="
              () => {
                readonly = false
                panel = ''
              }
            "
          >
            <PencilLine />编辑</button
          ><button
            @click="
              () => {
                readonly = true
                panel = ''
              }
            "
          >
            <Eye />阅读
          </button>
        </template>
        <template v-if="panel === 'more'">
          <button
            @click="
              () => {
                tools = !tools
                panel = ''
              }
            "
          >
            <Type />{{ tools ? '隐藏' : '显示' }}格式工具栏
          </button>
          <button
            @click="
              () => {
                editor?.toggleFullscreen()
                panel = ''
              }
            "
          >
            <Maximize />全屏写作
          </button>
          <button @click="download"><Download />导出 HTML</button>
          <a href="./tiptap.html"><Users />双人同步实验</a>
        </template>
        <template v-if="panel === 'share'">
          <strong>分享文档副本</strong>
          <p>本地试写不会生成公开链接。可复制正文或导出文件。</p>
          <button @click="copy(editor?.readDocument().text || '')"><Copy />复制正文</button>
          <button @click="download"><Download />导出 HTML</button>
        </template>
        <form v-if="panel === 'find'" @submit.prevent="find">
          <input ref="query" v-model="term" placeholder="查找正文" aria-label="查找正文" /><button>
            <Search />下一个
          </button>
        </form>
        <template v-if="panel === 'settings'">
          <strong>页面设置</strong>
          <button @click="wide = !wide"><Columns2 />{{ wide ? '标准宽度' : '加宽正文' }}</button>
          <label
            >正文字号
            <select v-model="size">
              <option v-for="n in [14, 16, 18, 20]" :key="n" :value="n">{{ n }} px</option>
            </select></label
          >
        </template>
        <template v-if="panel === 'about'">
          <strong>EasyJob 本地试写</strong>
          <p>文档仅在当前页面中编辑，刷新后清空。离开前可以导出副本。</p>
          <button @click="download"><Download />导出 HTML</button>
        </template>
        <template v-if="panel === 'ask'">
          <strong>问 AI · 本地试写</strong>
          <p>登录后的写文章页支持直接提问。这里可以复制选中段落。</p>
          <button @click="copy(quote)"><Copy />复制引用</button>
        </template>
      </div>
    </header>
    <main class="paper-page editor-main" @pointerdown="panel = ''">
      <input
        ref="titleField"
        v-model="title"
        placeholder="请输入标题"
        aria-label="标题"
        :readonly="readonly"
        maxlength="100"
        :class="{ pinned }"
        @input="touch"
        @keydown.enter="enter"
      />
      <div class="byline">
        <span class="avatar">我</span><span>本地试写</span><span class="rule"></span>
        <span>{{ modified }} 修改</span><span class="local">刷新后清空</span>
      </div>
      <TiptapRichEditor
        ref="editor"
        :model-value="body"
        @update:model-value="update"
        layout="document"
        paper
        :show-tools="tools"
        :show-outline="outline"
        :read-only="readonly"
        :allow-upload="false"
        ai-reference
        initial-menu
        @quote-selection="ask"
      />
    </main>
    <div class="corner">
      <button aria-label="使用帮助" title="使用帮助" @click="toggle('about')">
        <CircleHelp />
      </button>
    </div>
  </div>
</template>
<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import {
  ListTree,
  ChevronRight,
  Pin,
  Share2,
  PencilLine,
  Eye,
  ChevronDown,
  Ellipsis,
  Search,
  Plus,
  Settings,
  Type,
  Maximize,
  Download,
  Users,
  Copy,
  Columns2,
  CircleHelp,
} from '@lucide/vue'
import { ElMessage } from 'element-plus'
import ThemeModeControl from '../../src/components/ThemeModeControl.vue'
import TiptapRichEditor from '../../src/components/editor/TiptapRichEditor.vue'
const editor = ref<InstanceType<typeof TiptapRichEditor>>()
const title = ref('一起写文章，怎样更顺手？'),
  readonly = ref(false),
  panel = ref(''),
  outline = ref(false),
  tools = ref(false),
  wide = ref(false),
  pinned = ref(false),
  size = ref(16)
const body = ref(
  '<p>1. 新建文档时，是否需要提供空白页、会议纪要和项目计划三种模板？</p><p>2. 邀请协作者时，默认权限设为可阅读，还是允许直接编辑？</p><h2>本周产品讨论纪要</h2><p>这次讨论聚焦于写作和协作。我们从第一次打开文档开始，逐步梳理了创建、编辑和分享三个环节。</p><h3>文档编辑体验</h3><p>正文区域尽量保持简洁。把鼠标移到段落左侧，点击文字图标选择格式，拖动六点手柄调整顺序。选中文字后可以使用浮动工具栏。</p><table><tbody><tr><th>场景</th><th>操作</th><th>预期结果</th></tr><tr><td>安排内容</td><td>拖动段落</td><td>整段移动，保留格式</td></tr><tr><td>快速排版</td><td>输入斜杠</td><td>选择标题、列表或引用</td></tr><tr><td>检查效果</td><td>切换至阅读模式</td><td>隐藏编辑控件</td></tr></tbody></table><h3>下一步</h3><p>邀请两位同事一起试用，记录第一次操作时遇到的问题。</p>',
)
const now = ref(new Date())
touch()
const date = computed(() => now.value.getMonth() + 1 + '月' + now.value.getDate() + '日')
const modified = computed(() => date.value + ' ' + now.value.toTimeString().slice(0, 5))
const term = ref(''),
  query = ref<HTMLInputElement>(),
  quote = ref('')
function touch() {
  now.value = new Date()
  document.title = (title.value || '未命名文档') + ' · EasyJob'
}
function update(html: string) {
  body.value = html
  touch()
}
function ask(text: string) {
  quote.value = text
  panel.value = 'ask'
}
function enter(ev: KeyboardEvent) {
  if (!ev.isComposing) editor.value?.focusStart()
}
function toggle(key: string) {
  panel.value = panel.value === key ? '' : key
  if (panel.value === 'find') nextTick(() => query.value?.focus())
}
async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    panel.value = ''
    ElMessage.success('已复制')
  } catch {
    ElMessage.warning('请允许浏览器访问剪贴板')
  }
}
function download() {
  const node = document.createElement('h1')
  node.textContent = title.value || '未命名文档'
  const a = document.createElement('a')
  a.href = URL.createObjectURL(
    new Blob(['<!doctype html><meta charset="utf-8">', node.outerHTML, body.value], {
      type: 'text/html',
    }),
  )
  a.download = node.textContent + '.html'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 500)
  panel.value = ''
}
function find() {
  if (!term.value) return
  if (!editor.value?.findText(term.value)) ElMessage.info('没有找到匹配文字')
}
</script>
<style>
* {
  box-sizing: border-box;
}
body {
  margin: 0;
}
.desk {
  --document-toolbar-top: 80px;
  padding: 8px 20px 60px;
  font-size: 14px;
  line-height: 1.5;
}
.docbar,
.actions,
.nav-actions,
.breadcrumbs > div,
.byline,
.docbar :is(button, a),
.corner button {
  display: flex;
  align-items: center;
}
.docbar {
  position: sticky;
  top: 8px;
  z-index: var(--ej-layer-header);
  min-height: 60px;
  background: color-mix(in srgb, var(--ej-surface) 86%, transparent);
  backdrop-filter: blur(18px);
  border: 1px solid var(--ej-line);
  border-radius: 99px;
  box-shadow:
    inset 0 0 0 3px var(--ej-surface),
    0 6px 16px #11110f14;
  padding: 0 24px;
  gap: 14px;
}
.docbar .logo {
  text-decoration: none;
}
.nav-actions {
  padding-left: 14px;
  border-left: 1px solid var(--ej-line);
}
.docbar :where(button, .panel a):not(:where(.theme-mode button)),
.corner button {
  cursor: pointer;
  border: 0;
  background: none;
  font: inherit;
  text-decoration: none;
  color: var(--ej-ink);
  border-radius: 99px;
  min-width: 36px;
  height: 36px;
  padding: 0 8px;
  justify-content: center;
  gap: 6px;
}
.docbar button:disabled {
  opacity: 0.4;
  cursor: default;
}
.docbar svg,
.corner svg {
  width: 18px;
  height: 18px;
  stroke-width: 1.85;
}
.breadcrumbs {
  flex: 1;
  color: var(--ej-muted);
  min-width: 0;
}
.breadcrumbs > div {
  gap: 6px;
  white-space: nowrap;
}
.breadcrumbs > div > svg {
  width: 14px;
  flex: none;
}
.breadcrumbs strong {
  color: var(--ej-ink);
  overflow: hidden;
  text-overflow: ellipsis;
}
.breadcrumbs button svg {
  width: 15px;
}
.actions {
  gap: 8px;
  margin-left: auto;
}
.docbar .actions button:is(.primary, .mode) {
  border: 1px solid var(--ej-ink);
  padding: 0 14px;
  font-weight: 650;
}
.docbar .actions button.primary,
.docbar :is(.nav-actions, .breadcrumbs) button[aria-pressed='true'] {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: currentColor;
}
.docbar .actions button.primary {
  box-shadow: 2px 2px 0 var(--ej-on-color);
}
.actions .mode svg:last-child {
  width: 14px;
}
.rule {
  display: inline-block;
  background: var(--ej-line);
  width: 1px;
  height: 24px;
  margin: 0 2px;
}
.avatar {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  border: 1px solid currentColor;
  background: var(--studio-violet);
  color: var(--ej-on-color);
  font-size: 12px;
  font-weight: 700;
}
.profile .avatar {
  width: 34px;
  height: 34px;
  font-size: 15px;
}
#app .paper-page {
  max-width: 970px;
  width: min(100%, max(920px, 100vw - 350px));
  margin: 32px auto 0;
  padding: 42px 72px 8vh;
  overflow: visible;
}
#app .wide .paper-page {
  max-width: 1220px;
  width: 100%;
}
.paper-page > input {
  display: block;
  width: 100%;
  font: 850 clamp(26px, 3vw, 36px)/1.35 var(--ej-font);
  letter-spacing: -0.035em;
  outline: none;
  border: 0;
  padding: 0;
  background: var(--ej-surface);
  color: var(--ej-ink);
}
.paper-page > input::placeholder {
  color: var(--ej-muted);
}
.paper-page > .pinned {
  position: sticky;
  top: var(--document-toolbar-top);
  z-index: 12;
}
.byline {
  color: var(--ej-muted);
  gap: 8px;
  margin: 14px 0 24px;
  padding-bottom: 22px;
  font-size: 13px;
  border-bottom: 1px solid var(--ej-line);
}
.byline .rule {
  height: 12px;
  margin: 0 6px;
}
.local {
  display: inline-flex;
  align-items: center;
  margin-left: auto;
  font-size: 12px;
  gap: 6px;
}
.local::before {
  content: '';
  width: 7px;
  height: 7px;
  background: var(--studio-coral);
  border-radius: 50%;
}
.panel {
  position: absolute;
  right: 16px;
  top: calc(100% + 8px);
  box-shadow: var(--ej-shadow-lift);
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: var(--ej-radius);
  width: 235px;
  padding: 12px;
}
.panel p {
  font-size: 13px;
  color: var(--ej-muted);
}
.docbar .panel :is(button, a, label) {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: flex-start;
  gap: 12px;
  border-radius: 9px;
}
.panel label {
  padding: 6px;
}
.panel select,
.panel input {
  padding: 6px;
  background: var(--ej-canvas);
  color: inherit;
  border-radius: 8px;
  border: 1px solid var(--ej-line);
}
.panel input {
  width: 100%;
}
.corner {
  position: fixed;
  bottom: 24px;
  right: 24px;
}
.desk .corner button {
  background: var(--ej-surface);
  box-shadow: var(--ej-shadow);
  border: 1px solid var(--ej-ink);
}
.desk .docbar :is(button:not(:disabled, .theme-mode button), .panel a):hover,
.desk .corner button:hover {
  background: var(--ej-soft);
  color: var(--ej-ink);
}
.desk .docbar .actions button.primary:hover {
  background: var(--ej-ink);
  color: var(--ej-surface);
}
@media (min-width: 1200px) {
  #app .outline .paper-page {
    width: calc(100% - 360px);
  }
  .paper-page .paper:not(.fullscreen) .toc-document {
    left: -256px;
  }
}
@media (max-width: 1000px) {
  .breadcrumbs > div > :is(span, svg),
  .corner,
  .actions .profile,
  .actions .rule {
    display: none;
  }
}
@media (max-width: 850px) {
  .breadcrumbs,
  .actions [title='添加段落'],
  .actions [title='查找'] {
    display: none;
  }
  .docbar {
    gap: 8px;
    padding: 0 14px;
  }
  .nav-actions {
    padding-left: 8px;
  }
}
@media (max-width: 767px) {
  .desk {
    padding: 6px 8px 30px;
    --document-toolbar-top: 64px;
  }
  .docbar {
    min-height: 50px;
    top: 6px;
    gap: 4px;
    padding: 0 10px;
  }
  .nav-actions {
    padding-left: 0;
    border: 0;
  }
  .actions {
    gap: 4px;
  }
  .docbar .actions button:is(.mode, .primary) {
    padding: 0 9px;
    font-size: 13px;
    height: 32px;
  }
  #app .paper-page {
    margin-top: 16px;
    padding: 26px 16px 24px 40px;
    border-radius: 16px;
  }
  .byline {
    font-size: 12px;
    gap: 5px;
    margin: 12px 0 18px;
    padding-bottom: 16px;
    flex-wrap: wrap;
  }
  .byline .rule {
    margin: 0 2px;
  }
  .paper-page .ProseMirror :is(td, th) {
    overflow-wrap: anywhere;
  }
}
@media (max-width: 530px) {
  .logo span,
  .actions .mode > svg:first-child,
  .primary > svg {
    display: none;
  }
  .docbar .actions button:is(.mode, .primary) {
    gap: 2px;
    padding: 0 8px;
  }
  .paper-page > input {
    font-size: clamp(20px, 5.9vw, 26px);
  }
}
@media (max-width: 360px) {
  .byline .rule,
  .byline .rule + span {
    display: none;
  }
  .actions,
  .docbar {
    gap: 0;
  }
  .docbar {
    padding: 0 5px;
  }
  .actions .theme-mode {
    margin-right: 4px;
  }
  .docbar .actions button:is(.mode, .primary) {
    padding: 0 6px;
  }
}
</style>

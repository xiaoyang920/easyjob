<template>
  <section class="directory" aria-labelledby="directory-title">
    <header>
      <div>
        <h1 id="directory-title">协作文档</h1>
        <p>按最近编辑时间排序。协作结束后，作者可在「草稿与审核」中查看文章。</p>
      </div>
      <form role="search" @submit.prevent="search">
        <input
          v-model="input"
          type="search"
          maxlength="100"
          placeholder="搜索协作文档标题"
          aria-label="搜索协作文档标题"
          @search="!input && search()"
        />
        <button aria-label="搜索" title="搜索"><Search :size="17" /></button>
      </form>
    </header>
    <div class="filters" role="group" aria-label="筛选协作文档">
      <button
        v-for="item in filters"
        :key="item.key"
        :aria-pressed="scope === item.key"
        @click="filterBy(item.key)"
      >
        {{ item.name }}
      </button>
      <button
        class="refresh"
        :disabled="loading"
        title="刷新列表"
        aria-label="刷新列表"
        @click="load(page)"
      >
        <RefreshCw :size="16" />
      </button>
    </div>
    <ContentState v-if="loading" kind="loading" title="正在加载协作文档" />
    <ContentState
      v-else-if="failed"
      kind="error"
      title="协作文档暂时无法加载"
      @retry="load(page)"
    />
    <ContentState
      v-else-if="!rows.length"
      kind="empty"
      :title="query ? '没有匹配的协作文档' : '暂无进行中的协作'"
      :description="
        query
          ? '换个标题关键词试试。'
          : scope === 'shared'
            ? '作者直接添加你，或你通过分享链接加入后，文档会出现在这里。'
            : '打开已保存的富文本草稿，点击「多人协作」即可邀请其他人。'
      "
    >
      <button v-if="query" class="clear" @click="clearSearch">清除搜索</button>
    </ContentState>
    <ul v-else>
      <li v-for="doc in rows" :key="doc.session">
        <router-link :to="{ name: 'CollabDraft', params: { session: doc.session } }">
          <span class="icon" :class="{ owner: doc.role === 'OWNER' }"><FileText :size="22" /></span>
          <span class="meta">
            <strong>{{ doc.title?.trim() || '未命名文档' }}</strong>
            <span>{{
              doc.role === 'OWNER' ? '我发起的' : '作者 ' + (doc.ownerName || '未命名用户')
            }}</span>
          </span>
          <span class="role">{{ roles[doc.role] }}</span>
          <time :datetime="new Date(Number(doc.updatedAt)).toISOString()">{{
            localDateTime(new Date(Number(doc.updatedAt)).toISOString(), false)
          }}</time>
          <span class="open"
            >{{ doc.role === 'VIEWER' ? '阅读' : '继续编辑' }} <ArrowUpRight :size="16"
          /></span>
        </router-link>
      </li>
    </ul>
    <nav v-if="!failed && (page > 1 || more)" aria-label="协作文档分页">
      <button :disabled="loading || page === 1" @click="load(page - 1)">上一页</button>
      <span>第 {{ page }} 页</span>
      <button :disabled="loading || !more" @click="load(page + 1)">下一页</button>
    </nav>
  </section>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { ArrowUpRight, FileText, RefreshCw, Search } from '@lucide/vue'
import ContentState from '@/components/ContentState.vue'
import { bindDraftSession } from '@/collab/session'
import { latestRequest } from '@/utils/latestRequest'
import { localDateTime } from '@/utils/displayDate'
import request from '@/utils/request'

const filters = [
  { key: 'all', name: '全部协作' },
  { key: 'owned', name: '我发起的' },
  { key: 'shared', name: '分享给我的' },
]
const roles = { OWNER: '所有者', EDITOR: '可编辑', VIEWER: '可阅读' }
type Doc = {
  session: string
  title: string
  ownerName: string
  role: keyof typeof roles
  updatedAt: number
}
const rows = ref<Doc[]>([])
const scope = ref('all'),
  input = ref(''),
  query = ref('')
const page = ref(1),
  loading = ref(true),
  failed = ref(false),
  more = ref(false)
const requests = latestRequest()
const current = bindDraftSession()

function filterBy(key: string) {
  scope.value = key
  void load(1)
}
function clearSearch() {
  input.value = ''
  search()
}
function search() {
  query.value = input.value.trim()
  void load(1)
}
async function load(number: number) {
  const ticket = requests.begin()
  page.value = number
  failed.value = false
  loading.value = true
  more.value = false
  rows.value = []
  try {
    if (!current()) throw Error()
    const response = await request.get<{ records: Doc[]; hasMore: boolean }>('/collab/documents', {
      params: { scope: scope.value, search: query.value, page: number },
      signal: ticket.signal,
    })
    if (!ticket.isCurrent()) return
    if (!current() || !Array.isArray(response.data?.records)) throw Error()
    if (number > 1 && !response.data.records.length) return void load(1)
    rows.value = response.data.records
    more.value = response.data.hasMore
  } catch {
    if (ticket.isCurrent()) failed.value = true
  } finally {
    if (ticket.isCurrent()) loading.value = false
  }
}
function refresh() {
  if (!document.hidden && !loading.value) void load(page.value)
}
onMounted(() => {
  void load(1)
  document.addEventListener('visibilitychange', refresh)
})
onUnmounted(() => {
  requests.cancel()
  document.removeEventListener('visibilitychange', refresh)
})
</script>

<style scoped>
.directory {
  color: var(--ej-ink);
}
header,
.filters,
nav,
button,
form,
.open,
.icon {
  display: flex;
  align-items: center;
}
header {
  gap: 16px;
  justify-content: space-between;
  flex-wrap: wrap;
}
h1 {
  font-size: 28px;
  margin: 0;
}
p,
.meta > span,
time,
nav {
  color: var(--ej-muted);
  font-size: 13px;
}
p {
  margin: 8px 0 0;
  line-height: 1.8;
}
form,
button,
.role {
  border: 1px solid var(--ej-line);
  border-radius: 30px;
}
form {
  padding-left: 16px;
  background: var(--ej-surface);
  max-width: 100%;
}
input,
button {
  font: inherit;
  color: inherit;
  background: transparent;
  font-size: 13px;
}
input {
  border: 0;
  outline: none;
  min-width: 0;
  flex: 1;
}
form:focus-within,
button:focus-visible,
a:focus-visible {
  outline: 2px solid var(--ej-ink);
  outline-offset: 3px;
}
button {
  cursor: pointer;
  justify-content: center;
  padding: 9px 16px;
  min-height: 38px;
}
form button,
.refresh {
  width: 38px;
  padding: 0;
}
form button {
  border: 0;
}
.filters {
  margin: 24px 0 16px;
  gap: 8px;
  flex-wrap: wrap;
}
.refresh {
  margin-left: auto;
}
button[aria-pressed='true'],
button:not(:disabled):hover,
.owner,
a:hover .open {
  background: var(--studio-lime);
  color: var(--ej-on-color);
  border-color: var(--ej-ink);
}
button:disabled {
  opacity: 0.45;
  cursor: default;
}
ul {
  margin: 0;
  padding: 0;
  list-style: none;
  background: var(--ej-surface);
  border: 1px solid var(--ej-ink);
  border-radius: 20px;
  box-shadow: var(--ej-shadow);
}
li + li {
  border-top: 1px solid var(--ej-line);
}
a {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) auto 150px 110px;
  align-items: center;
  gap: 20px;
  padding: 22px;
  color: inherit;
  text-decoration: none;
  border-radius: 16px;
}
.meta {
  display: grid;
  gap: 6px;
}
.meta > * {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.icon {
  height: 44px;
  border-radius: 13px;
  justify-content: center;
  border: 1px solid var(--ej-ink);
}
.role {
  padding: 5px 11px;
  font-size: 12px;
}
.open {
  justify-content: center;
  gap: 5px;
  border-radius: 24px;
  background: var(--ej-ink);
  color: var(--ej-surface);
  padding: 9px;
  font-size: 13px;
}
nav {
  justify-content: center;
  gap: 16px;
  margin-top: 24px;
}
@media (max-width: 760px) {
  form {
    width: 100%;
  }
  a {
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 12px;
    padding: 18px;
  }
  .icon {
    display: none;
  }
  .role {
    justify-self: end;
  }
  .filters {
    gap: 5px;
  }
  .filters button {
    font-size: 12px;
    padding: 7px 10px;
  }
  .open {
    font-size: 12px;
  }
  h1 {
    font-size: 24px;
  }
}
</style>

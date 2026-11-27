<template>
  <section class="coin-ledger">
    <div class="ledger-head">
      <div>
        <h2>硬币收支明细</h2>
        <span v-if="!loading">共 {{ total }} 条记录</span>
      </div>
      <div class="ledger-filters" role="group" aria-label="筛选收支类型">
        <button
          v-for="item in directions"
          :key="item.value"
          type="button"
          :class="['filter-pill', { active: direction === item.value }]"
          @click="changeDirection(item.value)"
        >
          {{ item.label }}
        </button>
      </div>
    </div>

    <p v-if="error" role="alert" class="ledger-error">
      {{ error }}
      <button type="button" @click="load">重新加载</button>
    </p>
    <ContentState v-if="loading && !rows.length" kind="loading" title="正在加载收支明细" />
    <ContentState
      v-else-if="!rows.length && !error"
      kind="empty"
      title="还没有硬币变动记录"
      description="签到、完成阅读任务、给文章投币或在商城兑换后，每笔明细都会记录在这里。"
    />
    <div v-else class="ledger-list">
      <article v-for="row in rows" :key="row.ledgerId" class="ledger-row">
        <div class="ledger-main">
          <div class="ledger-title">
            <strong>{{ row.remark }}</strong>
            <span class="ledger-badge">{{ row.label }}</span>
          </div>
          <time :datetime="row.createdAt">{{ formatDate(row.createdAt) }}</time>
        </div>
        <div class="ledger-amount">
          <strong :class="row.delta >= 0 ? 'plus' : 'minus'">
            {{ row.delta >= 0 ? `+${row.delta}` : row.delta }} 币
          </strong>
          <small v-if="row.balanceAfter !== null && row.balanceAfter !== undefined">余额 {{ row.balanceAfter }} 枚</small>
        </div>
      </article>

      <div v-if="totalPages > 1" class="ledger-pager">
        <button type="button" class="pager-btn" :disabled="page <= 1 || loading" @click="goPage(page - 1)">上一页</button>
        <span>第 {{ page }} / {{ totalPages }} 页</span>
        <button type="button" class="pager-btn" :disabled="page >= totalPages || loading" @click="goPage(page + 1)">下一页</button>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import request from '@/utils/request'
import ContentState from '@/components/ContentState.vue'
import { errorMessage } from '@/utils/feedback'

type LedgerRow = {
  ledgerId: string
  orderId: string
  businessType: string
  label: string
  refType?: string | null
  refId?: string | null
  remark: string
  delta: number
  balanceAfter?: number | null
  createdAt: string
}

const directions = [
  { value: 'ALL', label: '全部' },
  { value: 'IN', label: '收入' },
  { value: 'OUT', label: '支出' }
] as const

const direction = ref<'ALL' | 'IN' | 'OUT'>('ALL')
const page = ref(1)
const size = 20
const total = ref(0)
const rows = ref<LedgerRow[]>([])
const loading = ref(false)
const error = ref('')
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / size)))
const formatter = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })

function formatDate(value: string) {
  const ts = Date.parse(value)
  return Number.isNaN(ts) ? value : formatter.format(ts)
}

function changeDirection(next: 'ALL' | 'IN' | 'OUT') {
  if (direction.value === next) return
  direction.value = next
  page.value = 1
  void load()
}

function goPage(next: number) {
  if (next < 1 || next > totalPages.value) return
  page.value = next
  void load()
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res: any = await request.get('/coins/ledger', {
      params: { page: page.value, size, direction: direction.value }
    })
    rows.value = Array.isArray(res.data?.list) ? res.data.list : []
    total.value = Number(res.data?.total || 0)
  } catch (e) {
    error.value = '收支明细加载失败：' + errorMessage(e, '请重试')
  } finally {
    loading.value = false
  }
}

defineExpose({ load })
onMounted(() => { void load() })
</script>

<style scoped>
.ledger-head { display: flex; align-items: center; justify-content: space-between; gap: 16px; margin-bottom: 18px; flex-wrap: wrap; }
.ledger-head h2 { font-size: 18px; margin: 0 0 4px; }
.ledger-head span { font-size: 12px; color: var(--ej-muted); }
.ledger-filters { display: flex; gap: 8px; }
.filter-pill { border: 1px solid var(--ej-line); border-radius: 99px; background: var(--ej-surface); color: var(--ej-muted); padding: 7px 14px; font: inherit; font-size: 12px; cursor: pointer; }
.filter-pill.active { border-color: var(--ej-ink); background: var(--ej-ink); color: var(--ej-surface); font-weight: 600; }
.ledger-error { padding: 14px 18px; border-radius: 12px; background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface)); font-size: 13px; }
.ledger-error button { margin-left: 10px; border: 0; background: transparent; text-decoration: underline; color: inherit; cursor: pointer; }
.ledger-list { display: flex; flex-direction: column; gap: 12px; }
.ledger-row { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 16px 20px; border: 1px solid var(--ej-line); border-radius: 16px; background: var(--ej-surface); }
.ledger-main { min-width: 0; display: flex; flex-direction: column; gap: 6px; }
.ledger-title { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
.ledger-title strong { font-size: 14px; }
.ledger-badge { font-size: 11px; padding: 2px 8px; border-radius: 99px; background: var(--ej-canvas); color: var(--ej-muted); }
.ledger-main time { font-size: 12px; color: var(--ej-muted); }
.ledger-amount { text-align: right; flex-shrink: 0; }
.ledger-amount strong { display: block; font-size: 16px; }
.ledger-amount strong.plus { color: #2b8a3e; }
.ledger-amount strong.minus { color: #c95d28; }
.ledger-amount small { font-size: 11px; color: var(--ej-muted); }
.ledger-pager { display: flex; align-items: center; justify-content: center; gap: 14px; margin-top: 10px; font-size: 13px; color: var(--ej-muted); }
.pager-btn { border: 1px solid var(--ej-ink); border-radius: 99px; background: var(--ej-surface); color: var(--ej-ink); padding: 7px 14px; font: inherit; font-size: 12px; cursor: pointer; }
.pager-btn:disabled { opacity: 0.45; cursor: not-allowed; }
</style>

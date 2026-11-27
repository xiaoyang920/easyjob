<template>
  <Teleport to="body">
    <div v-if="open" class="coin-modal-mask" role="presentation" @click.self="close">
      <div class="coin-modal" role="dialog" aria-modal="true" aria-labelledby="coin-dialog-title">
        <header class="coin-modal-head">
          <div>
            <h3 id="coin-dialog-title">给文章投币</h3>
            <p class="coin-modal-sub">{{ isOriginal ? '每篇只能投一次，可选 1 或 2 枚' : '转载文章只能投一次，每次 1 枚' }}</p>
          </div>
          <button type="button" class="close-btn" aria-label="关闭" @click="close">✕</button>
        </header>

        <div class="balance-bar">
          <span>我的可用硬币</span>
          <strong>{{ loadingBalance ? '读取中…' : balance === null ? '暂不可用' : `${balance} 枚` }}</strong>
          <RouterLink class="earn-link" to="/growth-shop?tab=tasks" @click="close">去领硬币 ↗</RouterLink>
        </div>

        <div :class="['coin-options', { 'coin-options-single': !isOriginal }]">
          <button
            type="button"
            :class="['coin-choice', { selected: selectedCount === 1 }]"
            :disabled="maxAddable < 1 || submitting"
            @click="selectedCount = 1"
          >
            <strong>1 枚硬币</strong>
            <span>赠送 +60 秒阅读成长</span>
          </button>
          <button
            v-if="isOriginal"
            type="button"
            :class="['coin-choice', { selected: selectedCount === 2 }]"
            :disabled="maxAddable < 2 || submitting"
            @click="selectedCount = 2"
          >
            <strong>2 枚硬币</strong>
            <span>赠送 +120 秒阅读成长</span>
          </button>
        </div>

        <label v-if="!hasLiked" class="like-check">
          <input v-model="alsoLike" type="checkbox" :disabled="submitting" />
          <span>同时点赞这篇文章</span>
        </label>

        <p class="coin-rule">
          投币不可撤销。作者文章累计每获投 5 枚自动结算 1 枚（其余 4/5 回收销毁）。
          读者投币每日最多获赠 5 枚对应的阅读成长时长。
        </p>

        <p v-if="errorMsg" role="alert" class="coin-error">{{ errorMsg }}</p>

        <footer class="coin-modal-foot">
          <button type="button" class="btn-secondary" :disabled="submitting" @click="close">取消</button>
          <button
            v-if="insufficient"
            type="button"
            class="btn-primary"
            @click="goEarn"
          >
            余额不足，去做任务领币
          </button>
          <button
            v-else
            type="button"
            class="btn-primary"
            :disabled="submitting || loadingBalance || maxAddable < 1"
            @click="submit"
          >
            {{ submitting ? '投币中…' : `确认投 ${selectedCount} 枚硬币` }}
          </button>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import request from '@/utils/request'
import { errorMessage } from '@/utils/feedback'

export type CoinResult = {
  articleId: string
  articleCoinCount: number
  userCoinedCount: number
  balance: number
  liked: boolean
  likeCount: number
  growthBonusSeconds: number
  authorSettledCoins: number
}

const props = defineProps<{
  open: boolean
  articleId: string | number
  userCoinedCount: number
  isOriginal: boolean
  hasLiked: boolean
}>()

const emit = defineEmits<{
  'update:open': [value: boolean]
  coined: [result: CoinResult]
}>()

const router = useRouter()
const balance = ref<number | null>(null)
const loadingBalance = ref(false)
const submitting = ref(false)
const errorMsg = ref('')
const selectedCount = ref<1 | 2>(1)
const alsoLike = ref(true)
const pendingRequestId = ref<string | null>(null)

const maxAddable = computed(() => props.userCoinedCount > 0 ? 0 : props.isOriginal ? 2 : 1)
const insufficient = computed(() => !pendingRequestId.value && balance.value !== null && balance.value < selectedCount.value)

async function refreshBalance() {
  balance.value = null
  const res = await request.get('/coins/summary')
  if (typeof res.data?.currentBalance !== 'number') throw new Error('余额数据不可用')
  balance.value = res.data.currentBalance
}

watch(() => props.open, async value => {
  if (!value) return
  errorMsg.value = ''
  if (!pendingRequestId.value) {
    selectedCount.value = maxAddable.value === 2 ? 2 : 1
    alsoLike.value = !props.hasLiked
  }
  loadingBalance.value = true
  try {
    await refreshBalance()
    if (!pendingRequestId.value && balance.value === 1 && selectedCount.value === 2) {
      selectedCount.value = 1
    }
  } catch (e) {
    errorMsg.value = '读取硬币余额失败：' + errorMessage(e, '请重试')
  } finally {
    loadingBalance.value = false
  }
}, { immediate: true })

watch([selectedCount, alsoLike], () => {
  pendingRequestId.value = null
  errorMsg.value = ''
})

function close() {
  if (submitting.value) return
  emit('update:open', false)
}

function goEarn() {
  emit('update:open', false)
  void router.push({ path: '/growth-shop', query: { tab: 'tasks' } })
}

async function submit() {
  if (submitting.value || maxAddable.value < selectedCount.value) return
  submitting.value = true
  errorMsg.value = ''
  try {
    pendingRequestId.value ??= crypto.randomUUID()
    const res = await request.post(`/action/article/${props.articleId}/coin`, {
      count: selectedCount.value,
      alsoLike: !props.hasLiked && alsoLike.value,
      requestId: pendingRequestId.value
    })
    if (res.code !== 200 || !res.data) {
      throw Object.assign(new Error(res.message || '投币失败，请重试'), { code: res.code })
    }
    const result = res.data as CoinResult
    balance.value = result.balance
    pendingRequestId.value = null
    emit('coined', result)
    emit('update:open', false)
  } catch (error) {
    const code = error instanceof Error ? (error as Error & { code?: unknown }).code : undefined
    if (typeof code === 'number' && code >= 400 && code < 500 && code !== 408) {
      pendingRequestId.value = null
      try { await refreshBalance() } catch { /* Keep the original submission error visible. */ }
    }
    errorMsg.value = errorMessage(error, '投币失败，请重试')
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.coin-modal-mask { position: fixed; inset: 0; z-index: 2200; background: rgba(15, 23, 42, 0.45); display: grid; place-items: center; padding: 16px; }
.coin-modal { width: min(460px, 100%); border: 1px solid var(--ej-ink); border-radius: 20px; background: var(--ej-surface); color: var(--ej-ink); box-shadow: 0 22px 60px rgba(0, 0, 0, 0.24); padding: 24px; display: flex; flex-direction: column; gap: 16px; }
.coin-modal-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.coin-modal-head h3 { margin: 0; font-size: 20px; }
.coin-modal-sub { margin: 4px 0 0; font-size: 12px; color: var(--ej-muted); }
.close-btn { border: 0; background: transparent; color: var(--ej-muted); font-size: 18px; cursor: pointer; padding: 4px 8px; }
.balance-bar { display: flex; align-items: center; gap: 10px; padding: 12px 14px; border-radius: 12px; background: var(--ej-canvas); border: 1px solid var(--ej-line); font-size: 13px; }
.balance-bar strong { font-size: 16px; }
.earn-link { margin-left: auto; font-size: 12px; color: var(--ej-ink); text-decoration: none; font-weight: 600; }
.coin-options { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.coin-options-single { grid-template-columns: 1fr; }
.coin-choice { border: 1.5px solid var(--ej-line); border-radius: 16px; background: var(--ej-surface); color: var(--ej-ink); padding: 18px 14px; cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 6px; font: inherit; transition: border-color 0.15s ease, transform 0.15s ease; }
.coin-choice strong { font-size: 17px; }
.coin-choice span { font-size: 12px; color: var(--ej-muted); }
.coin-choice.selected { border-color: var(--ej-ink); background: var(--studio-lime-soft); color: var(--ej-on-color); }
.coin-choice.selected span { color: var(--ej-on-color); opacity: 0.85; }
.coin-choice:disabled { opacity: 0.45; cursor: not-allowed; }
.like-check { display: inline-flex; align-items: center; gap: 8px; font-size: 13px; cursor: pointer; user-select: none; }
.coin-rule { margin: 0; font-size: 12px; line-height: 1.65; color: var(--ej-muted); }
.coin-error { margin: 0; padding: 10px 12px; border-radius: 10px; background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface)); font-size: 12px; color: #9c2b1c; }
.coin-modal-foot { display: flex; justify-content: flex-end; gap: 10px; margin-top: 4px; }
.btn-secondary, .btn-primary { border: 1px solid var(--ej-ink); border-radius: 99px; padding: 10px 18px; font: inherit; font-size: 13px; cursor: pointer; }
.btn-secondary { background: var(--ej-surface); color: var(--ej-ink); }
.btn-primary { background: var(--studio-lime); color: var(--ej-on-color); font-weight: 650; }
.btn-primary:disabled, .btn-secondary:disabled { opacity: 0.45; cursor: not-allowed; }
</style>

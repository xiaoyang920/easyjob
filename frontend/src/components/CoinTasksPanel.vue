<template>
  <section class="coin-tasks">
    <p v-if="error" role="alert" class="coin-feedback error">
      {{ error }}
      <button type="button" @click="load">重新加载</button>
    </p>
    <p v-if="notice" role="status" class="coin-feedback">{{ notice }}</p>

    <ContentState v-if="loading && !summary" kind="loading" title="正在加载硬币任务" />
    <template v-else-if="summary">
      <div class="coin-hero-grid">
        <article class="coin-card checkin-card">
          <div class="card-head">
            <div>
              <span class="eyebrow">每日签到 · 阅读满 {{ checkinRequiredSeconds }} 秒自动签到</span>
              <h3>已连续签到 {{ summary.checkin.currentStreak }} 天</h3>
            </div>
            <span v-if="summary.checkin.checkedInToday" class="status-tag claimed">今日已签到</span>
            <button
              v-else-if="summary.todayReadSeconds >= checkinRequiredSeconds"
              type="button"
              class="action-btn primary"
              :disabled="busy === 'DAILY_CHECKIN'"
              @click="handleCheckin"
            >
              {{ busy === 'DAILY_CHECKIN' ? '签到中…' : `补领签到 +${summary.checkin.baseReward} 币` }}
            </button>
            <RouterLink v-else class="action-btn primary" to="/">去阅读文章</RouterLink>
          </div>
          <p class="card-desc">
            每日有效阅读他人公开文章累计满 {{ checkinRequiredSeconds }} 秒自动签到 +{{ summary.checkin.baseReward }} 硬币，每连续签到 {{ summary.checkin.streakCycle }} 天额外 +{{ summary.checkin.streakBonus }} 硬币
            （今日已读 {{ Math.min(summary.todayReadSeconds, checkinRequiredSeconds) }} / {{ checkinRequiredSeconds }} 秒 · 距离下次连签奖励还差 {{ summary.checkin.daysToNextBonus }} 天 · 累计 {{ summary.checkin.totalDays }} 天）。
          </p>
          <ol class="streak-strip" aria-label="7天连签进度">
            <li
              v-for="day in summary.checkin.streakCycle"
              :key="day"
              :class="['streak-cell', { done: streakDayFilled(day), bonus: day === summary.checkin.streakCycle }]"
            >
              <span>第 {{ day }} 天</span>
              <strong>+{{ day === summary.checkin.streakCycle ? summary.checkin.baseReward + summary.checkin.streakBonus : summary.checkin.baseReward }}</strong>
            </li>
          </ol>
        </article>

        <article class="coin-card pool-card">
          <span class="eyebrow">文章投币与创作收益</span>
          <h3>获投结算进度：{{ summary.authorCoinPool.pendingReceivedCoins }} / {{ summary.authorCoinPool.settleStep }} 枚</h3>
          <div class="progress-track" aria-hidden="true">
            <span
              class="progress-fill"
              :style="{ width: `${Math.min(100, (summary.authorCoinPool.pendingReceivedCoins / summary.authorCoinPool.settleStep) * 100)}%` }"
            />
          </div>
          <p class="card-desc">
            文章获投采用 4/5 回收机制：你的公开文章累计每获投 {{ summary.authorCoinPool.settleStep }} 枚硬币，自动向你的账户结算 +1 硬币（其余 4 枚系统回收销毁）。
            历史累计获投 {{ summary.authorCoinPool.totalReceivedCoins }} 枚，已自动结算 {{ summary.authorCoinPool.totalSettledCoins }} 枚。
          </p>
          <div class="sub-metric">
            <span>今日投币成长奖励</span>
            <strong>{{ summary.coinGrowthReward.rewardedCoinsToday }} / {{ summary.coinGrowthReward.maxDailyCoins }} 枚</strong>
            <small>每投 1 枚赠送 +{{ summary.coinGrowthReward.secondsPerCoin }} 秒阅读成长</small>
          </div>
        </article>
      </div>

      <div class="task-section-head">
        <h2>成长与日常任务</h2>
        <span>今日有效阅读 {{ formatMinutes(summary.todayReadSeconds) }} · 累计已获得 {{ summary.totalEarned }} 枚硬币</span>
      </div>

      <div class="task-list">
        <article v-for="task in summary.tasks" :key="task.code" class="task-row">
          <div class="task-info">
            <div class="task-title-line">
              <h3>{{ task.title }}</h3>
              <span class="task-pill">{{ task.periodType === 'ONCE' ? '一次性' : '每日' }}</span>
              <span class="task-reward">+{{ task.rewardCoins }} 币</span>
            </div>
            <p>{{ task.description }}</p>
            <div class="task-progress-line">
              <div class="progress-track compact" aria-hidden="true">
                <span class="progress-fill" :style="{ width: `${Math.min(100, (task.progress / Math.max(1, task.target)) * 100)}%` }" />
              </div>
              <small>{{ formatProgress(task) }}</small>
            </div>
          </div>
          <div class="task-cta">
            <button
              v-if="task.status === 'CLAIMABLE'"
              type="button"
              class="action-btn primary"
              :disabled="busy === task.code"
              @click="handleClaim(task.code)"
            >
              {{ busy === task.code ? '领取中…' : `领取 +${task.rewardCoins} 币` }}
            </button>
            <span v-else-if="task.status === 'CLAIMED'" class="status-tag claimed">已完成</span>
            <RouterLink v-else-if="task.code === 'PROFILE_COMPLETE'" class="action-btn" to="/edit-profile">去完善资料</RouterLink>
            <RouterLink v-else class="action-btn" to="/">去阅读文章</RouterLink>
          </div>
        </article>
      </div>
    </template>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import request from '@/utils/request'
import ContentState from '@/components/ContentState.vue'
import { errorMessage } from '@/utils/feedback'

type CoinTaskItem = {
  code: string
  title: string
  description: string
  rewardCoins: number
  periodType: 'DAILY' | 'ONCE'
  status: 'LOCKED' | 'CLAIMABLE' | 'CLAIMED'
  progress: number
  target: number
  unit: string
}

type CoinSummary = {
  currentBalance: number
  totalEarned: number
  todayReadSeconds: number
  checkin: {
    checkedInToday: boolean
    currentStreak: number
    longestStreak: number
    totalDays: number
    daysToNextBonus: number
    baseReward: number
    streakCycle: number
    streakBonus: number
    requiredReadSeconds?: number
  }
  authorCoinPool: {
    pendingReceivedCoins: number
    settleStep: number
    totalReceivedCoins: number
    totalSettledCoins: number
  }
  coinGrowthReward: {
    rewardedCoinsToday: number
    maxDailyCoins: number
    secondsPerCoin: number
  }
  tasks: CoinTaskItem[]
}

const emit = defineEmits<{ balance: [value: number]; updated: [] }>()
const summary = ref<CoinSummary>()
const loading = ref(false)
const busy = ref('')
const error = ref('')
const notice = ref('')

const checkinRequiredSeconds = computed(() => summary.value?.checkin.requiredReadSeconds ?? 15)

function streakDayFilled(day: number) {
  if (!summary.value) return false
  const { currentStreak, streakCycle, checkedInToday } = summary.value.checkin
  if (currentStreak <= 0) return false
  const mod = currentStreak % streakCycle
  const filled = mod === 0 ? (checkedInToday ? streakCycle : 0) : mod
  return day <= filled
}

function formatMinutes(seconds: number) {
  const mins = Math.floor(Math.max(0, seconds) / 60)
  const rem = Math.max(0, seconds) % 60
  return mins > 0 ? `${mins} 分 ${rem} 秒` : `${rem} 秒`
}

function formatProgress(task: CoinTaskItem) {
  if (task.unit === '秒') {
    if (task.target < 60) {
      return `${task.progress} / ${task.target} 秒`
    }
    return `${Math.floor(task.progress / 60)} / ${Math.floor(task.target / 60)} 分钟`
  }
  return `${task.progress} / ${task.target} ${task.unit}`
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const res: any = await request.get('/coins/summary')
    summary.value = res.data
    if (typeof res.data?.currentBalance === 'number') {
      emit('balance', res.data.currentBalance)
    }
  } catch (e) {
    error.value = '硬币任务加载失败：' + errorMessage(e, '请重试')
  } finally {
    loading.value = false
  }
}

async function handleCheckin() {
  if (busy.value) return
  busy.value = 'DAILY_CHECKIN'
  notice.value = ''
  try {
    const res: any = await request.post('/coins/checkin')
    const data = res.data
    if (data.alreadyCheckedIn) {
      notice.value = '今天已经签到过了。'
    } else if (data.streakBonus > 0) {
      notice.value = `签到成功！连续 ${data.currentStreak} 天，获得 +${data.rewardCoins} 硬币（含连签额外奖励 +${data.streakBonus}）。`
    } else {
      notice.value = `签到成功！获得 +${data.rewardCoins} 硬币，当前连续签到 ${data.currentStreak} 天。`
    }
    if (typeof data.balance === 'number') emit('balance', data.balance)
    emit('updated')
    await load()
  } catch (e) {
    notice.value = errorMessage(e, '签到失败，请重试')
  } finally {
    busy.value = ''
  }
}

async function handleClaim(code: string) {
  if (busy.value) return
  if (code === 'DAILY_CHECKIN') {
    await handleCheckin()
    return
  }
  busy.value = code
  notice.value = ''
  try {
    const res: any = await request.post(`/coins/tasks/${code}/claim`)
    const data = res.data
    notice.value = data.alreadyClaimed ? '这项任务已经领取过了。' : `领取成功！获得 +${data.rewardCoins} 硬币。`
    if (typeof data.balance === 'number') emit('balance', data.balance)
    emit('updated')
    await load()
  } catch (e) {
    notice.value = errorMessage(e, '领取失败，请重试')
  } finally {
    busy.value = ''
  }
}

defineExpose({ load })
onMounted(() => { void load() })
</script>

<style scoped>
.coin-tasks { display: flex; flex-direction: column; gap: 22px; }
.coin-feedback { padding: 14px 18px; border-radius: 12px; background: var(--studio-lime-soft); color: var(--ej-on-color); font-size: 13px; margin: 0; }
.coin-feedback.error { background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface)); }
.coin-feedback button { margin-left: 10px; border: 0; background: transparent; text-decoration: underline; color: inherit; cursor: pointer; }
.coin-hero-grid { display: grid; grid-template-columns: 1.35fr 1fr; gap: 20px; }
.coin-card { padding: 24px; border: 1px solid var(--ej-ink); border-radius: 20px; background: var(--ej-surface); box-shadow: var(--ej-shadow); display: flex; flex-direction: column; gap: 14px; }
.card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.eyebrow { display: inline-block; font-size: 11px; color: var(--ej-muted); margin-bottom: 4px; }
.coin-card h3 { font-size: 20px; margin: 0; }
.card-desc { font-size: 12px; color: var(--ej-muted); line-height: 1.7; margin: 0; }
.streak-strip { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 8px; list-style: none; padding: 0; margin: 4px 0 0; }
.streak-cell { border: 1px solid var(--ej-line); border-radius: 12px; padding: 10px 6px; text-align: center; background: var(--ej-canvas); display: flex; flex-direction: column; gap: 4px; }
.streak-cell span { font-size: 11px; color: var(--ej-muted); }
.streak-cell strong { font-size: 15px; }
.streak-cell.bonus { border-style: dashed; border-color: var(--ej-ink); }
.streak-cell.done { background: var(--studio-lime-soft); border-color: var(--ej-ink); color: var(--ej-on-color); }
.streak-cell.done span { color: var(--ej-on-color); opacity: 0.8; }
.progress-track { height: 8px; border-radius: 99px; background: var(--ej-canvas); border: 1px solid var(--ej-line); overflow: hidden; }
.progress-track.compact { width: 180px; max-width: 100%; height: 6px; }
.progress-fill { display: block; height: 100%; background: var(--studio-lime); transition: width 0.25s ease; }
.sub-metric { margin-top: auto; padding-top: 12px; border-top: 1px solid var(--ej-line); display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; font-size: 12px; }
.sub-metric strong { font-size: 15px; }
.sub-metric small { color: var(--ej-muted); }
.task-section-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.task-section-head h2 { font-size: 18px; margin: 0; }
.task-section-head span { font-size: 12px; color: var(--ej-muted); }
.task-list { display: flex; flex-direction: column; gap: 14px; }
.task-row { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 20px 24px; border: 1px solid var(--ej-line); border-radius: 18px; background: var(--ej-surface); }
.task-info { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 8px; }
.task-title-line { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.task-title-line h3 { font-size: 16px; margin: 0; }
.task-pill { font-size: 11px; padding: 2px 8px; border-radius: 99px; background: var(--ej-canvas); color: var(--ej-muted); }
.task-reward { font-size: 12px; font-weight: 700; padding: 2px 9px; border-radius: 99px; background: var(--ej-accent-soft); }
.task-info p { margin: 0; font-size: 13px; color: var(--ej-muted); }
.task-progress-line { display: flex; align-items: center; gap: 10px; }
.task-progress-line small { font-size: 12px; color: var(--ej-muted); }
.action-btn { display: inline-flex; align-items: center; justify-content: center; border: 1px solid var(--ej-ink); border-radius: 99px; padding: 10px 18px; font: inherit; font-size: 13px; background: var(--ej-surface); color: var(--ej-ink); text-decoration: none; cursor: pointer; white-space: nowrap; }
.action-btn.primary { background: var(--studio-lime); font-weight: 650; color: var(--ej-on-color); }
.action-btn:disabled { opacity: 0.48; cursor: not-allowed; }
.action-btn:not(:disabled):hover { box-shadow: var(--ej-shadow); }
.status-tag.claimed { display: inline-flex; padding: 8px 14px; border-radius: 99px; background: var(--ej-canvas); color: var(--ej-muted); font-size: 12px; }
@media (max-width: 820px) {
  .coin-hero-grid { grid-template-columns: 1fr; }
  .streak-strip { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .task-row { flex-direction: column; align-items: stretch; }
  .task-cta .action-btn { width: 100%; }
}
</style>

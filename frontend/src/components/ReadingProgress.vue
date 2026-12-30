<template>
  <section class="reading-progress" v-if="progress">
    <div class="reading-heading"><strong>阅读等级 L{{ progress.level }}</strong><span>累计 {{ readingDuration(progress.totalSeconds) }}</span></div>
    <div class="reading-meter" role="progressbar" :aria-valuenow="percent" aria-valuemin="0" aria-valuemax="100"><i :style="{ width: `${percent}%` }"></i></div>
    <p>{{ progress.nextLevel === null ? '已达到当前最高等级，阅读时间继续累计' : `距离 L${progress.nextLevel} 还需有效阅读 ${readingDuration(progress.secondsToNext)}` }}</p>
    <small v-if="status">{{ status }}</small>
    <small v-if="progress.purchasedSeconds">实际阅读 {{ readingDuration(progress.naturalSeconds || 0) }} · 兑换成长 {{ readingDuration(progress.purchasedSeconds) }}</small>
  </section>
</template>
<script setup lang="ts">
import { computed } from 'vue'
import { readingDuration, type ReadingProgress } from '@/utils/readingGrowth'
const props = defineProps<{ progress?: ReadingProgress; status?: string }>()
const percent = computed(() => {
  const p = props.progress
  if (!p || p.nextLevel === null) return 100
  const floor = p.rules.find(r => r.level === p.level)?.minSeconds || 0
  const ceiling = p.rules.find(r => r.level === p.nextLevel)?.minSeconds || 0
  return Math.max(0, Math.min(100, Math.round((p.totalSeconds - floor) / Math.max(1, ceiling - floor) * 100)))
})
</script>
<style scoped>
.reading-progress { padding: 14px 16px; background: var(--ej-surface); border: 1px solid var(--ej-line); border-radius: 10px; }
.reading-heading { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; font-size: 13px; }
.reading-heading span, p, small { color: var(--ej-muted); }
.reading-meter { height: 5px; margin: 12px 0 10px; border-radius: 8px; background: var(--ej-soft); overflow: hidden; }
.reading-meter i { display: block; height: 100%; background: var(--ej-accent); transition: width .35s ease; color: var(--ej-on-accent); }
p { margin: 0; font-size: 12px; line-height: 1.6; } small { display: block; margin-top: 8px; font-size: 11px; }
@media (prefers-reduced-motion: reduce) { .reading-meter i { transition: none; } }
</style>

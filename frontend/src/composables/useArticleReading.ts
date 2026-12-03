import { computed, ref, watch } from 'vue'
import { useSessionStore } from '@/stores/session'
import { accountPreferenceKey } from '@/utils/accountStorage'

const STORAGE_KEY = 'easyjob:article-reading:v1'

function readPreference() {
  let saved: { scale?: unknown; wide?: unknown } = {}
  try { saved = JSON.parse(localStorage.getItem(accountPreferenceKey(STORAGE_KEY)) || '{}') || {} } catch { /* Optional browser storage. */ }
  return {
    scale: typeof saved.scale === 'number' && Number.isInteger(saved.scale) && saved.scale >= 90 && saved.scale <= 150 ? saved.scale : 100,
    wide: saved.wide === true,
  }
}

export function useArticleReading() {
  const session = useSessionStore()
  const saved = readPreference()
  const scale = ref(saved.scale)
  const wide = ref(saved.wide)
  const style = computed(() => ({ '--article-reading-scale': String(scale.value / 100) }))
  function resize(delta: number) { scale.value = Math.max(90, Math.min(150, scale.value + delta)) }

  let loading = false
  watch(() => session.userId, () => {
    const next = readPreference()
    loading = true
    scale.value = next.scale
    wide.value = next.wide
    loading = false
  }, { flush: 'sync' })
  watch([scale, wide], () => {
    if (loading) return
    try { localStorage.setItem(accountPreferenceKey(STORAGE_KEY), JSON.stringify({ scale: scale.value, wide: wide.value })) } catch { /* Keep reading usable. */ }
  }, { flush: 'sync' })
  return { scale, wide, style, resize }
}

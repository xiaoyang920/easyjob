import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useSessionStore } from '@/stores/session'
import { accountPreferenceKey } from '@/utils/accountStorage'

export function useResizablePanelWidth(options: { storageKey: string; defaultWidth: number; reservedWidth?: number }) {
  const session = useSessionStore()
  const minimum = 360, maximumLimit = 800
  function read() {
    try {
      const value = Number(localStorage.getItem(accountPreferenceKey(options.storageKey)))
      if (Number.isFinite(value) && value >= minimum && value <= maximumLimit) return value
    } catch { /* Keep resizing available when browser storage is disabled. */ }
    return options.defaultWidth
  }

  const preferredWidth = ref(read())
  const viewportWidth = ref(window.innerWidth)
  const maximum = computed(() => Math.max(minimum, Math.min(maximumLimit, viewportWidth.value - (options.reservedWidth ?? 632))))
  let pending: { key: string; width: number } | undefined
  let saveTimer: ReturnType<typeof setTimeout> | undefined
  function save() {
    clearTimeout(saveTimer)
    if (!pending) return
    try { localStorage.setItem(pending.key, String(pending.width)) } catch { /* Session resizing still works. */ }
    pending = undefined
  }
  const width = computed({
    get: () => Math.max(minimum, Math.min(maximum.value, preferredWidth.value)),
    set: (value: number) => {
      if (!Number.isFinite(value)) return
      const next = Math.round(Math.max(minimum, Math.min(maximum.value, value)))
      if (next === preferredWidth.value) return
      preferredWidth.value = next
      try { pending = { key: accountPreferenceKey(options.storageKey), width: next } } catch { return }
      clearTimeout(saveTimer)
      saveTimer = setTimeout(save, 200)
    }
  })
  watch(() => session.userId, () => {
    save()
    preferredWidth.value = read()
  }, { flush: 'sync' })
  function resize() { viewportWidth.value = window.innerWidth }
  window.addEventListener('resize', resize)
  onBeforeUnmount(() => {
    window.removeEventListener('resize', resize)
    save()
  })
  return { width, minimum, maximum, viewportWidth }
}

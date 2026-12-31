import { computed, ref, watch } from 'vue'
import { useSessionStore } from '@/stores/session'
import { accountPreferenceKey } from '@/utils/accountStorage'

import { getChatModels, type ChatModel, type ModelProvider, type ThinkingLevel } from '@/services/agent'
export type { ModelProvider, ThinkingLevel } from '@/services/agent'

export function useChatModels() {
  const thinkingLevelLabels: Record<ThinkingLevel, string> = {
    low: '低',
    medium: '中',
    high: '高',
    xhigh: '极高',
  }
  const session = useSessionStore()
  const preferredModelKey = 'easyjob:chat-model'
  const preferredThinkingKey = 'easyjob:chat-thinking-level'
  function readPreference(key: string) {
    try { return localStorage.getItem(accountPreferenceKey(key)) } catch { return null }
  }
  function savePreference(key: string, value: string) {
    try { localStorage.setItem(accountPreferenceKey(key), value) } catch { /* Model selection still works in the current view. */ }
  }
  const chatModels = ref<ChatModel[]>([])
  const selectedModelProvider = ref<ModelProvider | ''>('')
  const selectedThinkingLevel = ref<ThinkingLevel | ''>('')
  const rememberedThinkingLevel = ref<ThinkingLevel | ''>((readPreference(preferredThinkingKey) as ThinkingLevel | null) || '')
  const chatModelsLoading = ref(false)
  const chatModelsFailed = ref(false)
  const webSearchAvailable = ref(true)
  const currentChatModel = computed(() => chatModels.value.find(model => model.provider === selectedModelProvider.value))
  const thinkingLevelOptions = computed(() =>
    (currentChatModel.value?.thinkingLevels || []).map(level => ({ value: level, label: thinkingLevelLabels[level] || level }))
  )

  function syncThinkingLevel(model?: ChatModel) {
    const levels = model?.thinkingLevels || []
    if (!levels.length) {
      selectedThinkingLevel.value = ''
      return
    }
    const saved = (rememberedThinkingLevel.value || readPreference(preferredThinkingKey)) as ThinkingLevel | null
    selectedThinkingLevel.value = (saved && levels.includes(saved))
      ? saved
      : (model?.defaultThinkingLevel && levels.includes(model.defaultThinkingLevel) ? model.defaultThinkingLevel : levels[0])
  }

  let defaultProvider: ModelProvider | null = null
  function applyPreference() {
    rememberedThinkingLevel.value = (readPreference(preferredThinkingKey) as ThinkingLevel | null) || ''
    const saved = readPreference(preferredModelKey)
    const preferred = chatModels.value.find(model => model.provider === saved)
    selectedModelProvider.value = preferred?.provider ?? defaultProvider ?? ''
    syncThinkingLevel(currentChatModel.value)
  }
  watch(() => session.userId, applyPreference, { flush: 'sync' })

  async function loadChatModels() {
    chatModelsLoading.value = true
    chatModelsFailed.value = false
    try {
      const { data } = await getChatModels()
      if (!Array.isArray(data?.models)) throw new Error('模型列表格式无效')
      chatModels.value = data.models
      defaultProvider = data.defaultProvider
      webSearchAvailable.value = data.webSearchAvailable !== false
      applyPreference()
    } catch {
      chatModelsFailed.value = true
    } finally {
      chatModelsLoading.value = false
    }
  }

  function selectChatModel(provider: string, thinkingLevel: string) {
    selectedModelProvider.value = provider as ModelProvider
    savePreference(preferredModelKey, selectedModelProvider.value)
    if (thinkingLevel) {
      selectedThinkingLevel.value = thinkingLevel as ThinkingLevel
      rememberedThinkingLevel.value = thinkingLevel as ThinkingLevel
      savePreference(preferredThinkingKey, thinkingLevel)
    } else {
      syncThinkingLevel(currentChatModel.value)
    }
  }
  return { chatModels, selectedModelProvider, selectedThinkingLevel, rememberedThinkingLevel, chatModelsLoading, chatModelsFailed, webSearchAvailable, thinkingLevelOptions, loadChatModels, selectChatModel }
}

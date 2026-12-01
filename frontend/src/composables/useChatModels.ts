import { computed, ref } from 'vue'
import request from '@/utils/request'

export type ModelProvider = 'deepseek' | 'gemini' | 'gemini-neon'
export type ThinkingLevel = 'low' | 'medium' | 'high' | 'xhigh'
type ChatModel = {
  provider: ModelProvider
  label: string
  thinkingLevels?: ThinkingLevel[]
  defaultThinkingLevel?: ThinkingLevel | null
}

export function useChatModels() {
  const thinkingLevelLabels: Record<ThinkingLevel, string> = {
    low: '低',
    medium: '中',
    high: '高',
    xhigh: '极高',
  }
  const chatModels = ref<ChatModel[]>([])
  const selectedModelProvider = ref<ModelProvider | ''>('')
  const selectedThinkingLevel = ref<ThinkingLevel | ''>('')
  const rememberedThinkingLevel = ref<ThinkingLevel | ''>((localStorage.getItem('easyjob:chat-thinking-level') as ThinkingLevel | null) || '')
  const chatModelsLoading = ref(false)
  const chatModelsFailed = ref(false)
  const preferredModelKey = 'easyjob:chat-model'
  const preferredThinkingKey = 'easyjob:chat-thinking-level'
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
    const saved = (rememberedThinkingLevel.value || localStorage.getItem(preferredThinkingKey)) as ThinkingLevel | null
    selectedThinkingLevel.value = (saved && levels.includes(saved))
      ? saved
      : (model?.defaultThinkingLevel && levels.includes(model.defaultThinkingLevel) ? model.defaultThinkingLevel : levels[0])
  }

  async function loadChatModels() {
    chatModelsLoading.value = true
    chatModelsFailed.value = false
    try {
      const { data }: { data: { models: ChatModel[]; defaultProvider: ModelProvider | null } } = await request.get('/agent/models')
      if (!Array.isArray(data?.models)) throw new Error('模型列表格式无效')
      chatModels.value = data.models
      const preferred = data.models.find(model => model.provider === localStorage.getItem(preferredModelKey))
      selectedModelProvider.value = preferred?.provider ?? data.defaultProvider ?? ''
      syncThinkingLevel(data.models.find(model => model.provider === selectedModelProvider.value))
    } catch {
      chatModelsFailed.value = true
    } finally {
      chatModelsLoading.value = false
    }
  }

  function selectChatModel(provider: string, thinkingLevel: string) {
    selectedModelProvider.value = provider as ModelProvider
    localStorage.setItem(preferredModelKey, selectedModelProvider.value)
    if (thinkingLevel) {
      selectedThinkingLevel.value = thinkingLevel as ThinkingLevel
      rememberedThinkingLevel.value = thinkingLevel as ThinkingLevel
      localStorage.setItem(preferredThinkingKey, thinkingLevel)
    } else {
      syncThinkingLevel(currentChatModel.value)
    }
  }
  return { chatModels, selectedModelProvider, selectedThinkingLevel, rememberedThinkingLevel, chatModelsLoading, chatModelsFailed, thinkingLevelOptions, loadChatModels, selectChatModel }
}

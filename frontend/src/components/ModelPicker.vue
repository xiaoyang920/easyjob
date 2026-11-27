<template>
  <div ref="rootRef" class="model-picker" @keydown.esc.stop="closeMenu">
    <button
      type="button"
      class="model-picker-trigger"
      :class="{ open }"
      aria-label="模型"
      aria-haspopup="menu"
      :aria-expanded="open"
      :disabled="disabled || models.length === 0"
      @click="toggleMenu"
    >
      <span class="model-picker-name">{{ triggerLabel }}</span>
      <span v-if="triggerEffort" class="model-picker-effort">{{ triggerEffort }}</span>
      <svg class="model-picker-chevron" viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">
        <path fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" d="M4.2 6.4 8 10.2l3.8-3.8" />
      </svg>
    </button>

    <div v-if="open" class="model-picker-menu" role="menu" aria-label="模型列表">
      <div class="model-picker-heading">模型</div>
      <div
        v-for="model in models"
        :key="model.provider"
        class="model-picker-item-wrap"
        @mouseenter="onRowEnter(model)"
      >
        <button
          type="button"
          role="menuitemradio"
          class="model-picker-item"
          :class="{ selected: model.provider === modelValue, hovered: submenuProvider === model.provider }"
          :aria-checked="model.provider === modelValue"
          :aria-haspopup="hasThinking(model) ? 'menu' : undefined"
          :aria-expanded="hasThinking(model) ? submenuProvider === model.provider : undefined"
          @focus="onRowEnter(model)"
          @keydown.right.prevent="hasThinking(model) && (submenuProvider = model.provider)"
          @click="onModelClick(model)"
        >
          <span class="model-picker-item-main">
            <span class="model-picker-item-label">{{ model.label }}</span>
            <span v-if="hasThinking(model)" class="model-picker-item-effort">{{ levelLabel(levelForModel(model)) }}</span>
          </span>
          <span class="model-picker-item-trail">
            <svg v-if="model.provider === modelValue" class="model-picker-check" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
              <path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="M3.2 8.4 6.5 11.6 12.8 4.8" />
            </svg>
            <svg v-if="hasThinking(model)" class="model-picker-arrow" viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">
              <path fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" d="M6.2 3.8 10.4 8l-4.2 4.2" />
            </svg>
          </span>
        </button>

        <div
          v-if="hasThinking(model) && submenuProvider === model.provider"
          class="model-picker-submenu"
          role="menu"
          aria-label="思考程度"
        >
          <div class="model-picker-heading">思考程度</div>
          <button
            v-for="level in model.thinkingLevels"
            :key="level"
            type="button"
            role="menuitemradio"
            class="model-picker-item"
            :class="{ selected: level === levelForModel(model) }"
            :aria-checked="level === levelForModel(model)"
            @click="onThinkingClick(model, level)"
          >
            <span class="model-picker-item-label">{{ levelLabel(level) }}</span>
            <svg v-if="level === levelForModel(model)" class="model-picker-check" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
              <path fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="M3.2 8.4 6.5 11.6 12.8 4.8" />
            </svg>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'

export type PickerChatModel = {
  provider: string
  label: string
  thinkingLevels?: string[]
  defaultThinkingLevel?: string | null
}

const props = withDefaults(defineProps<{
  models: PickerChatModel[]
  modelValue: string
  thinkingLevel: string
  rememberedThinkingLevel?: string
  loading?: boolean
  disabled?: boolean
}>(), {
  rememberedThinkingLevel: '',
  loading: false,
  disabled: false,
})

const emit = defineEmits<{
  select: [provider: string, thinkingLevel: string]
}>()

const effortLabels: Record<string, string> = {
  low: '低',
  medium: '中',
  high: '高',
  xhigh: '极高',
}

const rootRef = ref<HTMLElement | null>(null)
const open = ref(false)
const submenuProvider = ref<string | null>(null)

const currentModel = computed(() => props.models.find(m => m.provider === props.modelValue))
const triggerLabel = computed(() => {
  if (currentModel.value) return currentModel.value.label
  return props.loading ? '加载中…' : '默认模型'
})
const triggerEffort = computed(() => {
  if (!currentModel.value || !hasThinking(currentModel.value)) return ''
  return levelLabel(levelForModel(currentModel.value))
})

function hasThinking(model: PickerChatModel) {
  return Boolean(model.thinkingLevels && model.thinkingLevels.length > 0)
}

function levelLabel(level: string) {
  return effortLabels[level] || level
}

function levelForModel(model: PickerChatModel): string {
  const levels = model.thinkingLevels || []
  if (!levels.length) return ''
  if (model.provider === props.modelValue && props.thinkingLevel && levels.includes(props.thinkingLevel)) {
    return props.thinkingLevel
  }
  if (props.rememberedThinkingLevel && levels.includes(props.rememberedThinkingLevel)) {
    return props.rememberedThinkingLevel
  }
  if (model.defaultThinkingLevel && levels.includes(model.defaultThinkingLevel)) {
    return model.defaultThinkingLevel
  }
  return levels[0]
}

function toggleMenu() {
  if (props.disabled) return
  open.value = !open.value
  if (open.value) {
    submenuProvider.value = currentModel.value && hasThinking(currentModel.value) ? currentModel.value.provider : null
  } else {
    submenuProvider.value = null
  }
}

function closeMenu() {
  open.value = false
  submenuProvider.value = null
}

function onRowEnter(model: PickerChatModel) {
  submenuProvider.value = hasThinking(model) ? model.provider : null
}

function onModelClick(model: PickerChatModel) {
  if (hasThinking(model) && model.provider === props.modelValue && submenuProvider.value !== model.provider) {
    submenuProvider.value = model.provider
    return
  }
  emit('select', model.provider, levelForModel(model))
  closeMenu()
}

function onThinkingClick(model: PickerChatModel, level: string) {
  emit('select', model.provider, level)
  closeMenu()
}

function handleOutsidePointerDown(event: PointerEvent) {
  if (!open.value) return
  const target = event.target as Node | null
  if (rootRef.value && target && !rootRef.value.contains(target)) {
    closeMenu()
  }
}

watch(() => props.disabled, (isDisabled) => {
  if (isDisabled) closeMenu()
})

onMounted(() => {
  document.addEventListener('pointerdown', handleOutsidePointerDown)
})

onUnmounted(() => {
  document.removeEventListener('pointerdown', handleOutsidePointerDown)
})
</script>

<style scoped>
.model-picker {
  position: relative;
  display: inline-flex;
  align-items: center;
}

.model-picker-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 4px 11px 4px 12px;
  border: 1px solid var(--ej-hairline);
  border-radius: 999px;
  background: var(--ej-surface);
  color: var(--ej-ink);
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  line-height: 1.2;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color .16s ease, background-color .16s ease, box-shadow .16s ease;
}

.model-picker-trigger:hover:not(:disabled) {
  background: var(--ej-canvas);
  border-color: var(--ej-ink);
}

.model-picker-trigger:focus-visible,
.model-picker-trigger.open {
  outline: none;
  border-color: var(--ej-ink);
  box-shadow: 0 0 0 3px var(--studio-lime-soft);
}

.model-picker-trigger:disabled {
  background: var(--ej-soft);
  opacity: .7;
  cursor: not-allowed;
}

.model-picker-effort {
  color: var(--ej-muted);
  font-size: 12px;
  font-weight: 500;
}

.model-picker-chevron {
  color: var(--ej-muted);
  transition: transform .16s ease;
  flex-shrink: 0;
}

.model-picker-trigger.open .model-picker-chevron {
  transform: rotate(180deg);
}

.model-picker-menu,
.model-picker-submenu {
  position: absolute;
  z-index: 40;
  padding: 6px;
  border: 1px solid var(--ej-hairline);
  border-radius: 14px;
  background: var(--ej-surface);
  box-shadow: 0 12px 32px rgba(24, 24, 23, 0.12), 0 2px 8px rgba(24, 24, 23, 0.06);
}

.model-picker-menu {
  bottom: calc(100% + 8px);
  left: 0;
  min-width: 244px;
}

.model-picker-heading {
  padding: 5px 10px 6px;
  color: var(--ej-muted);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.2;
}

.model-picker-item-wrap {
  position: relative;
}

.model-picker-item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 10px;
  border: 0;
  border-radius: 9px;
  background: transparent;
  color: var(--ej-ink);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.3;
  text-align: left;
  cursor: pointer;
  transition: background-color .14s ease;
}

.model-picker-item:hover,
.model-picker-item:focus-visible,
.model-picker-item.hovered {
  outline: none;
  background: var(--ej-soft);
}

.model-picker-item.selected .model-picker-item-label {
  font-weight: 600;
}

.model-picker-item-main {
  display: inline-flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
}

.model-picker-item-label {
  font-weight: 500;
  white-space: nowrap;
}

.model-picker-item-effort {
  color: var(--ej-muted);
  font-size: 12px;
  font-weight: 400;
  white-space: nowrap;
}

.model-picker-item-trail {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.model-picker-check {
  color: var(--ej-ink);
}

.model-picker-arrow {
  color: var(--ej-muted);
}

.model-picker-submenu {
  left: calc(100% + 8px);
  bottom: -6px;
  min-width: 136px;
}

/* Invisible hover bridge so diagonal pointer motion keeps submenu open */
.model-picker-submenu::before {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  left: -12px;
  width: 12px;
}

@media (max-width: 640px) {
  .model-picker-menu {
    min-width: 224px;
    max-width: calc(100vw - 32px);
  }

  .model-picker-submenu {
    position: static;
    margin: 4px 0 4px 10px;
    box-shadow: none;
    background: var(--ej-canvas);
  }

  .model-picker-submenu::before {
    display: none;
  }
}
</style>

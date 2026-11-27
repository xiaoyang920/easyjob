<template>
  <img v-if="url && url !== failed" :key="url" class="space-icon" :class="{ 'is-active': active }" :src="url" alt="" aria-hidden="true" @error="failed = url">
  <slot v-else />
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { SpaceArtwork } from '@/utils/spaceSkins'
import { siteIconPack } from '@/utils/siteIconPack'

const props = defineProps<{ pack?: SpaceArtwork, name: string, fallbackName?: string, site?: boolean, active?: boolean }>()
const url = computed(() => {
  const images = (props.site ? siteIconPack.value : props.pack)?.assets?.images
  return images?.[props.name] || (props.fallbackName ? images?.[props.fallbackName] : undefined)
})
const failed = ref<string>()
watch(url, () => { failed.value = undefined })
</script>

<style scoped>
.space-icon { display: inline-block; width: var(--space-icon-size, 1.25em); height: var(--space-icon-size, 1.25em); object-fit: contain; vertical-align: -0.25em; flex: none; transition: transform 0.18s ease, filter 0.18s ease; }
.space-icon.is-active { transform: scale(1.06); filter: saturate(1.15) drop-shadow(0 1px 2px color-mix(in srgb, currentColor 28%, transparent)); }
</style>

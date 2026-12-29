<template>
  <!-- 无封面文章默认插画封面：匹配文章主题的高精度定制插画，避免平淡纯色块与标题重复 -->
  <div class="cover-poster" :class="{ 'is-visual-only': visualOnly }" aria-hidden="true">
    <img :src="artSrc" alt="" class="cover-poster-img" loading="lazy" decoding="async" />
    <span class="cover-poster-scrim" />
    <div v-if="!visualOnly && label" class="cover-poster-top">
      <span class="cover-poster-tag">{{ label }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import coverCity from '@/assets/covers/cover-city.webp'
import coverArch from '@/assets/covers/cover-arch.webp'
import coverAi from '@/assets/covers/cover-ai.webp'
import coverStudioDay from '@/assets/covers/cover-studio-day.webp'
import coverStudioNight from '@/assets/covers/cover-studio-night.webp'

const props = withDefaults(
  defineProps<{
    title: string
    label?: string
    visualOnly?: boolean
  }>(),
  { visualOnly: false },
)

const GALLERY = [coverAi, coverStudioDay, coverStudioNight, coverArch]

const artSrc = computed(() => {
  const text = `${props.title || ''} ${props.label || ''}`.toLowerCase()
  if (/江南|杭州|天气|城市|旅行|旅游|生活|风景|随笔|人文/.test(text)) return coverCity
  if (/redis|缓存|架构|spring|java|mysql|网关|分布式|并发|后端|系统|网络|微服务|内核/.test(text)) return coverArch
  if (/ai|agent|llm|模型|前端|vue|react|设计|算法|工具|mcp|rag|协作/.test(text)) return coverAi

  let hash = 2166136261
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }
  return GALLERY[(hash >>> 0) % GALLERY.length]
})
</script>

<style>
#app .cover-poster {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: #1b2232;
  user-select: none;
  box-sizing: border-box;
}

#app .cover-poster-img {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
  transition: transform 320ms ease;
}

#app .article-card:hover .cover-poster-img,
#app .spotlight-media:hover .cover-poster-img {
  transform: scale(1.04);
}

#app .cover-poster-scrim {
  position: absolute;
  inset: 0;
  background: linear-gradient(
    180deg,
    rgba(12, 16, 28, 0.2) 0%,
    transparent 34%,
    transparent 68%,
    rgba(12, 16, 28, 0.28) 100%
  );
  pointer-events: none;
}

#app .cover-poster-top {
  position: relative;
  z-index: 1;
  padding: 8px 9px;
  display: flex;
  align-items: center;
}

#app .cover-poster-tag {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  border-radius: 4px;
  background: rgba(18, 22, 32, 0.62);
  border: 1px solid rgba(255, 255, 255, 0.2);
  color: #ffffff;
  font-size: 10.5px;
  font-weight: 650;
  letter-spacing: 0.02em;
  max-width: 65%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  backdrop-filter: blur(6px);
}

@media (max-width: 640px) {
  #app .cover-poster-top {
    padding: 6px 7px;
  }

  #app .cover-poster-tag {
    padding: 1px 6px;
    font-size: 9.5px;
  }
}
</style>

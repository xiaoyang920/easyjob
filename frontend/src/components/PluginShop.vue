<template>
  <div class="plugin-shop">
    <div class="plugin-shop-heading">
      <div>
        <h2>给智能助手添加连接器和技能</h2>
        <p>添加后在管理页启用，助手会在对话中按需使用。</p>
      </div>
      <RouterLink to="/ai-plugins?tab=installed" class="manage-link">管理我的插件 ↗</RouterLink>
    </div>
    <p v-if="error" role="alert" class="shop-feedback error">{{ error }}<button type="button" @click="load()">重新加载</button></p>
    <p v-if="notice" role="status" class="shop-feedback">{{ notice }}</p>
    <div v-if="categories.length > 1" class="plugin-filters" role="group" aria-label="插件分类">
      <button v-for="item in ['全部', ...categories]" :key="item" type="button"
        :aria-pressed="category === item" @click="category = item">{{ item }}</button>
    </div>
    <ContentState v-if="loading && !products.length" kind="loading" title="正在加载插件…" />
    <ContentState v-else-if="!products.length && !error" kind="empty" title="暂无插件。"
      description="审核通过的公开连接器和技能会出现在这里。" />
    <div v-else class="plugin-grid" :aria-busy="loading">
      <article v-for="product in visibleProducts" :key="product.id" class="plugin-product" :class="{ acquired: product.acquired }">
        <div class="product-top">
          <span class="category">{{ isSkill(product) ? '技能 · ' : '' }}{{ product.category }}</span>
          <span class="price" :class="{ free: !product.coinPrice }">
            <template v-if="product.coinPrice"><Coin aria-hidden="true" />{{ product.coinPrice }}</template>
            <template v-else>免费</template>
          </span>
        </div>
        <h3><img v-if="product.icon" :src="product.icon" alt="" class="product-icon">{{ product.name }}</h3>
        <p class="description">{{ product.description }}</p>
        <div v-if="product.example" class="example">
          <span>试着这样问</span>
          <p>{{ product.example }}</p>
        </div>
        <div class="product-action">
          <RouterLink v-if="product.acquired" :to="isSkill(product) ? '/ai-plugins?tab=skills' : '/ai-plugins?tab=installed'"
            class="acquired-link">已添加 · {{ isSkill(product) ? '管理技能' : '管理插件' }} ↗</RouterLink>
          <button v-else type="button" class="shop-button primary" :disabled="!!busy" @click="acquire(product)">
            {{ busy === product.id ? '处理中…' : product.coinPrice ? `用 ${product.coinPrice} 硬币获取` : '免费添加' }}
          </button>
        </div>
      </article>
    </div>
    <div v-if="page > 1 || products.length === 50" class="pagination">
      <button type="button" class="shop-button" :disabled="loading || page === 1" @click="load(page - 1)">上一页</button>
      <button type="button" class="shop-button" :disabled="loading || products.length < 50" @click="load(page + 1)">下一页</button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Coin } from '@element-plus/icons-vue'
import ContentState from './ContentState.vue'
import request from '@/utils/request'
import { confirmAction, errorMessage } from '@/utils/feedback'

type Product = { id: string; name: string; description: string; category: string; example: string;
  coinPrice: number; acquired: boolean; icon?: string | null }
const isSkill = (product: Product) => product.id.startsWith('skill_')

const emit = defineEmits<{ balance: [number]; acquired: [] }>()
const products = ref<Product[]>([])
const page = ref(1)
const loading = ref(false)
const busy = ref('')
const error = ref('')
const notice = ref('')
const category = ref('全部')
const categories = computed(() => [...new Set(products.value.map(product => product.category).filter(Boolean))])
const visibleProducts = computed(() => category.value === '全部'
  ? products.value : products.value.filter(product => product.category === category.value))
watch(categories, list => { if (category.value !== '全部' && !list.includes(category.value)) category.value = '全部' })

async function load(target = page.value) {
  if (loading.value || busy.value) return
  loading.value = true
  error.value = ''
  try {
    products.value = (await request.get<Product[]>('/coins/plugins', { params: { page: target } })).data
    page.value = target
  } catch (cause) {
    error.value = errorMessage(cause, '插件商城加载失败')
  } finally {
    loading.value = false
  }
}

async function acquire(product: Product) {
  if (busy.value) return
  busy.value = product.id
  error.value = ''
  notice.value = ''
  try {
    if (product.coinPrice && !await confirmAction(`用 ${product.coinPrice} 硬币获取「${product.name}」？`,
      isSkill(product) ? '获取技能' : '获取插件')) return
    const { data } = await request.post<{ acquired: boolean; balance: number }>(
      `/coins/plugins/${product.id}/acquire`, { expectedPrice: product.coinPrice })
    product.acquired = data.acquired
    emit('balance', data.balance)
    emit('acquired')
    notice.value = isSkill(product) ? '已添加。打开「技能」页即可启用。' : '已添加。打开 AI 插件页即可启用。'
  } catch (cause) {
    error.value = errorMessage(cause, '获取商品失败')
  } finally {
    busy.value = ''
  }
}

onMounted(() => load())
defineExpose({ load })
</script>

<style scoped>
.product-icon { inline-size: 24px; block-size: 24px; object-fit: contain; margin-inline-end: 8px; vertical-align: middle; }

.plugin-shop-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; margin-bottom: 20px; }
.plugin-shop-heading h2 { margin: 0; font-size: 18px; color: var(--ej-ink); }
.plugin-shop-heading p { margin: 6px 0 0; font-size: 12px; color: var(--ej-muted); }
.manage-link { flex-shrink: 0; font-size: 13px; color: var(--ej-ink); text-decoration: none; border-bottom: 1px solid var(--ej-line); padding-bottom: 2px; }
.manage-link:hover { border-color: var(--ej-ink); }
.shop-feedback { margin: 0 0 16px; padding: 12px 16px; border-radius: 12px; background: var(--studio-lime-soft); color: var(--ej-on-color); font-size: 13px; line-height: 1.7; }
.shop-feedback.error { background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface)); color: var(--ej-coral-text); }
.shop-feedback button { margin-left: 10px; border: 0; background: transparent; color: inherit; text-decoration: underline; font: inherit; cursor: pointer; }
.plugin-filters { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 18px; }
.plugin-filters button { padding: 6px 14px; border: 1px solid var(--ej-line); border-radius: 999px; background: var(--ej-surface); color: var(--ej-ink); font: inherit; font-size: 12px; cursor: pointer; }
.plugin-filters button[aria-pressed="true"] { background: var(--studio-lime); color: var(--ej-on-color); border-color: var(--ej-ink); }
.plugin-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 280px), 1fr)); gap: 20px; }
.plugin-grid[aria-busy="true"] { opacity: .6; }
.plugin-product { display: flex; flex-direction: column; gap: 12px; padding: 22px; background: var(--ej-surface); border: 1px solid var(--ej-ink); border-radius: 20px; box-shadow: var(--ej-shadow); transition: transform 240ms var(--studio-spring), box-shadow 240ms ease; }
.plugin-product:hover { transform: translateY(-3px); box-shadow: var(--ej-shadow-lift); }
.product-top { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.category { padding: 4px 10px; border-radius: 999px; background: var(--ej-accent-soft); color: var(--ej-ink); font-size: 11px; font-weight: 650; overflow-wrap: anywhere; }
.price { display: inline-flex; align-items: center; gap: 5px; font-size: 18px; font-weight: 800; color: var(--ej-ink); white-space: nowrap; }
.price svg { width: 18px; height: 18px; }
.price.free { font-size: 12px; padding: 4px 10px; border: 1px solid var(--ej-ink); border-radius: 999px; background: var(--studio-lime-soft); color: var(--ej-on-color); }
.plugin-product h3 { margin: 4px 0 0; font-size: 17px; color: var(--ej-ink); overflow-wrap: anywhere; }
.description { margin: 0; font-size: 13px; line-height: 1.7; color: var(--ej-body); overflow-wrap: anywhere; }
.example { padding: 10px 12px; border-radius: 12px; background: var(--ej-canvas); border: 1px dashed var(--ej-line); }
.example span { font-size: 11px; font-weight: 700; color: var(--ej-muted); }
.example p { margin: 4px 0 0; font-size: 13px; line-height: 1.6; color: var(--ej-ink); overflow-wrap: anywhere; }
.example p::before { content: '“'; }
.example p::after { content: '”'; }
.product-action { margin-top: auto; padding-top: 6px; }
.product-action .shop-button { width: 100%; }
.acquired-link { display: flex; justify-content: center; padding: 10px 16px; border: 1px solid var(--ej-line); border-radius: 99px; background: var(--ej-canvas); color: var(--ej-ink); font-size: 13px; text-decoration: none; }
.acquired-link:hover { border-color: var(--ej-ink); }
.pagination { display: flex; justify-content: center; gap: 12px; margin-top: 24px; }
.shop-button {
  display: inline-flex; align-items: center; justify-content: center; border: 1px solid var(--ej-ink); border-radius: 99px; background: var(--ej-surface);
  color: var(--ej-ink); padding: 10px 18px; font: inherit; font-size: 13px; cursor: pointer; white-space: nowrap; transition: box-shadow 200ms ease, transform 200ms var(--studio-spring);
}
.shop-button.primary { background: var(--studio-lime); color: var(--ej-on-color); font-weight: 650; }
.shop-button:enabled:hover { box-shadow: var(--ej-shadow); transform: translateY(-1px); }
.shop-button:disabled { opacity: .45; cursor: not-allowed; }
@media (max-width: 640px) { .plugin-shop-heading { flex-direction: column; align-items: flex-start; } }
@media (prefers-reduced-motion: reduce) { .plugin-product, .shop-button { transition: none; } .plugin-product:hover { transform: none; } }
</style>

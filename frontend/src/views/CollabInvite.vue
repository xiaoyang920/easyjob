<template>
  <main class="invite">
    <Link2 :size="30" />
    <h1>协作文档邀请</h1>
    <p role="status">
      {{ error || (loading ? '正在打开文档…' : '登录后查看文档，作者可以为你设置编辑权限。') }}
    </p>
    <button v-if="!loading && !invalid" @click="enter">
      {{ error ? '重新尝试' : '登录并查看' }}
    </button>
    <router-link to="/">返回首页</router-link>
  </main>
</template>
<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Link2 } from '@lucide/vue'
import { useAuthDialog } from '@/composables/useAuthDialog'
import request from '@/utils/request'
import { checkPilotAccess } from '@/collab/access'

const route = useRoute()
const router = useRouter()
const login = useAuthDialog(() => void enter())
const loading = ref(false),
  invalid = ref(false),
  error = ref('')
// Keep the invite in the fragment through login, never in a redirect query.
async function enter() {
  const session = String(route.params.session)
  const token = route.hash.slice(1)
  const path = route.fullPath
  if (!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i.test(token)) {
    error.value = '分享链接不完整，请向作者索取完整链接。'
    invalid.value = true
    return
  }
  if (!localStorage.getItem('token')) return login()
  loading.value = true
  try {
    const access = await checkPilotAccess(session)
    if (router.currentRoute.value.fullPath !== path) return
    if (access !== 'allowed') {
      error.value =
        access === 'unavailable'
          ? '协作服务暂时不可用，请稍后重试。'
          : '当前无法参与协作，请切换到受邀账号，或联系作者确认本文档权限。'
      return
    }
    await request.post('/collab/' + encodeURIComponent(session) + '/join', { token })
    if (router.currentRoute.value.fullPath === path)
      await router.replace({ name: 'CollabDraft', params: { session } })
  } catch (e: any) {
    if (route.fullPath !== path) return
    error.value = e.message || '暂时无法打开文档'
    invalid.value = [403, 404].includes(e.code)
  } finally {
    if (route.fullPath === path) loading.value = false
  }
}
watch(
  () => route.fullPath,
  () => {
    if (route.name !== 'CollabInvite') return
    error.value = ''
    invalid.value = loading.value = false
    void enter()
  },
  { immediate: true },
)
</script>
<style scoped>
.invite {
  margin: max(110px, 18vh) auto;
  width: min(420px, 90vw);
  box-sizing: border-box;
  padding: 32px;
  text-align: center;
  border: 1px solid var(--ej-ink);
  border-radius: 22px;
  background: var(--ej-surface);
  box-shadow: var(--ej-shadow-lift);
  color: var(--ej-ink);
}
h1 {
  font-size: 24px;
}
p {
  color: var(--ej-muted);
  line-height: 1.6;
}
button {
  cursor: pointer;
  padding: 10px 22px;
  border: 1px solid var(--ej-ink);
  border-radius: 24px;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  font-weight: bold;
}
a {
  display: block;
  margin-top: 16px;
  color: var(--ej-accent);
  font-size: 14px;
}
</style>

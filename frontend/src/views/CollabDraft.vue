<template>
  <main v-if="access !== 'allowed'" class="access" role="status">
    <template v-if="access === 'denied'">
      <p>当前无法参与协作，请确认登录的是内测账号，或联系作者为当前账号开通本文档权限。</p>
      <p v-if="user">当前账号 ID · {{ user }}</p>
      <button class="action" :disabled="retrying" @click="checkAccess()">重新检查权限</button>
    </template>
    <p v-else-if="access === 'unavailable'">
      协作服务暂时不可用。{{ retrying ? '正在重新检查权限…' : '请稍后重试。' }}
    </p>
    <p v-else>正在检查协作权限…</p>
    <button v-if="access === 'unavailable' && !retrying" class="action" @click="checkAccess()">
      重新尝试
    </button>
    <router-link to="/draft-box">返回草稿箱</router-link>
  </main>
  <CreateArticle v-else :shared-session="session" />
</template>
<script setup lang="ts">
import { onScopeDispose, ref } from 'vue'
import { useRoute } from 'vue-router'
import { checkPilotAccess, type PilotAccess } from '@/collab/access'
import CreateArticle from './CreateArticle.vue'
const session = String(useRoute().params.session)
const access = ref<PilotAccess>()
const retrying = ref(false)
const user = localStorage.getItem('userId')
let timer: number | undefined
let disposed = false
onScopeDispose(() => {
  disposed = true
  window.clearTimeout(timer)
})
// Only retry this read. A transient outage must never replay join, finish or submit.
async function checkAccess(attempt = 0) {
  retrying.value = true
  const status =
    user === localStorage.getItem('userId') ? await checkPilotAccess(session) : 'denied'
  if (disposed) return
  access.value = status
  if (status === 'unavailable' && attempt < 5) {
    timer = window.setTimeout(() => void checkAccess(attempt + 1), 1000 * 2 ** attempt)
  } else {
    retrying.value = false
  }
}
void checkAccess()
</script>
<style scoped>
.access {
  margin: max(110px, 18vh) auto;
  text-align: center;
  color: var(--ej-ink);
}
.action {
  margin: 8px 14px;
  padding: 8px 18px;
  border: 1px solid var(--ej-ink);
  border-radius: 22px;
  background: var(--studio-lime);
  color: var(--ej-on-color);
  cursor: pointer;
}
.access a {
  color: var(--ej-accent);
}
</style>

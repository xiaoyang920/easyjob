<template>
  <CollaborativeDocument ref="doc" :session="session">
    <template #actions="{ confirmed }">
      <template v-if="confirmed?.role === 'OWNER'">
        <button class="action share" @click="sharing?.open()"><Share2 :size="16" /> 分享</button>
        <button class="action finish" :disabled="busy" @click="finish">结束协作</button>
      </template>
    </template>
  </CollaborativeDocument>
  <DraftSharing ref="sharing" :session="session" />
</template>
<script setup lang="ts">
import { ref } from 'vue'
import { Share2 } from '@lucide/vue'
import DraftSharing from '@/components/editor/DraftSharing.vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import CollaborativeDocument from '@/components/editor/CollaborativeDocument.vue'
import request from '@/utils/request'
const session = String(useRoute().params.session)
const router = useRouter()
const url = '/collab/' + encodeURIComponent(session)
const doc = ref<InstanceType<typeof CollaborativeDocument>>()
const sharing = ref<InstanceType<typeof DraftSharing>>()
const busy = ref(false)
async function finish() {
  const head = doc.value?.confirmed()
  if (!head || busy.value) return
  busy.value = true
  try {
    await ElMessageBox.confirm(
      '将已同步的正文写回草稿。请先确认其他成员都已同步，结束后他们将无法继续编辑。',
      '结束协作？',
      { confirmButtonText: '写回草稿', cancelButtonText: '继续协作' },
    )
    if (doc.value?.unsaved() || doc.value?.confirmed()?.hash !== head.hash) {
      ElMessage.warning('正文已变化，请确认最新内容')
      return
    }
    const result = await request.post(url + '/finish', { version: head.version, hash: head.hash })
    await router.replace({ name: 'EditArticle', query: { id: String(result.data.articleId) } })
  } catch (e: any) {
    if (e?.message) ElMessage.error(e.message)
  } finally {
    busy.value = false
  }
}
onBeforeRouteLeave(
  () => !doc.value?.unsaved() || window.confirm('仍有未同步的内容，离开会丢失这些修改。确定离开？'),
)
</script>
<style scoped>
.action {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 8px 16px;
  border: 1px solid var(--ej-ink);
  border-radius: 30px;
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
  background: var(--ej-surface);
  color: var(--ej-ink);
}
.share {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.action:hover {
  box-shadow: var(--ej-shadow);
}
</style>

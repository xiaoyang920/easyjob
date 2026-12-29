<template>
  <CollaborativeDocument
    ref="doc"
    embedded
    @manage="sharing?.open($event)"
    @panel="emit('panel', $event)"
    :session="session"
  >
    <template #actions="{ confirmed }">
      <router-link class="action directory" :to="{ name: 'DraftBox', query: { tab: 'collab' } }">
        <FolderOpen :size="16" /> 协作文档
      </router-link>
      <template v-if="isOwner">
        <button class="action share" :disabled="!confirmed" @click="sharing?.open()">
          <Share2 :size="16" /> 分享
        </button>
        <button class="action" :disabled="!confirmed" @click="versions?.open()">
          <History :size="16" /> 版本历史
        </button>
        <button
          class="action finish"
          :disabled="busy || !confirmed || blocked"
          @click="finish(false)"
        >
          结束协作
        </button>
        <button
          class="action submit"
          :disabled="busy || !confirmed || blocked"
          @click="finish(true)"
        >
          提交审核
        </button>
      </template>
    </template>
  </CollaborativeDocument>
  <DraftVersions ref="versions" :session="session" :head="doc?.confirmed() ?? null" />
  <DraftSharing ref="sharing" :session="session" />
</template>
<script setup lang="ts">
import { ref, watch } from 'vue'
import { useRouter, onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { FolderOpen, History, Share2 } from '@lucide/vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import CollaborativeDocument from './CollaborativeDocument.vue'
import DraftVersions from './DraftVersions.vue'
import DraftSharing from './DraftSharing.vue'
import request from '@/utils/request'
const props = defineProps<{
  session: string
  openShare: boolean
  blocked: boolean
  flush: () => Promise<boolean>
  settingsVersion: () => number
}>()
const emit = defineEmits<{
  finished: [articleId: string]
  panel: [width: number]
  closing: [busy: boolean]
}>()
const session = props.session
const router = useRouter()
const url = '/collab/' + encodeURIComponent(session)
const doc = ref<InstanceType<typeof CollaborativeDocument>>()
const versions = ref<InstanceType<typeof DraftVersions>>()
const sharing = ref<InstanceType<typeof DraftSharing>>()
const busy = ref(false)

const isOwner = ref(false)
let opened = false
watch(
  () => doc.value?.confirmed(),
  (head) => {
    if (!head) return
    isOwner.value = head.role === 'OWNER' && head.user === localStorage.getItem('userId')
    if (isOwner.value && props.openShare && !opened) {
      opened = true
      sharing.value?.open()
    }
  },
  { flush: 'post' },
)
defineExpose({ focusStart: () => doc.value?.focusStart() })
async function finish(submit: boolean) {
  const head = doc.value?.confirmed()
  if (!head || busy.value) return
  busy.value = true
  try {
    await ElMessageBox.confirm(
      '所有可编辑成员需在线，系统会暂停编辑并等待同步。' +
        (submit
          ? '确认后将结束协作并送审，审核通过后才会公开。'
          : '确认后将结束协作并写回草稿，文章仍为草稿。'),
      submit ? '结束协作并提交审核？' : '结束协作？',
      { confirmButtonText: submit ? '确认送审' : '写回草稿', cancelButtonText: '继续协作' },
    )
    emit('closing', true)
    if (!(await props.flush())) return
    const current = doc.value?.confirmed()
    if (doc.value?.unsaved() || current?.hash !== head.hash || current.version !== head.version) {
      ElMessage.warning('正文已变化，请确认最新内容')
      return
    }
    const result = await request.post(
      url + (submit ? '/submit' : '/finish'),
      { version: head.version, hash: head.hash, settingsVersion: props.settingsVersion() },
      { timeout: 25000 },
    )
    if (submit) {
      ElMessage.success('已结束协作并提交审核')
      await router.replace({ name: 'DraftBox' })
      return
    }
    emit('finished', String(result.data.articleId))
  } catch (e: any) {
    if (e?.message) ElMessage.error(e.message)
  } finally {
    busy.value = false
    emit('closing', false)
  }
}

function canLeave() {
  return !doc.value?.unsaved() || window.confirm('仍有未同步的修改，建议先导出本地副本。确定离开？')
}
onBeforeRouteLeave(canLeave)
onBeforeRouteUpdate(canLeave)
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
.directory {
  text-decoration: none;
}
.submit {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.action:hover {
  box-shadow: var(--ej-shadow);
}
.action:disabled {
  opacity: 0.5;
  cursor: default;
  box-shadow: none;
}
@media (max-width: 767px) {
  .action {
    padding: 6px 9px;
    font-size: 12px;
    gap: 4px;
  }
  .action svg {
    width: 14px;
  }
}
</style>

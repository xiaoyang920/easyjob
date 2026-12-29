import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { ElMessage } from 'element-plus'
import request from '@/utils/request'

type Fields = {
  title: string
  summary: string
  categoryId: string
  coverImage: string
  isOriginal: boolean
}

export function useArticleSharing(article: Ref<Fields>, tags: Ref<string[]>) {
  const user = localStorage.getItem('userId')
  const room = ref('')
  const openShare = ref(false)
  const closing = ref(false)
  const panelWidth = ref(0)
  const ownerSettings = ref(false)
  const settingsStatus = ref('')
  const conflict = ref(false)
  const loading = ref(false)
  const savingSettings = ref(false)
  const baseline = ref('')
  let lockVersion = 0
  let revisionId = ''
  let generation = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  const fields = computed(() => {
    const { title, summary, coverImage, categoryId, isOriginal } = article.value
    return {
      title,
      summary,
      coverImage,
      categoryId,
      isOriginal: isOriginal ? 1 : 0,
      tagNames: [...tags.value],
    }
  })
  const signature = computed(() => JSON.stringify(fields.value))
  const dirty = computed(() => ownerSettings.value && baseline.value !== signature.value)

  function resetRoom() {
    generation++
    clearTimeout(timer)
    room.value = settingsStatus.value = ''
    ownerSettings.value = savingSettings.value = loading.value = conflict.value = false
    closing.value = openShare.value = false
    panelWidth.value = 0
  }
  async function enterRoom(session: string, share = false) {
    resetRoom()
    room.value = session
    openShare.value = share
    await loadSettings()
  }
  async function loadSettings() {
    if (!room.value || dirty.value || loading.value) return
    const current = generation
    loading.value = true
    settingsStatus.value = ''
    try {
      const { data } = await request.get('/collab/' + encodeURIComponent(room.value) + '/settings')
      if (current !== generation || user !== localStorage.getItem('userId')) return
      if (typeof data?.title !== 'string') throw Error()
      article.value.title = data.title
      if (!data.revisionId) return
      revisionId = String(data.revisionId)
      lockVersion = data.lockVersion
      Object.assign(article.value, {
        summary: data.summary || '',
        categoryId: data.categoryId || '',
        coverImage: data.coverImage || '',
        isOriginal: data.isOriginal == null || Boolean(data.isOriginal),
      })
      tags.value = data.tagNames || []
      baseline.value = signature.value
      ownerSettings.value = true
      settingsStatus.value = '文章设置自动保存'
    } catch {
      if (current === generation) settingsStatus.value = '文章设置加载失败，点击重试'
    } finally {
      if (current === generation) loading.value = false
    }
  }
  function schedule() {
    clearTimeout(timer)
    if (!ownerSettings.value || conflict.value || savingSettings.value) return
    if (!dirty.value) {
      settingsStatus.value = '文章设置已保存'
      return
    }
    settingsStatus.value = '文章设置待保存'
    timer = setTimeout(() => void saveSettings(), 1300)
  }
  watch(signature, schedule)
  async function saveSettings() {
    clearTimeout(timer)
    if (
      loading.value ||
      savingSettings.value ||
      conflict.value ||
      user !== localStorage.getItem('userId')
    )
      return false
    if (!dirty.value) return true
    const current = generation
    const submitted = signature.value
    savingSettings.value = true
    settingsStatus.value = '正在保存文章设置…'
    try {
      const { data } = await request.put(
        '/collab/' + encodeURIComponent(room.value) + '/settings',
        {
          ...fields.value,
          expectedRevisionId: revisionId,
          expectedLockVersion: lockVersion,
        },
      )
      if (current !== generation || user !== localStorage.getItem('userId')) return false
      lockVersion = data.lockVersion
      baseline.value = submitted
      settingsStatus.value = '文章设置已保存'
      return !dirty.value
    } catch (error: any) {
      if (current !== generation) return false
      conflict.value = Number(error.code) === 409
      settingsStatus.value = conflict.value
        ? '设置有冲突，请保留修改后刷新'
        : '文章设置未保存，点击重试'
      ElMessage.warning(error.message || settingsStatus.value)
      return false
    } finally {
      if (current === generation) {
        savingSettings.value = false
        if (signature.value !== submitted) schedule()
      }
    }
  }
  function guard(event: BeforeUnloadEvent) {
    if (dirty.value) {
      event.preventDefault()
      event.returnValue = true
    }
  }
  async function leave() {
    return (
      !dirty.value ||
      (await saveSettings()) ||
      window.confirm('文章设置尚未保存，离开会丢失这些设置。确定离开？')
    )
  }
  onBeforeRouteLeave(leave)
  onBeforeRouteUpdate(leave)
  function refreshTitle() {
    if (room.value && !ownerSettings.value && !loading.value) void loadSettings()
  }
  onMounted(() => {
    window.addEventListener('beforeunload', guard)
    window.addEventListener('focus', refreshTitle)
  })
  onBeforeUnmount(() => {
    // Keep the single-author local recovery writer disabled throughout teardown.
    generation++
    clearTimeout(timer)
    window.removeEventListener('beforeunload', guard)
    window.removeEventListener('focus', refreshTitle)
  })
  return {
    room,
    openShare,
    closing,
    panelWidth,
    ownerSettings,
    settingsStatus,
    savingSettings,
    loading,
    conflict,
    loadSettings,
    saveSettings,
    enterRoom,
    resetRoom,
    settingsVersion: () => lockVersion,
  }
}

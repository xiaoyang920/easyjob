<template>
  <div class="article-editor-page" :class="{ 'with-writing-assistant': showWritingAssistant || !!panelWidth, 'tiptap-document': tiptapEnabled || !!room, 'shared-article': !!room }" :style="{ '--writing-ai-width': `${panelWidth || writingAssistantWidth}px` }">
      <div id="article-actions" class="editor-action-bar">
        <template v-if="!room">
        <button type="button" class="autosave-status save-status-button" @click="completeSaveRequirements" role="status">{{ autosaveMessage }}</button>
        <button type="button" class="writing-ai-trigger" data-writing-ai-trigger
          aria-controls="writing-ai-panel" :aria-expanded="showWritingAssistant" :disabled="!articleReady || isPending || publishing" @click="toggleWritingAssistant">
          <span aria-hidden="true">✦</span> 问 AI
        </button>
        <button class="btn btn-cancel" @click="goBack">取消</button>
        <button class="btn btn-draft" :disabled="!articleReady || saving || isPending" @click="saveDraft">{{ isPublished ? "保存修改草稿" : "保存草稿" }}</button>
        <button v-if="collabEnabled && !isPublished && !isPending" title="分享文章，邀请他人协作" class="btn btn-draft" :disabled="!articleReady || saving || publishing || coverUploading || !!recoveryPending || autosaveConflict" @click="startCollab"><Share2 :size="16" /> 分享</button>
        <button class="btn btn-publish" :disabled="!articleReady || saving || isPending" @click="publishArticle">{{ isPending ? '审核中' : '提交审核' }}</button>
        </template>
      </div>

    <div v-if="recoveryPending" class="revision-notice"><span>本机保留着 {{ new Date(recoveryPending.updatedAt).toLocaleString() }} 的历史副本，与当前草稿不同。</span><button @click="restoreLocalDraft">恢复到编辑器</button><button @click="discardRecovery">舍弃本机副本</button></div>
    <div v-if="autosaveConflict" class="revision-notice"><span>草稿已在其他页面修改，自动保存已暂停。请先复制保留当前内容，再刷新核对。</span></div>
    <div v-if="isPending || article.reviewReason || isPublished" class="revision-notice">
      <span v-if="isPending">当前版本审核中，内容已锁定。需要修改时，请先撤回审核。</span>
      <span v-else-if="article.reviewReason">审核意见：{{ article.reviewReason }}</span>
      <span v-else>公开版本继续展示，修改保存为独立版本，审核通过后更新。</span>
      <button v-if="isPending" :disabled="saving" @click="withdrawReview">撤回审核</button>
    </div>
    <div class="editor-container" :inert="!articleReady || isPending || publishing || starting" :aria-disabled="!articleReady || isPending || publishing">
      <!-- 左侧主编辑区 -->
      <div class="editor-main">
        <!-- 标题输入 -->
        <input 
          v-model="article.title"
          :readonly="!!room && (!ownerSettings || closing)"
          aria-label="文章标题"
          type="text"
          class="title-input"
          @keydown.enter="focusBodyFromTitle"
          :placeholder="room ? (loading ? '正在读取标题…' : '协作文档') : tiptapEnabled ? '请输入标题' : '请输入文章标题...'"
          maxlength="100"
        >
        
        <button v-if="!room || ownerSettings" type="button" class="summary-toggle" :aria-expanded="summaryOpen" @click="summaryOpen = !summaryOpen">{{ summaryOpen ? '收起摘要' : (article.summary ? '编辑摘要' : '添加摘要（选填）') }}</button>
        <!-- 摘要输入 -->
        <textarea
          ref="summaryInput"
          v-show="summaryOpen && (!room || ownerSettings)" :readonly="closing"
          v-model="article.summary"
          class="summary-input"
          placeholder="请输入文章摘要（选填，建议150～300字符，最多500字符）..."
          rows="2"
          maxlength="500"
        ></textarea>
        
        <!-- 富文本编辑器 -->
        <button v-if="room && settingsStatus && !ownerSettings" class="save-status-button" @click="loadSettings">{{ settingsStatus }}</button>
        <ArticleCollaboration v-if="room" :key="room" ref="sharedEditor" :session="room"
          :open-share="openShare" :flush="saveSettings" :settings-version="settingsVersion" :blocked="!ownerSettings || savingSettings || coverUploading || loading || conflict"
          @finished="finishCollab" @panel="panelWidth = $event" @closing="closing = $event" />
        <component v-else :is="articleEditor" ref="richEditor" @unsupported="fallbackEditor" :model-value="valueHtml" @update:model-value="onBodyInput" @ready="onEditorReady" layout="document" ai-reference :side-panel-open="showWritingAssistant" :side-panel-width="writingAssistantWidth" @fullscreen-change="editorFullscreen = $event" @quote-selection="referenceEditorSelection">
          <template #fullscreen-actions>
            <button type="button" class="writing-ai-trigger" data-writing-ai-trigger
              aria-controls="writing-ai-panel" :aria-expanded="showWritingAssistant" @click="toggleWritingAssistant">✦ 问 AI</button>
          </template>
          <template #side-panel>
            <WritingAssistant v-if="writingAssistantMounted" :open="showWritingAssistant" :fullscreen="editorFullscreen"
              v-model:width="writingAssistantWidth" :min-width="writingAssistantMinimum" :max-width="writingAssistantMaximum"
              :conversation-scope="writingConversationScope"
              :get-draft="getWritingDraft" :get-editor-context="readWritingContext" :apply-edit="applyWritingEdit" :undo-edit="undoWritingEdit"
              :selection-request="selectionReference" @selection-attached="finishSelectionReference"
              @reference-attached="(id: string, text: string) => richEditor?.markReference(id, text)" @references-changed="(ids: string[]) => richEditor?.syncReferenceMarkers(ids)"
              @close="closeWritingAssistant" @login-required="handleAuthExpired" />
          </template>
        </component>
        
        <div v-if="!room" class="editor-hint">
          <svg class="hint-icon" viewBox="0 0 24 24" fill="currentColor">
            <path d="M9 21c0 .55.45 1 1 1h4c.55 0 1-.45 1-1v-1H9v1zm3-19C8.14 2 5 5.14 5 9c0 2.38 1.19 4.47 3 5.74V17c0 .55.45 1 1 1h6c.55 0 1-.45 1-1v-2.26c1.81-1.27 3-3.36 3-5.74 0-3.86-3.14-7-7-7zm2.85 11.1l-.85.6V16h-4v-2.3l-.85-.6C7.8 12.16 7 10.63 7 9c0-2.76 2.24-5 5-5s5 2.24 5 5c0 1.63-.8 3.16-2.15 4.1z"/>
          </svg>
          <strong>提示：</strong>支持 Markdown 快捷输入，如 # 标题、``` 代码块、> 引用
        </div>
      </div>
      
      <!-- 右侧设置面板 -->
      <div v-if="!room || ownerSettings" class="editor-sidebar" :inert="closing">
        <button v-if="room" class="save-status-button settings-save" :disabled="savingSettings || conflict" @click="saveSettings">{{ settingsStatus }}</button>
        <div class="sidebar-card">
          <h3>文章设置</h3>
          
          <!-- 封面上传 -->
          <div class="setting-item">
            <label>文章封面</label>
            <div class="cover-upload" @click="triggerCoverUpload">
              <img 
                v-if="article.coverImage" 
                :src="articleCoverUrl(article.coverImage)"
                alt="封面预览"
                class="cover-preview"
              >
              <div v-else-if="coverUploading" class="upload-progress-container">
                <div class="upload-progress-bar" :style="{ width: coverProgress + '%' }"></div>
                <span class="upload-progress-text">{{ coverProgress }}%</span>
              </div>
              <div v-else class="upload-placeholder">
                <svg viewBox="0 0 24 24" width="32" height="32">
                  <path fill="#999" d="M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z"/>
                </svg>
                <span>上传封面</span>
              </div>
              <input 
                ref="coverInput"
                type="file" 
                accept="image/*" 
                @change="uploadCover"
                class="file-input"
              >
            </div>
            <button v-if="article.coverImage" class="remove-cover" @click.stop="removeCover">
              移除封面
            </button>
          </div>
          
          <!-- 文章分类 -->
          <div class="setting-item">
            <label class="category-setting-label">文章分类 <span class="required">*</span><button v-if="categoryAdmin" type="button" class="category-create-link" @click="creatingCategory=true">＋ 新增分类</button></label>
            <AppSelect aria-label="文章分类" ref="categorySelect" v-model="article.categoryId" class="category-select" :class="{ 'placeholder': !article.categoryId }" @focus="fetchCategories">
              <AppSelectOption value="">请选择分类</AppSelectOption>
              <AppSelectOption v-for="category in categories" :key="category.categoryId" :value="category.categoryId">
                {{ category.categoryName }}
              </AppSelectOption>
            </AppSelect>
          </div>
          
          <!-- 文章类型 -->
          <div class="setting-item">
            <label>文章类型</label>
            <div class="radio-group">
              <label class="radio-item">
                <input type="radio" v-model="article.isOriginal" :value="true">
                <span class="radio-label">原创</span>
              </label>
              <label class="radio-item">
                <input type="radio" v-model="article.isOriginal" :value="false">
                <span class="radio-label">转载</span>
              </label>
            </div>
          </div>
          
          <!-- 文章标签 -->
          <div class="setting-item">
            <label>文章标签</label>
            <div class="tag-input-wrapper">
              <input 
                v-model="tagInput"
                type="text" 
                class="tag-input"
                placeholder="输入标签按回车添加"
                @input="searchTags"
                @keyup.enter="addTag"
                @blur="hideTagSuggestions"
                maxlength="20"
              >
              <button class="tag-add-btn" @click="addTag" type="button">+</button>
              
              <!-- 标签联想列表 -->
              <div v-if="showTagSuggestions && tagSuggestions.length > 0" class="tag-suggestions">
                <div 
                  v-for="tag in tagSuggestions" 
                  :key="tag.tagId"
                  class="tag-suggestion-item"
                  @mousedown.prevent="selectSuggestionTag(tag.tagName)"
                >
                  <span class="tag-name">{{ tag.tagName }}</span>
                  <span class="tag-count">{{ tag.useCount }}次使用</span>
                </div>
              </div>
            </div>
            
            <!-- 热门标签 -->
            <div v-if="hotTags.length > 0 && tagList.length < 5" class="hot-tags">
              <span class="hot-tags-label">热门:</span>
              <span 
                v-for="tag in hotTags.slice(0, 8)" 
                :key="tag.tagId"
                class="hot-tag-item"
                @click="addHotTag(tag.tagName)"
              >
                {{ tag.tagName }}
              </span>
            </div>
            
            <div class="tag-list" v-if="tagList.length > 0">
              <span class="tag-item" v-for="(tag, index) in tagList" :key="index">
                {{ tag }}
                <span class="tag-remove" @click="removeTag(index)">×</span>
              </span>
            </div>
            <div class="tag-hint">最多添加5个标签，用于文章分类和搜索</div>
          </div>
        </div>
        
        <!-- 快捷键提示 -->
        <div class="sidebar-card shortcuts">
          <h3>快捷键</h3>
          <div class="shortcut-item">
            <span class="key">Ctrl + S</span>
            <span>{{ room ? '保存文章设置' : isPublished ? '保存修改草稿' : '保存草稿' }}</span>
          </div>
          <div class="shortcut-item">
            <span class="key">Ctrl + B</span>
            <span>加粗</span>
          </div>
          <div class="shortcut-item">
            <span class="key">Ctrl + I</span>
            <span>斜体</span>
          </div>
          <div class="shortcut-item">
            <span class="key">```</span>
            <span>代码块</span>
          </div>
        </div>
      </div>
    </div>
  </div>

  <AdminCategoryCreator v-if="categoryAdmin" v-model="creatingCategory" @created="categoryCreated" />
</template>

<script setup lang="ts">
import { useAuthDialog } from '@/composables/useAuthDialog'
import { articleCoverUrl } from '@/utils/image'
import { ref, computed, watch, onMounted, onBeforeUnmount, nextTick, defineAsyncComponent } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import AdminCategoryCreator from '@/components/AdminCategoryCreator.vue'
import { categoryOptions,type CategoryRow } from '@/utils/categories'
import { ElMessage, ElMessageBox } from 'element-plus'
import { notify } from '@/utils/feedback'
import { goBackOr, returnTo } from '../utils/navigation'
import request from '../utils/request'
import { Share2 } from '@lucide/vue'
import { useArticleSharing } from '@/composables/useArticleSharing'
import { canCollaborate } from '@/collab/access'
import { editableArticleStatus } from '../utils/articleLifecycle'
import { uploadFile } from '../utils/upload'
import { eventBus, EVENT_AUTH_EXPIRED } from '../utils/eventBus'
import ArticleRichEditor from '@/components/ArticleRichEditor.vue'
import { useAutosizeTextarea } from '@/composables/useAutosizeTextarea'
import { createEditorProposalController } from '@/utils/editorProposals'
import { useWritingAssistantWidth } from '@/composables/useWritingAssistantWidth'
const WritingAssistant = defineAsyncComponent(() => import('@/components/WritingAssistant.vue'))
import {recoveryKey,saveRecovery,readRecovery,draftSignature,type DraftSnapshot} from '@/utils/draftRecovery'

const props = defineProps<{ sharedSession?: string }>()
const ArticleCollaboration = defineAsyncComponent(() => import('@/components/editor/ArticleCollaboration.vue'))
const sharedEditor = ref<InstanceType<typeof ArticleCollaboration>>()
const route = useRoute()
const router = useRouter()
const coverInput = ref<HTMLInputElement | null>(null)
const coverUploading = ref(false)
const coverProgress = ref(0)
// Keep the existing build and all non-article surfaces on wangEditor by default.
const tiptapEnabled = ref(import.meta.env.VITE_EDITOR_ENGINE === 'tiptap'
  || (import.meta.env.DEV && route.query.engine === 'tiptap'))
const TiptapEditor = defineAsyncComponent(() => import('@/components/editor/TiptapRichEditor.vue'))
const articleEditor = computed(() => tiptapEnabled.value ? TiptapEditor : ArticleRichEditor)
// A late fallback mount can normalize HTML after markSaved(). Ignore the
// initial echo and selection-only changes until the user edits the body.
let fallbackBaseline: { original: string; rendered?: string } | undefined
function onEditorReady(html: string) {
  if (fallbackBaseline) fallbackBaseline.rendered = html
}
function onBodyInput(html: string) {
  if (fallbackBaseline) {
    if (valueHtml.value === fallbackBaseline.original && (fallbackBaseline.rendered === undefined || fallbackBaseline.rendered === html)) return
    fallbackBaseline = undefined
  }
  valueHtml.value = html
}
function fallbackEditor() {
  fallbackBaseline = { original: valueHtml.value }
  tiptapEnabled.value = false
  ElMessage.info('这篇文章包含新编辑器暂不支持的格式，已切回原编辑器')
}
const richEditor = ref<InstanceType<typeof ArticleRichEditor> | InstanceType<typeof TiptapEditor>>()
const { read: readWritingContext, apply: applyWritingEdit, undo: undoWritingEdit, reset: resetWritingEdits } = createEditorProposalController({
  getEditor: () => richEditor.value,
  getFields: () => article.value,
  canEdit: () => articleReady.value && !isPending.value && !publishing.value && localStorage.getItem('userId') === recoveryOwner,
  onSummaryApplied: () => { summaryOpen.value = true },
})
const showWritingAssistant = ref(false), writingAssistantMounted = ref(false), editorFullscreen = ref(false)
const { width: writingAssistantWidth, minimum: writingAssistantMinimum, maximum: writingAssistantMaximum } = useWritingAssistantWidth()
const selectionReference = ref<{ id: string; text: string } | null>(null)
function referenceEditorSelection(text: string) {
  if (!articleReady.value || isPending.value || publishing.value || localStorage.getItem('userId') !== recoveryOwner) {
    ElMessage.info('当前文章不可编辑，暂时不能引用给 AI'); return
  }
  selectionReference.value = { id: crypto.randomUUID(), text }
  writingAssistantMounted.value = true
  showWritingAssistant.value = true
}
function finishSelectionReference(id: string) { if (selectionReference.value?.id === id) selectionReference.value = null }
function toggleWritingAssistant() {
  if (showWritingAssistant.value) { closeWritingAssistant(); return }
  writingAssistantMounted.value = true
  showWritingAssistant.value = true
}
function closeWritingAssistant() {
  showWritingAssistant.value = false
  nextTick(() => {
    const buttons = document.querySelectorAll<HTMLButtonElement>('[data-writing-ai-trigger]')
    ;[...buttons].find(button => button.getClientRects().length && !button.closest('[inert]'))?.focus({ preventScroll: true })
  })
}
function getWritingDraft() {
  return { title: article.value.title, summary: article.value.summary, html: valueHtml.value, selection: richEditor.value?.readDocument().selection }
}

const initialArticle = ()=>({
  articleId: '',
  revisionId: '0',
  expectedRevisionId: '0',
  clientRequestId: crypto.randomUUID(),
  expectedLockVersion: 0,
  lockVersion: 0,
  revisionState: 0,
  reviewReason: '',
  title: '',
  summary: '',
  content: '',
  coverImage: '',
  tags: '',
  categoryId: '',  // 新增：分类ID
  isOriginal: true,
  status: 0
})
const article = ref(initialArticle())

// 标签输入
const tagInput = ref('')
const tagList = ref<string[]>([])
const starting = ref(false)
const {room,openShare,closing,panelWidth,ownerSettings,settingsStatus,savingSettings,loading,conflict,
  loadSettings,saveSettings,enterRoom,resetRoom,settingsVersion}=useArticleSharing(article,tagList)
const tagSuggestions = ref<any[]>([])  // 标签联想列表
const showTagSuggestions = ref(false)  // 是否显示联想
const hotTags = ref<any[]>([])  // 热门标签
let searchTimeout: any = null  // 防抖定时器

// 分类列表
const categories = ref<any[]>([])
let actionBarObserver: ResizeObserver | undefined
onMounted(() => {
  const page = document.querySelector<HTMLElement>('.article-editor-page'), bar = page?.querySelector<HTMLElement>('.editor-action-bar')
  if (!page || !bar) return
  const update = () => page.style.setProperty('--document-toolbar-top', `${parseFloat(getComputedStyle(bar).top) + bar.getBoundingClientRect().height}px`)
  actionBarObserver = new ResizeObserver(update); actionBarObserver.observe(bar); update()
})
onBeforeUnmount(() => actionBarObserver?.disconnect())
const summaryOpen = ref(false)
const summaryInput = ref<HTMLTextAreaElement>()
useAutosizeTextarea(summaryInput, () => article.value.summary || '', () => summaryOpen.value)
function focusBodyFromTitle(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  if(room.value) sharedEditor.value?.focusStart()
  else richEditor.value?.focusStart()
}
function completeSaveRequirements() {
  if (!article.value.title.trim()) document.querySelector<HTMLInputElement>('.title-input')?.focus()
  else if (!article.value.categoryId) void focusCategorySelect()
  else void saveDraft()
}
const categorySelect = ref<{focus:(options?:FocusOptions)=>void;scrollIntoView:(options?:ScrollIntoViewOptions)=>void} | null>(null)
const categoryAdmin=ref(false),creatingCategory=ref(false)

// 窄屏下设置面板排在正文之后，提示缺少分类时直接把选择框带到视野中
async function focusCategorySelect() {
  await nextTick()
  categorySelect.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  categorySelect.value?.focus({ preventScroll: true })
}
async function checkCategoryAdmin(){
  const id=localStorage.getItem('userId');if(!id)return
  try{const result:any=await request.get(`/user/space/${id}`);categoryAdmin.value=[2,4].includes(result.data.role) && result.data.status===1}catch{categoryAdmin.value=false}
}
async function categoryCreated(row:CategoryRow){await fetchCategories();article.value.categoryId=row.categoryId}

// 编辑器实例
const valueHtml = ref('')

const isEditMode = computed(() => !!route.query.id)
const articleReady = ref(!isEditMode.value)
const saving = ref(false),publishing=ref(false)
const isPublished = computed(() => articleReady.value && article.value.status === 1)
const isPending = computed(() => article.value.revisionState === 1)
const savedSignature = ref('')
const recoveryBaselineSignatures = new Set<string>()
function editorSignature() {
  return draftSignature(article.value,valueHtml.value,tagList.value)
}
function markSaved() { savedSignature.value = editorSignature(); recoveryBaselineSignatures.clear(); recoveryBaselineSignatures.add(savedSignature.value) }
const autosaveMessage=ref('修改后自动保存'),autosaveConflict=ref(false),recoveryPending=ref<DraftSnapshot|null>(null)
let autosaveTimer:ReturnType<typeof setTimeout>|undefined,localTimer:ReturnType<typeof setTimeout>|undefined,skipFetchId='',disposed=false
let autosaveRetries=0
let recoveryOwner=localStorage.getItem('userId'),serverLoaded=!route.query.id
const cacheKey=()=>recoveryKey(recoveryOwner,String(route.query.id||article.value.articleId||''))
const writingConversationScope = computed(() => String(route.query.id || article.value.articleId || 'new'))
function offerRecovery(){
  const snapshot=readRecovery(localStorage,cacheKey())
  // Recompute from the payload: old stored signatures used different field types.
  const same = snapshot && recoveryBaselineSignatures.has(draftSignature(snapshot.article,snapshot.content,snapshot.tags))
  recoveryPending.value = snapshot && !same ? snapshot : null
  if (same) localStorage.removeItem(cacheKey())
}
let localSaveSucceeded = false
function persistLocal(){if(room.value || recoveryPending.value || !articleReady.value || isPending.value || localStorage.getItem('userId')!==recoveryOwner || editorSignature()===savedSignature.value)return;const ok=saveRecovery(localStorage,cacheKey(),{updatedAt:Date.now(),signature:editorSignature(),article:{...article.value},content:valueHtml.value,tags:[...tagList.value]});localSaveSucceeded=ok;if(!ok)autosaveMessage.value='本机暂存失败，请手动保存或复制正文'}
function discardRecovery(){localStorage.removeItem(cacheKey());recoveryPending.value=null;scheduleAutosave()}
function restoreLocalDraft(){const snapshot=recoveryPending.value;if(!snapshot)return;fallbackBaseline=undefined;const metadata={articleId:article.value.articleId,revisionId:article.value.revisionId,expectedRevisionId:article.value.expectedRevisionId,expectedLockVersion:article.value.expectedLockVersion,lockVersion:article.value.lockVersion,revisionState:article.value.revisionState,status:article.value.status};autosaveConflict.value=!!metadata.articleId && snapshot.article.expectedLockVersion!==metadata.expectedLockVersion;article.value={...article.value,...snapshot.article,...(serverLoaded?metadata:{})};valueHtml.value=snapshot.content;tagList.value=[...snapshot.tags];articleReady.value=true;recoveryPending.value=null;autosaveMessage.value='已恢复本机内容';scheduleAutosave()}
function scheduleAutosave(delay=5000){clearTimeout(autosaveTimer);if(room.value || !articleReady.value || isPending.value || recoveryPending.value || autosaveConflict.value || disposed || localStorage.getItem('userId')!==recoveryOwner)return;autosaveTimer=setTimeout(()=>void persistDraft(true),delay)}
function onEditorChange(){if(room.value || !articleReady.value || editorSignature()===savedSignature.value || recoveryPending.value)return;autosaveRetries=0;clearTimeout(localTimer);localTimer=setTimeout(persistLocal,250);autosaveMessage.value='有修改，等待自动保存';scheduleAutosave()}
function beforeUnload(event:BeforeUnloadEvent){if(!room.value && articleReady.value && editorSignature()!==savedSignature.value){persistLocal();event.preventDefault();event.returnValue=''}}
function onlineAgain(){if(room.value){if(ownerSettings.value)void saveSettings();else void loadSettings();return;}autosaveRetries=0;if(!serverLoaded && route.query.id)void fetchArticle();else scheduleAutosave()}
onBeforeRouteLeave(async () => {
  if (room.value || !localStorage.getItem('token')) return true
  if (!savedSignature.value || editorSignature() === savedSignature.value) return true
  try {
    await ElMessageBox.confirm('还有未保存的修改，离开后这些修改将丢失。', '未保存修改', {
      confirmButtonText: '离开', cancelButtonText: '继续编辑', type: 'warning', closeOnClickModal: false,
    })
    return true
  } catch { return false }
})

// 获取分类列表
async function fetchCategories() {
  try {
    const res = await request.get('/category/list')
    if (res.code === 200) {
      categories.value = categoryOptions(res.data || [])
    }
  } catch (error) {
    console.error('获取分类失败:', error)
  }
}

// 获取热门标签
async function fetchHotTags() {
  try {
    const res = await request.get('/tag/hot', { params: { limit: 10 } })
    if (res.code === 200) {
      hotTags.value = res.data || []
    }
  } catch (error) {
    console.error('获取热门标签失败:', error)
  }
}

// 搜索标签（防抖）
function searchTags() {
  clearTimeout(searchTimeout)
  const keyword = tagInput.value.trim()
  
  if (!keyword) {
    showTagSuggestions.value = false
    return
  }
  
  searchTimeout = setTimeout(async () => {
    try {
      const res = await request.get('/tag/search', {
        params: { keyword, limit: 5 }
      })
      if (res.code === 200) {
        tagSuggestions.value = res.data || []
        showTagSuggestions.value = tagSuggestions.value.length > 0
      }
    } catch (error) {
      console.error('搜索标签失败:', error)
    }
  }, 300)
}

// 选择联想标签
function selectSuggestionTag(tagName: string) {
  tagInput.value = tagName
  showTagSuggestions.value = false
  addTag()
}

// 隐藏联想列表
function hideTagSuggestions() {
  setTimeout(() => {
    showTagSuggestions.value = false
  }, 200)
}

// 添加热门标签
function addHotTag(tagName: string) {
  if (tagList.value.length >= 5) {
    ElMessage.warning('最多添加5个标签')
    return
  }
  if (tagList.value.includes(tagName)) {
    return
  }
  tagList.value.push(tagName)
}

// 获取文章详情（编辑模式）
async function fetchArticle() {
  if (props.sharedSession) {
    articleReady.value=true
    if (!room.value) await enterRoom(props.sharedSession)
    return
  }
  if (room.value) {
    resetRoom()
    summaryOpen.value=false
    tagInput.value=''
    tagList.value=[]
    valueHtml.value=''
    article.value=initialArticle()
    savedSignature.value=''
  }
  const articleId = route.query.id as string
  if(articleId && articleId===skipFetchId){skipFetchId='';return}
  fallbackBaseline = undefined
  clearTimeout(autosaveTimer);clearTimeout(localTimer);autosaveConflict.value=false;serverLoaded=!articleId
  articleReady.value = !articleId
  if (!articleId) { await nextTick();richEditor.value?.resetHistory();markSaved();offerRecovery();return }
  
  try {
    const res = await request.get(`/article/${articleId}/edit`)
    if (disposed || articleId !== route.query.id || recoveryOwner !== localStorage.getItem('userId')) return
    if (res.code === 200 && res.data) {
      if (res.data.collabSessionId) {
        await pilotAccess
        if (disposed || articleId !== route.query.id) return
        if (!collabEnabled.value || recoveryOwner !== localStorage.getItem('userId')) {
          ElMessage.warning('该草稿正在协作中，请使用内测账号和内测版本打开。')
          await router.replace({ name: 'DraftBox' })
          return
        }
        articleReady.value = serverLoaded = true
        article.value.title=res.data.title || ''
        await enterRoom(res.data.collabSessionId)
        return
      }
      const status = editableArticleStatus(res.data.status)
      article.value = {
        ...article.value,
        ...res.data,
        articleId: articleId,
        status,
        expectedRevisionId: res.data.revisionId || '0',
        expectedLockVersion: res.data.lockVersion ?? 0,
        // categoryId: null转为空字符串，确保select能正确显示placeholder
        categoryId: res.data.categoryId || '',
        // isOriginal: 后端返回0/1，转为布尔值，null/undefined默认为true
        isOriginal: res.data.isOriginal == null ? true : Boolean(res.data.isOriginal)
      }
      valueHtml.value = res.data.content || ''
      // 解析标签（新版：tags 是对象数组）
      if (res.data.tags && Array.isArray(res.data.tags)) {
        tagList.value = res.data.tags.map((tag: any) => tag.tagName)
      } else if (typeof res.data.tags === 'string' && res.data.tags) {
        // 兼容旧版：tags 是逗号分隔字符串
        tagList.value = res.data.tags.split(',').filter((t: string) => t.trim())
      } else tagList.value = []
      const sourceSignature = editorSignature()
      // Establish the saved baseline only after the rich editor has parsed the
      // server HTML. Its removal of unsupported HTML attributes is not a user edit.
      await nextTick()
      const normalized = richEditor.value?.readDocument().html
      if (normalized !== undefined && !fallbackBaseline) valueHtml.value = normalized
      richEditor.value?.resetHistory()
      articleReady.value = true
      serverLoaded=true
      markSaved()
      recoveryBaselineSignatures.add(sourceSignature)
      offerRecovery()
    }
  } catch (error: any) {
    recoveryPending.value=readRecovery(localStorage,cacheKey())
    ElMessage.error(error.message || '获取文章失败，请刷新后重试')
  }
}

const collabEnabled = ref(false)
const pilotAccess = (props.sharedSession ? Promise.resolve(true) : canCollaborate()).then(allowed => {
  if (!disposed && recoveryOwner === localStorage.getItem('userId')) collabEnabled.value = allowed
})
async function finishCollab(id:string) {
  if (props.sharedSession || String(route.query.id)!==id) {
    await router.replace({name:'EditArticle',query:{id}})
    return
  }
  articleReady.value=false
  await fetchArticle()
  ElMessage.success('已结束协作，正文已保存到草稿')
}
async function startCollab() {
  if (!collabEnabled.value || recoveryOwner !== localStorage.getItem('userId')) return
  if (room.value || starting.value || coverUploading.value || saving.value || !articleReady.value || isPublished.value || isPending.value || recoveryPending.value || autosaveConflict.value) return
  if (!article.value.articleId || editorSignature() !== savedSignature.value) await persistDraft(false,true)
  if (recoveryOwner !== localStorage.getItem('userId') || !article.value.articleId || disposed || saving.value || autosaveConflict.value || editorSignature() !== savedSignature.value) return
  const {articleId,revisionId,lockVersion}=article.value
  clearTimeout(autosaveTimer)
  clearTimeout(localTimer)
  starting.value=saving.value=true
  try {
    const result=await request.post('/collab',{articleId,revisionId,lockVersion})
    if(disposed || articleId!==article.value.articleId || recoveryOwner!==localStorage.getItem('userId'))return
    if(editorSignature()!==savedSignature.value){
      persistLocal()
      autosaveConflict.value=true
      ElMessage.warning('协同已开启，新修改仅留在本页，请先复制再重新打开')
      return
    }
    showWritingAssistant.value=writingAssistantMounted.value=false
    selectionReference.value=null
    resetWritingEdits()
    await enterRoom(result.data.session,true)
  }catch(error:any){ElMessage.error(error.message || '无法开启协同')}
  finally{starting.value=saving.value=false}
}

// 保存草稿
async function saveDraft() { if(room.value) await saveSettings(); else await persistDraft(false) }
async function persistDraft(automatic:boolean, forSharing=false) {
  if(room.value || props.sharedSession) return
  if (!articleReady.value || saving.value || disposed || localStorage.getItem('userId')!==recoveryOwner) return
  if (isPending.value) return
  if(automatic && (autosaveConflict.value || recoveryPending.value || !serverLoaded || editorSignature()===savedSignature.value))return
  persistLocal()
  if(automatic && !navigator.onLine){autosaveMessage.value=localSaveSucceeded?'网络不可用，已暂存本机':'网络不可用，本机暂存失败，请复制正文';return}
  if (!article.value.title.trim()) {
    if(automatic){autosaveMessage.value=localSaveSucceeded?'已暂存本机，点击补齐标题以保存到服务端':'本机暂存失败，请补齐标题并手动保存';return}ElMessage.warning('请输入文章标题')
    return
  }
  
  if (!forSharing && !article.value.categoryId) {
    if(automatic){autosaveMessage.value=localSaveSucceeded?'已暂存本机，点击选择分类以保存到服务端':'本机暂存失败，请选择分类并手动保存';return}ElMessage.warning('请选择文章分类')
    focusCategorySelect()
    return
  }
  
  saving.value = true
  autosaveMessage.value='正在保存草稿…'
  const submittedSignature=editorSignature(),previousCacheKey=cacheKey()
  try {
    const data = {
      ...article.value,
      content: valueHtml.value,
      status: 0,
      isOriginal: article.value.isOriginal ? 1 : 0,
      tagNames: tagList.value,
      tags: undefined  // 清除旧版tags字段，避免类型冲突
    }
    
    let res
    if (article.value.articleId) {
      res = await request.put(`/article/${article.value.articleId}`, data)
    } else {
      res = await request.post('/article/create', data)
    }
    
    if(disposed || localStorage.getItem('userId')!==recoveryOwner)return
    if (res.code === 200) {
      autosaveRetries=0
      if(!automatic)notify.success(editorSignature()===submittedSignature ? '草稿已保存到服务端' : '此前内容已保存，新修改等待保存')
      if (res.data?.revisionId) { article.value.revisionId=res.data.revisionId; article.value.expectedRevisionId=res.data.revisionId; article.value.lockVersion=res.data.lockVersion; article.value.expectedLockVersion=res.data.lockVersion; article.value.revisionState=res.data.revisionState; article.value.reviewReason=res.data.reviewReason || '' }
      if (!isEditMode.value && res.data?.articleId) {
        article.value.articleId = res.data.articleId
        skipFetchId=String(res.data.articleId)
        await router.replace({query:{...route.query,id:String(res.data.articleId)}})
      }
      savedSignature.value=submittedSignature
      if(editorSignature()===submittedSignature){localStorage.removeItem(previousCacheKey);localStorage.removeItem(cacheKey())}else persistLocal()
      autosaveMessage.value=editorSignature()===submittedSignature ? '已保存到服务端 · '+new Date().toLocaleTimeString() : '有新修改，等待自动保存'
    } else {
      throw new Error(res.message || '保存失败')
    }
  } catch (error: any) {
    console.error('保存失败:', error)
    autosaveRetries++
    autosaveConflict.value=error.code===409 || /变化|版本|冲突|审核中/.test(error.message||'')
    autosaveMessage.value=!localSaveSucceeded?'保存失败，本机暂存也失败，请复制正文':autosaveConflict.value?'保存冲突，自动保存已暂停':autosaveRetries>=3?'自动保存已暂停，内容已暂存本机，请手动重试':'保存失败，内容已暂存本机，稍后重试'
    if(!automatic)ElMessage.error(error.message || '保存失败')
  } finally {
    saving.value = false
    if(autosaveRetries<3 && editorSignature()!==savedSignature.value && !autosaveConflict.value && navigator.onLine)scheduleAutosave(Math.min(60000,5000*3**autosaveRetries))
  }
}

// 发布文章
async function publishArticle() {
  if(room.value || props.sharedSession) return
  if (!articleReady.value || saving.value) return
  if (!article.value.title.trim()) {
    ElMessage.warning('请输入文章标题')
    return
  }
  
  if (!valueHtml.value.trim() || valueHtml.value === '<p><br></p>' || valueHtml.value === '<p></p>') {
    ElMessage.warning('请输入文章内容')
    return
  }
  
  if (!article.value.categoryId) {
    ElMessage.warning('请选择文章分类')
    focusCategorySelect()
    return
  }
  
  if (isPending.value) return
  clearTimeout(autosaveTimer);publishing.value=true;saving.value = true
  const submittedSignature=editorSignature(),submittedKey=cacheKey()
  try {
    const data = {
      ...article.value,
      content: valueHtml.value,
      status: 1,
      isOriginal: article.value.isOriginal ? 1 : 0,
      tagNames: tagList.value,
      tags: undefined  // 清除旧版tags字段，避免类型冲突
    }
    
    let res
    if (article.value.articleId) {
      res = await request.put(`/article/${article.value.articleId}`, data)
    } else {
      res = await request.post('/article/create', data)
    }
    
    if (res.code === 200) {
      notify.success('已提交审核，通过后才会公开或更新正文')
      savedSignature.value=submittedSignature
      if(editorSignature()===submittedSignature)localStorage.removeItem(submittedKey)
      article.value.revisionState=1
      returnTo(router, '/draft-box')
    } else {
      ElMessage.error(res.message || '发布失败')
    }
  } catch (error: any) {
    console.error('发布失败:', error)
    ElMessage.error(error.message || '保存失败')
  } finally {
    saving.value = false;publishing.value=false
  }
}

async function withdrawReview() {
  if(saving.value)return
  try {
    await ElMessageBox.confirm('撤回后可以继续修改，该版本不再接受审核。', '撤回审核', { confirmButtonText:'撤回',cancelButtonText:'取消' })
  } catch { return }
  saving.value=true
  try { await request.post(`/article/${article.value.articleId}/revisions/${article.value.revisionId}/withdraw`);await fetchArticle() }
  catch(error:any){ElMessage.error(error.message || '撤回失败，请刷新')}
  finally{saving.value=false}
}

// 触发封面上传
function triggerCoverUpload() {
  coverInput.value?.click()
}

// 上传封面
async function uploadCover(event: Event) {
  const target = event.target as HTMLInputElement
  const file = target.files?.[0]
  if (!file) return
  
  coverUploading.value = true
  coverProgress.value = 0
  
  try {
    const res = await uploadFile({
      url: '/file/upload-cover',
      file,
      onProgress: (percent) => {
        coverProgress.value = percent
      }
    })
    
    if (res.code === 200 && res.data?.url) {
      article.value.coverImage = res.data.url
    } else {
      ElMessage.error(res.message || '上传失败')
    }
  } catch (error: any) {
    console.error('上传失败:', error)
    ElMessage.error(error.message || '上传失败')
  } finally {
    coverUploading.value = false
    coverProgress.value = 0
    target.value = ''
  }
}

// 移除封面
function removeCover() {
  article.value.coverImage = ''
}

// 添加标签
function addTag() {
  const tag = tagInput.value.trim()
  if (!tag) return
  
  if (tagList.value.length >= 5) {
    ElMessage.warning('最多添加5个标签')
    return
  }
  
  if (tagList.value.includes(tag)) {
    ElMessage.warning('标签已存在')
    return
  }
  
  tagList.value.push(tag)
  tagInput.value = ''
  showTagSuggestions.value = false
}

// 删除标签
function removeTag(index: number) {
  tagList.value.splice(index, 1)
}

// 返回
function goBack() {
  // 直接打开编辑器链接时没有站内上一页，router.back() 会离开本站
  goBackOr(router, '/user-space')
}



// 快捷键
function handleKeydown(e: KeyboardEvent) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
    e.preventDefault()
    saveDraft()
  }
}

// 登录弹窗状态
const openAuthDialog = useAuthDialog(() => location.reload())

// 登录过期处理
function handleAuthExpired() {
  openAuthDialog()
}

watch(() => route.query.id, fetchArticle, { immediate: true })
watch(() => route.query.id, (id, previousId) => {
  if (!previousId && String(id || '') === String(article.value.articleId)) return // First save assigns an ID to the same draft.
  // Do not reuse one document's chat when the user opens a different article.
  showWritingAssistant.value = false
  writingAssistantMounted.value = false
  selectionReference.value = null
  resetWritingEdits()
  richEditor.value?.syncReferenceMarkers([])
})
watch(editorSignature,onEditorChange)

onMounted(() => {
  void checkCategoryAdmin()
  eventBus.on(EVENT_AUTH_EXPIRED, handleAuthExpired)
  fetchCategories()  // 获取分类列表
  fetchHotTags()     // 获取热门标签
  document.addEventListener('keydown', handleKeydown)
  window.addEventListener('beforeunload',beforeUnload);window.addEventListener('online',onlineAgain)
})

onBeforeUnmount(() => {
  persistLocal();disposed=true;clearTimeout(autosaveTimer);clearTimeout(localTimer)
  window.removeEventListener('beforeunload',beforeUnload);window.removeEventListener('online',onlineAgain)
  eventBus.off(EVENT_AUTH_EXPIRED, handleAuthExpired)
  document.removeEventListener('keydown', handleKeydown)
})
</script>

<style scoped>
.settings-save{padding:0 6px;color:var(--ej-muted);font-size:13px}
.btn-draft svg{vertical-align:middle;margin-right:4px}
.shared-article .title-input[readonly]{cursor:text}
.shared-article .editor-main{min-height:78vh}
@media(min-width:1200px){
  .shared-article.with-writing-assistant .editor-sidebar{display:none}
}

.writing-ai-trigger{display:inline-flex;align-items:center;justify-content:center;gap:7px;flex-shrink:0;padding:10px 17px;border:1px solid var(--ej-ink);border-radius:99px;background:var(--ej-surface);color:var(--ej-ink);font:inherit;font-size:13px;cursor:pointer;white-space:nowrap}
.writing-ai-trigger > span{font-size:18px;line-height:1}
.writing-ai-trigger:hover,.writing-ai-trigger[aria-expanded="true"]{background:var(--studio-lime,#cbff46); color: var(--ej-on-color);}
.writing-ai-trigger:focus-visible{outline:2px solid var(--ej-ink);outline-offset:3px}
.writing-ai-trigger:disabled{opacity:.45;cursor:default}
@media(min-width:1200px){
  .article-editor-page.with-writing-assistant{padding-right:calc(var(--writing-ai-width,424px) + 32px)}
  .with-writing-assistant .editor-container{flex-direction:column}
  .with-writing-assistant .editor-sidebar{width:100%;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));align-items:start}
}
@media(max-width:767px){
  :global(#app .article-editor-page .editor-action-bar){flex-wrap:wrap;gap:8px}
  .autosave-status{flex-basis:100%}
  .writing-ai-trigger{padding:7px 12px;font-size:12px;margin-right:auto}
}
.autosave-status{margin-right:auto;font-size:12px;color:var(--ej-muted)}
.category-setting-label{display:flex;align-items:center;gap:6px}.category-create-link{margin-left:auto;border:0;background:transparent;color:var(--ej-ink);font-size:12px;cursor:pointer;padding:4px 0;white-space:nowrap}.category-create-link:hover{text-decoration:underline}
.revision-notice{max-width:1200px;margin:16px auto;padding:14px 20px;border:1px solid var(--ej-line);border-radius:14px;background:var(--ej-surface);color:var(--ej-muted);font-size:13px;display:flex;gap:16px;align-items:center;justify-content:space-between}.revision-notice button{flex-shrink:0;border:1px solid var(--ej-line);border-radius:99px;padding:8px 14px;background:transparent;cursor:pointer}

.article-editor-page {
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  position: relative;
}

.article-editor-page::before {
  content: '';
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  background: var(--ej-canvas);
  z-index: -2;
}

/* 顶部导航栏 */
.top-bar {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  height: 60px;
  background: color-mix(in srgb, var(--ej-surface) 95%, transparent);
  backdrop-filter: blur(10px);
  padding: 0 30px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 1px solid color-mix(in srgb, var(--ej-ink) 10%, transparent);
  z-index: 1000;
}

.top-bar-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.logo {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 22px;
  font-weight: bold;
  color: #4facfe;
  cursor: pointer;
}

.logo-icon {
  width: 28px;
  height: 28px;
  flex-shrink: 0;
  fill: #4facfe;
}

.logo-text {
  display: inline;
}

.page-title {
  font-size: 16px;
  color: var(--ej-muted);
  margin-left: 16px;
}

.top-bar-left {
  display: flex;
  align-items: center;
}

.top-bar-buttons {
  display: flex;
  gap: 12px;
}

.btn {
  padding: 10px 20px;
  border: none;
  border-radius: 8px;
  font-size: 14px;
  cursor: pointer;
  transition: all 0.3s;
  font-weight: 500;
}

.btn-cancel {
  background: rgba(0, 0, 0, 0.05);
  color: var(--ej-muted);
  border: 1px solid color-mix(in srgb, var(--ej-ink) 10%, transparent);
}

.btn-cancel:hover {
  background: rgba(0, 0, 0, 0.1);
}

.btn-draft {
  background: rgba(0, 0, 0, 0.05);
  color: var(--ej-muted);
  border: 1px solid color-mix(in srgb, var(--ej-ink) 20%, transparent);
}

.btn-draft:hover {
  background: rgba(0, 0, 0, 0.1);
  border-color: color-mix(in srgb, var(--ej-ink) 30%, transparent);
}

.btn-publish {
  background: var(--ej-surface);
  color: var(--ej-ink);
}

.btn-publish:hover {
  background: var(--ej-canvas);
}

/* 编辑器容器 */
.editor-container {
  margin-top: 60px;
  flex: 1;
  padding: 20px;
  display: flex;
  gap: 20px;
  max-width: 1400px;
  margin-left: auto;
  margin-right: auto;
  width: 100%;
}

.editor-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.title-input {
  width: 100%;
  padding: 20px 24px;
  background: var(--ej-surface);
  border: none;
  border-radius: 12px 12px 0 0;
  font-size: 28px;
  font-weight: 600;
  color: var(--ej-ink);
  outline: none;
}

.title-input::placeholder {
  color: var(--ej-muted);
}

.summary-input {
  width: 100%;
  padding: 15px 24px;
  background: var(--ej-surface);
  border: none;
  border-top: 1px solid var(--ej-hairline);
  font-size: 15px;
  color: var(--ej-muted);
  outline: none;
  resize: none;
}

.summary-input::placeholder {
  color: var(--ej-muted);
}

.editor-wrapper {
  flex: 1;
  background: var(--ej-surface);
  border-radius: 0 0 12px 12px;
  overflow: visible;
  display: flex;
  flex-direction: column;
  min-height: 500px;
  box-shadow: 0 10px 40px rgba(0, 0, 0, 0.3);
}

.toolbar {
  border-bottom: 1px solid var(--ej-hairline) !important;
}

.editor {
  flex: 1;
  overflow-y: auto;
}

:deep(.w-e-text-container) {
  min-height: 400px !important;
}

:deep(.w-e-text-placeholder) {
  font-style: normal;
  color: var(--ej-muted);
  line-height: 1.8;
}

/* 代码块样式统一在 styles/theme.css 中定义，编辑器与文章详情页共用同一套墨色代码块 */

.editor-hint {
  margin-top: 12px;
  padding: 12px 16px;
  background: color-mix(in srgb, var(--ej-surface) 90%, transparent);
  border-radius: 8px;
  font-size: 13px;
  color: var(--ej-muted);
  display: flex;
  align-items: center;
  gap: 8px;
}

.hint-icon {
  width: 18px;
  height: 18px;
  color: #faad14;
  flex-shrink: 0;
}

.editor-hint strong {
  color: var(--ej-ink);
}

/* 右侧边栏 */
.editor-sidebar {
  width: 300px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.sidebar-card {
  background: color-mix(in srgb, var(--ej-surface) 95%, transparent);
  border-radius: 12px;
  padding: 20px;
  box-shadow: 0 4px 20px rgba(0, 0, 0, 0.1);
}

.sidebar-card h3 {
  font-size: 16px;
  font-weight: 600;
  color: var(--ej-ink);
  margin-bottom: 20px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--ej-hairline);
}

.setting-item {
  margin-bottom: 20px;
}

.setting-item:last-child {
  margin-bottom: 0;
}

.setting-item > label {
  display: block;
  font-size: 14px;
  color: var(--ej-muted);
  margin-bottom: 10px;
  font-weight: 500;
}

.cover-upload {
  position: relative;
  width: 100%;
  height: 140px;
  border: 2px dashed var(--ej-line);
  border-radius: 10px;
  overflow: hidden;
  cursor: pointer;
  transition: all 0.3s;
}

.cover-upload:hover {
  border-color: var(--ej-accent);
  background: color-mix(in srgb, var(--ej-ink) 2%, transparent);
}

.cover-preview {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.upload-placeholder {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  color: var(--ej-muted);
  font-size: 14px;
}

.upload-progress-container {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  position: relative;
  background: var(--ej-canvas);
}

.upload-progress-bar {
  position: absolute;
  bottom: 0;
  left: 0;
  height: 4px;
  background: var(--ej-accent);
  transition: width 0.2s ease;
}

.upload-progress-text {
  font-size: 14px;
  font-weight: 600;
  color: var(--ej-accent);
}

.file-input {
  display: none;
}

.remove-cover {
  margin-top: 10px;
  padding: 6px 12px;
  background: none;
  border: 1px solid #ff4d4f;
  color: #ff4d4f;
  border-radius: 6px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.3s;
}

.remove-cover:hover {
  background: #ff4d4f;
  color: white;
}

.radio-group {
  display: flex;
  gap: 20px;
}

.radio-item {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
}

/* 单选框外观见 styles/theme.css 的原生控件部分 */
.radio-label {
  font-size: 14px;
  color: var(--ej-ink);
}

/* 分类选择：边框、占位色与焦点态见 styles/theme.css */
.category-select {
  width: 100%;
  padding: 10px 12px;
  font-size: 14px;
  outline: none;
  cursor: pointer;
  transition: border-color 0.3s;
}

.required {
  color: var(--ej-coral-text);
  margin-left: 4px;
}

/* 标签输入 */
.tag-input-wrapper {
  position: relative;
  display: flex;
  gap: 8px;
}

.tag-input {
  flex: 1;
  padding: 10px 12px;
  border: 1px solid var(--ej-line);
  border-radius: 8px;
  font-size: 14px;
  outline: none;
  transition: border-color 0.3s;
}

.tag-input:focus {
  border-color: var(--ej-accent);
}

.tag-add-btn {
  width: 40px;
  height: 40px;
  border: 1px solid var(--ej-accent);
  background: var(--ej-surface);
  color: var(--ej-accent);
  border-radius: 8px;
  font-size: 20px;
  cursor: pointer;
  transition: all 0.3s;
}

.tag-add-btn:hover {
  background: var(--ej-accent);
  color: var(--ej-surface);
}

/* 标签联想列表 */
.tag-suggestions {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  right: 48px;
  background: var(--ej-surface);
  border: 1px solid var(--ej-line);
  border-radius: 8px;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.1);
  max-height: 200px;
  overflow-y: auto;
  z-index: 100;
}

.tag-suggestion-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 14px;
  cursor: pointer;
  transition: background 0.2s;
}

.tag-suggestion-item:hover {
  background: var(--ej-canvas);
}

.tag-name {
  font-size: 14px;
  color: var(--ej-ink);
}

.tag-count {
  font-size: 12px;
  color: var(--ej-muted);
}

/* 热门标签 */
.hot-tags {
  margin-top: 12px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.hot-tags-label {
  font-size: 12px;
  color: var(--ej-muted);
}

.hot-tag-item {
  display: inline-block;
  padding: 4px 12px;
  background: var(--ej-canvas);
  color: var(--ej-accent);
  border-radius: 12px;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.2s;
}

.hot-tag-item:hover {
  background: color-mix(in srgb, var(--ej-ink) 10%, transparent);
  transform: translateY(-2px);
}

.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.tag-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  background: color-mix(in srgb, var(--ej-ink) 10%, transparent);
  color: var(--ej-accent);
  border-radius: 16px;
  font-size: 13px;
}

.tag-remove {
  cursor: pointer;
  font-size: 16px;
  line-height: 1;
  opacity: 0.6;
  transition: opacity 0.2s;
}

.tag-remove:hover {
  opacity: 1;
}

.tag-hint {
  margin-top: 10px;
  font-size: 12px;
  color: var(--ej-muted);
}

/* 快捷键提示 */
.shortcuts {
  font-size: 13px;
}

.shortcut-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 8px 0;
  color: var(--ej-muted);
}

.shortcut-item:not(:last-child) {
  border-bottom: 1px solid var(--ej-hairline);
}

.key {
  background: var(--ej-canvas);
  padding: 3px 8px;
  border-radius: 4px;
  font-family: monospace;
  font-size: 12px;
  color: var(--ej-ink);
}

/* 响应式：窄屏把设置面板排到正文下方。分类是必填项，面板不能隐藏；快捷键只对实体键盘有意义 */
@media (max-width: 1000px) {
  .editor-container {
    flex-direction: column;
  }

  .editor-sidebar {
    width: 100%;
  }

  .sidebar-card.shortcuts {
    display: none;
  }
}

@media (max-width: 768px) {
  .top-bar {
    padding: 0 12px;
    height: 55px;
  }
  
  .top-bar-left {
    gap: 8px;
  }
  
  .logo {
    font-size: 18px;
  }
  
  .divider {
    display: none;
  }
  
  .page-title {
    font-size: 14px;
  }
  
  .top-bar-buttons {
    gap: 6px;
  }
  
  .btn {
    padding: 6px 12px;
    font-size: 12px;
    border-radius: 6px;
  }
  
  .editor-container {
    padding: 10px;
    margin-top: 65px;
  }
  
  .editor-main {
    padding: 15px;
    border-radius: 12px;
  }
  
  .title-input {
    font-size: 18px;
    padding: 12px 15px;
  }
  
  .summary-input {
    font-size: 14px;
    padding: 10px 15px;
  }
  
  .toolbar-wrapper {
    padding: 8px;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }
}

@media (max-width: 480px) {
  .top-bar {
    padding: 0 10px;
    height: 50px;
  }
  
  .top-bar-left {
    gap: 6px;
  }
  
  .logo {
    font-size: 16px;
  }
  
  .logo-icon {
    width: 24px;
    height: 24px;
  }
  
  .logo-text {
    display: none;
  }
  
  .page-title {
    font-size: 12px;
  }
  
  .top-bar-buttons {
    gap: 4px;
  }
  
  .btn {
    padding: 5px 8px;
    font-size: 11px;
  }
  
  .editor-container {
    padding: 8px;
    margin-top: 58px;
  }
  
  .editor-main {
    padding: 12px;
    border-radius: 10px;
  }
  
  .title-input {
    font-size: 16px;
    padding: 10px 12px;
    border-radius: 8px;
  }
  
  .summary-input {
    font-size: 13px;
    padding: 8px 12px;
  }
  
  /* 工具栏滚动 */
  .toolbar-wrapper {
    padding: 6px;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }
  
  /* 发布弹窗 */
  .publish-modal {
    width: 95%;
    max-height: 85vh;
    border-radius: 15px;
  }
  
  .modal-header h3 {
    font-size: 16px;
  }
  
  .modal-body {
    padding: 15px;
  }
  
  .form-group label {
    font-size: 13px;
  }
  
  .form-input {
    font-size: 14px;
  }
  
  .publish-btn {
    padding: 10px 20px;
    font-size: 13px;
  }
}

.editor-container{box-sizing:border-box}
:global(#app .article-editor-page .editor-container){max-width:none;gap:20px;padding-left:16px;padding-right:16px}
@media(min-width:1200px){:global(#app .article-editor-page .editor-container){padding-left:192px}}
@media(min-width:1200px) and (max-width:1599px){:global(#app .article-editor-page.with-writing-assistant .editor-container){padding-left:16px}}
.editor-main{overflow:visible!important;background:var(--ej-surface,var(--ej-canvas));border-radius:14px}
.title-input{background:transparent!important;padding-bottom:12px}
.summary-toggle{align-self:flex-start;margin:0 24px 12px;padding:4px 0;border:0;background:transparent;color:var(--ej-muted);cursor:pointer}
.save-status-button{border:0;background:transparent;text-align:left;cursor:pointer}
.summary-input{background:transparent!important;overflow:hidden;resize:none;max-height:none}
@media(max-width:767px){.editor-container{padding:12px!important}}

.editor-sidebar{scroll-margin-top:200px}

:global(#app .tiptap-document .title-input){font-size:clamp(26px,3vw,34px);padding-left:52px}
.tiptap-document .title-input::placeholder{color:var(--ej-muted)}
.tiptap-document .summary-toggle{margin-left:52px}
.tiptap-document :deep(.tiptap-editor){border:0;border-radius:0}
.tiptap-document :deep(.tiptap-editor .toolbar){border-radius:0;border-top:1px solid var(--ej-line);padding-left:42px}
.tiptap-document :deep(.tiptap-editor .ProseMirror p){margin-bottom:8px;line-height:1.8}
@media(max-width:767px){:global(#app .tiptap-document .title-input){padding-left:35px}.tiptap-document .summary-toggle{margin-left:35px}.tiptap-document :deep(.tiptap-editor .toolbar){padding-left:6px}}
</style>

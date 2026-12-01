<template>
  <div class="home-page">
<!-- 登录弹窗 -->
    <el-dialog
      v-model="showLoginDialog"
      title=""
      :width="dialogWidth"
      :show-close="true"
      destroy-on-close
      class="modern-dialog ej-dialog"
     append-to-body>
      <LoginForm @success="handleLoginSuccess" @switchToRegister="switchToRegister" />
    </el-dialog>

    <!-- 注册弹窗 -->
    <el-dialog
      v-model="showRegisterDialog"
      title=""
      :width="dialogWidth"
      :show-close="true"
      destroy-on-close
      class="modern-dialog ej-dialog"
     append-to-body>
      <RegisterForm @success="handleRegisterSuccess" @switchToLogin="switchToLogin" />
    </el-dialog>

    <!-- 主容器 -->
    <div class="container">
      <HomeStudio @write="goToCreate" @assistant="goToAiChat" />

      <!-- 分类导航 -->
      <div v-if="categories.length > 0" class="category-nav">
        <button
          class="category-item"
          :class="{ active: selectedCategoryId === null }"
          @click="filterByCategory(null)"
        >
          全部
        </button>
        <button
          v-for="category in categories" 
          :key="category.categoryId"
          class="category-item"
          :class="{ active: selectedCategoryId === category.categoryId }"
          @click="filterByCategory(category.categoryId)"
        >
          {{ category.categoryName }}
        </button>
      </div>
      
      <!-- 主内容区域 -->
      <div class="main-content">
        <!-- 文章列表 -->
        <div class="articles-section">
          <div class="section-header">
            <h2 class="section-title">精选文章</h2>
            <div class="sort-tabs">
              <button 
                v-for="tab in sortTabs" 
                :key="tab.value"
                class="sort-tab"
                :class="{ active: currentSort === tab.value }"
                @click="changeSortType(tab.value)"
              >
                {{ tab.label }}
              </button>
            </div>
          </div>
          <div class="reading-filter">
            <label><input v-model="readableOnly" type="checkbox" @change="changeReadableFilter">只看可读</label>
            <span>{{ readableOnly ? (isLogin ? '仅展示你现在可以阅读全文的文章' : '仅展示游客可读的文章') : (currentSort === 'recommend' ? (isLogin ? '优先推荐可读文章，兼顾关注领域、近期互动与新内容' : '优先推荐游客可读的文章，兼顾社区热度和新内容') : '文章卡片会标明阅读等级') }}</span>
            <RouterLink v-if="isLogin && currentSort === 'recommend'" to="/ai-memory">调整关注领域 ↗</RouterLink><button v-if="isLogin && currentSort==='recommend'" class="recommend-preferences" @click="showRecommendationPreferences=true">推荐偏好</button>
          </div>
          <div class="article-feed" :class="{ 'article-feed--recommend': currentSort === 'recommend' }">
            <button
              v-if="currentSort === 'recommend'"
              type="button"
              class="recommend-refresh"
              :disabled="loading"
              :aria-busy="refreshingRecommendation"
              @click="refreshRecommendation"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path d="M20 7v5h-5M4 17v-5h5M5.5 8a7.5 7.5 0 0 1 12.4-2L20 12M4 12l2.1 6A7.5 7.5 0 0 0 18.5 16" />
              </svg>
              <span>换一换</span>
            </button>
            <div v-if="loading && articles.length === 0" class="loading">加载中...</div>
            <div v-else-if="articleLoadFailed" class="empty-state" role="status">
              <p>文章加载失败，请重试</p>
              <button type="button" class="sort-tab" @click="loadArticles()">重新加载</button>
            </div>
            <div v-else-if="articles.length === 0" class="empty-state">
              <p>{{ readableOnly ? '当前筛选下暂无可读文章' : '暂无文章' }}</p>
              <button v-if="readableOnly" class="sort-tab" @click="readableOnly = false; changeReadableFilter()">查看全部文章</button>
            </div>
            <div v-else class="article-grid" :class="{ 'is-loading': loading }">
              <div
                v-for="(article, articleIndex) in articles"
                :key="article.articleId || article.id"
                class="article-card"
                :class="{ 'is-menu-open': feedbackMenuId === String(article.articleId || article.id) }"
                tabindex="0"
                role="link"
                @keydown.enter="viewArticle(article.articleId || article.id)"
                @click="viewArticle(article.articleId || article.id)"
              >
                <div class="cover-wrapper">
                  <img
                    v-if="getImageUrl(article.coverImage || article.cover) && getImageUrl(article.coverImage || article.cover) !== DEFAULT_ARTICLE_COVER"
                    v-lazyload="{
                      src: getThumbUrl(getImageUrl(article.coverImage || article.cover)) || getImageUrl(article.coverImage || article.cover),
                      fallback: getImageUrl(article.coverImage || article.cover)
                    }"
                    :alt="article.title"
                    class="article-cover"
                    @error="handleCoverError($event, article.coverImage || article.cover)"
                  >
                  <CoverPlaceholder v-else class="no-cover-placeholder" :title="stripHtmlTags(article.title)" :label="categoryLabel(article)" />
                </div>

                <div class="article-info">
                  <div class="studio-card-index">
                    <span class="card-kicker"><span class="card-dot" aria-hidden="true"></span><span class="card-number">{{ String(articleIndex + 1).padStart(2, '0') }}</span><span class="card-kicker-text">{{ cardKicker(article) }}</span></span>
                    <span class="card-actions">
                      <span v-if="isLogin && currentSort === 'recommend'" class="card-menu" @click.stop @keydown.stop>
                        <el-dropdown trigger="click" @command="(kind: string) => recommendationFeedback(article.articleId || article.id, kind)" @visible-change="(open: boolean) => { feedbackMenuId = open ? String(article.articleId || article.id) : '' }">
                          <button type="button" class="card-more" :disabled="!!feedbackBusy" :aria-label="`调整《${article.title}》的推荐`">⋯</button>
                          <template #dropdown><el-dropdown-menu><el-dropdown-item command="not_interested">不感兴趣</el-dropdown-item><el-dropdown-item command="hide_author">不再推荐该作者</el-dropdown-item></el-dropdown-menu></template>
                        </el-dropdown>
                      </span>
                      <span class="card-arrow" aria-hidden="true" style="--space-icon-size: 20px"><SpaceIcon site name="link">↗</SpaceIcon></span>
                    </span>
                  </div>
                  <span v-if="article.requiredLevel > 0" class="reading-level-badge">{{ article.readableNow === false ? `需 L${article.requiredLevel} 解锁` : `L${article.requiredLevel} · 可读` }}</span>
                  <div class="article-title">{{ article.title }}</div>
                  <p v-if="article.summary" class="article-deck">{{ stripHtmlTags(article.summary) }}</p>
                  <div class="article-byline">
                    <span class="byline-author">
                      <SpaceAvatar :src="article.authorAvatar" :name="cardAuthor(article)" :user-id="article.userId ?? article.authorId" class="byline-avatar" />
                      <span class="byline-name">{{ cardAuthor(article) }}</span>
                    </span>
                    <span>{{ formatNumber(article.viewCount || 0) }} 次阅读</span>
                  </div>
                </div>
              </div>
            </div>

          </div>

          <!-- 分页 -->
          <div v-if="currentSort !== 'recommend' && totalPages > 0" class="pagination">
            <button 
              class="page-btn" 
              :disabled="currentPage === 1"
              @click="changePage(currentPage - 1)"
            >
              上一页
            </button>
            <span class="page-info">{{ currentPage }} / {{ totalPages || 1 }}</span>
            <button 
              class="page-btn" 
              :disabled="currentPage >= totalPages"
              @click="changePage(currentPage + 1)"
            >
              下一页
            </button>
          </div>
        </div>

      </div>
    </div>
  </div>
  <RecommendationPreferences v-model="showRecommendationPreferences" @changed="loadArticles" />
</template>

<script setup lang="ts">
import RecommendationPreferences from '@/components/RecommendationPreferences.vue'
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import LoginForm from '@/components/LoginForm.vue'
import RegisterForm from '@/components/RegisterForm.vue'
import HomeStudio from '@/components/HomeStudio.vue'
import CoverPlaceholder from '@/components/CoverPlaceholder.vue'
import request from '@/utils/request'
import { latestRequest } from '@/utils/latestRequest'
import { articleCoverUrl, DEFAULT_ARTICLE_COVER, getThumbUrl } from '@/utils/image'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import { eventBus, EVENT_AUTH_EXPIRED, EVENT_AUTH_CHANGED } from '@/utils/eventBus'
import { latestNotify } from '@/utils/notification'
import { watch } from 'vue'

const router = useRouter()
const route = useRoute()

// 弹窗状态
const showLoginDialog = ref(false)
const showRegisterDialog = ref(false)
const redirectPath = ref('')

// 响应式弹窗宽度
const dialogWidth = ref('420px')

// 检测屏幕宽度并设置弹窗宽度
function updateDialogWidth() {
  if (window.innerWidth <= 480) {
    dialogWidth.value = '90%'
  } else {
    dialogWidth.value = '420px'
  }
}

// 组件卸载时清理定时器和事件监听
onUnmounted(() => {
  // 清理未读消息轮询定时器
  if (unreadTimer) {
    clearInterval(unreadTimer)
    unreadTimer = null
  }
  // 移除登录过期事件监听
  eventBus.off(EVENT_AUTH_EXPIRED, handleAuthExpired)
  eventBus.off(EVENT_AUTH_CHANGED, handleAuthChanged)
  articleRequests.cancel()
  window.removeEventListener('resize', updateDialogWidth)
})

// 状态
const loading = ref(false)
const refreshingRecommendation = ref(false)
const articleLoadFailed = ref(false)
const articleRequests = latestRequest()
const articles = ref<any[]>([])
const currentSort = ref('recommend')
const showRecommendationPreferences=ref(false),feedbackBusy=ref('')
// 正在展开“调整推荐”菜单的卡片，菜单打开期间保持更多按钮可见
const feedbackMenuId = ref('')
async function recommendationFeedback(id:string,kind:string){if(feedbackBusy.value)return;feedbackBusy.value=id;try{await request.put(`/recommendation/feedback/${id}`,{kind});ElMessage.success('推荐偏好已更新');await loadArticles()}catch(e){ElMessage.error(e instanceof Error?e.message:'反馈失败，请重试')}finally{feedbackBusy.value=''}}
const readableOnly = ref(false)
const currentPage = ref(1)
const totalPages = ref(0)
const isLogin = ref(false)
const nickName = ref('用户')
const avatar = ref('')
const userStats = ref({
  followingCount: 0,
  followerCount: 0,
  articleCount: 0
})

// 未读消息总数
const totalUnreadCount = ref(0)
let unreadTimer: number | null = null
let isLoadingUnread = false  // 防抖标记

// 分类和标签
const categories = ref<any[]>([])
const selectedCategoryId = ref<number | null>(null)

// 分类 id → 名称（含二级分类），用于卡片眉题和无封面占位
const categoryNames = computed(() => {
  const names = new Map<string, string>()
  for (const category of categories.value) {
    names.set(String(category.categoryId), category.categoryName)
    for (const child of category.children || []) names.set(String(child.categoryId), child.categoryName)
  }
  return names
})

function categoryLabel(article: any): string {
  return article.categoryId ? categoryNames.value.get(String(article.categoryId)) || '' : ''
}

// 卡片眉题：推荐流显示推荐理由，其他排序显示分类
function cardKicker(article: any): string {
  if (currentSort.value === 'recommend' && article.recommendationReason) return article.recommendationReason
  return categoryLabel(article) || '文章'
}

function cardAuthor(article: any): string {
  return article.authorName || article.nickName || '社区创作者'
}

// 排序选项
const sortTabs = [
  { label: '推荐', value: 'recommend' },
  { label: '最新发布', value: 'latest' },
  { label: '最热门', value: 'hottest' },
  { label: '点赞最多', value: 'liked' }
]

// 处理图片URL，如果是相对路径则添加后端地址
const getImageUrl = (url?: string) => articleCoverUrl(url, DEFAULT_ARTICLE_COVER)

// 初始化
let articleAccount: string | null = null
function init() {
  const token = localStorage.getItem('token')
  const storedNickName = localStorage.getItem('nickName')
  const storedAvatar = localStorage.getItem('avatar')
  
  isLogin.value = !!token
  articleAccount = token ? localStorage.getItem('userId') : null
  
  if (isLogin.value) {
    nickName.value = storedNickName || '用户'
    avatar.value = storedAvatar || ''
  } else {
    nickName.value = '用户'
    avatar.value = ''
    totalUnreadCount.value = 0
    if (unreadTimer) {
      clearInterval(unreadTimer)
      unreadTimer = null
    }
  }
}

function handleAuthChanged() {
  const previousAccount = articleAccount
  const wasLoggedIn = isLogin.value
  init()
  if (articleAccount === previousAccount && isLogin.value === wasLoggedIn) return
  currentPage.value = 1
  void loadArticles()
}

// 401登录过期处理回调
function handleAuthExpired() {
  handleAuthChanged()
  showLoginDialog.value = true
}

// Header buttons can change only the query while Home stays mounted. Consume
// each open request so closing and clicking the same button works again.
watch(() => route.query, query => {
  if (route.path !== '/') return
  const register = query.register === 'true'
  if (!register && query.login !== 'true') return
  redirectPath.value = typeof query.redirect === 'string' ? query.redirect : ''
  showRegisterDialog.value = register
  showLoginDialog.value = !register
  const remainingQuery = { ...query }
  delete remainingQuery.login
  delete remainingQuery.register
  delete remainingQuery.redirect
  void router.replace({ path: '/', query: remainingQuery, hash: route.hash })
}, { immediate: true })

onMounted(() => {
  init()
  // 监听登录过期事件
  eventBus.on(EVENT_AUTH_EXPIRED, handleAuthExpired)
  eventBus.on(EVENT_AUTH_CHANGED, handleAuthChanged)
  loadCategories()  // 获取分类列表
  loadArticles()
  if (isLogin.value) {
    loadUserInfo()
    loadUnreadCount()
    // 定时轮询未读消息数（每60秒）
    unreadTimer = window.setInterval(() => {
      if (isLogin.value) {
        loadUnreadCount()
      }
    }, 60000)
  }
  
  // 初始化和监听窗口大小变化
  updateDialogWidth()
  window.addEventListener('resize', updateDialogWidth)
})

async function loadArticles(page = currentPage.value, refresh = false) {
  const run = articleRequests.begin()
  loading.value = true
  refreshingRecommendation.value = refresh
  if (!refresh) articleLoadFailed.value = false
  const recommend = currentSort.value === 'recommend'
  const endpoint = recommend ? '/article/recommend' : '/article/list'
  const params: any = { page, size: 12, sort: currentSort.value, readableOnly: readableOnly.value }
  if (selectedCategoryId.value) params.categoryId = selectedCategoryId.value
  try {
    let response = await request.get(endpoint, { params, signal: run.signal })
    if (!run.isCurrent()) return
    if (recommend && page > 1 && response.data?.records?.length === 0) {
      // The result pool can shrink while the user is browsing it.
      params.page = 1
      response = await request.get(endpoint, { params, signal: run.signal })
      if (!run.isCurrent()) return
    }
    if (!Array.isArray(response.data?.records)) throw new Error('文章列表响应格式不正确')
    articles.value = response.data.records
    currentPage.value = params.page
    totalPages.value = response.data.pages || 1
    articleLoadFailed.value = false
  } catch {
    if (run.isCurrent()) {
      if (refresh && articles.value.length) {
        ElMessage.warning('换一批失败，请重试')
      } else {
        articleLoadFailed.value = true
        totalPages.value = 0
      }
    }
  } finally {
    if (run.isCurrent()) {
      loading.value = false
      refreshingRecommendation.value = false
    }
  }
}

function refreshRecommendation() {
  if (loading.value) return
  const nextPage = currentPage.value < totalPages.value ? currentPage.value + 1 : 1
  void loadArticles(nextPage, true)
}

function changeReadableFilter() {
  currentPage.value = 1
  loadArticles()
}

// 加载未读消息总数（带防抖）
async function loadUnreadCount() {
  if (isLoadingUnread) return  // 防止重复请求
  isLoadingUnread = true
  try {
    const response = await request.get('/chat/total-unread-count')
    if (response.code === 200) {
      totalUnreadCount.value = response.data || 0
    }
  } catch (error) {
    console.error('加载未读消息数失败:', error)
  } finally {
    isLoadingUnread = false
  }
}

// 加载用户信息
async function loadUserInfo() {
  try {
    const userId = localStorage.getItem('userId')
    if (!userId) return
    
    const response = await request.get(`/user/space/${userId}`)
    
    if (response.code === 200 && response.data) {
      nickName.value = response.data.nickName || '用户'
      localStorage.setItem('nickName', response.data.nickName || '用户')
      
      if (response.data.avatar) {
        avatar.value = response.data.avatar
        localStorage.setItem('avatar', response.data.avatar)
      }
      
      // 更新统计数据
      userStats.value = {
        followingCount: response.data.followingCount || 0,
        followerCount: response.data.followerCount || 0,
        articleCount: response.data.articleCount || 0
      }
    }
  } catch (error) {
    console.error('加载用户信息失败:', error)
  }
}

// 获取分类列表
async function loadCategories() {
  try {
    const response = await request.get('/category/list')
    if (response.code === 200) {
      categories.value = response.data || []
    }
  } catch (error) {
    console.error('获取分类失败:', error)
  }
}

// 按分类筛选
function filterByCategory(categoryId: number | null) {
  if (selectedCategoryId.value === categoryId && !articleLoadFailed.value) return
  selectedCategoryId.value = categoryId
  currentPage.value = 1
  loadArticles()
}

// 切换排序
function changeSortType(sort: string) {
  if (currentSort.value === sort && !articleLoadFailed.value) return
  currentSort.value = sort
  currentPage.value = 1
  loadArticles()
}

// 切换页码
function changePage(page: number) {
  currentPage.value = page
  loadArticles()
  window.scrollTo({ top: 400, behavior: 'smooth' })
}

// 查看文章
function viewArticle(articleId: string) {
  // 移动端在当前页面打开，电脑端新开页面
  if (window.innerWidth <= 768) {
    router.push(`/article/${articleId}`)
  } else {
    window.open(`/article/${articleId}`, '_blank')
  }
}

// 格式化数字
function formatNumber(num: number) {
  if (num >= 10000) {
    return (num / 10000).toFixed(1) + '万'
  }
  return num
}

// 导航函数
function goToCreate() {
  if (!isLogin.value) {
    redirectPath.value = '/create-article?new=true'
    showLoginDialog.value = true
    return
  }
  router.push('/create-article?new=true')
}

// 新通知到达时弹 toast（不在通知页时才提示）
watch(latestNotify, (msg) => {
  if (!msg) return
  if (route.path === '/notifications') return
  ElMessage({
    message: `${msg.senderNickname || '有人'} ${msg.content}`,
    type: 'info',
    duration: 3000,
    showClose: true
  })
})

// 跳转到 AI 助手
function goToAiChat() {
  if (!isLogin.value) {
    redirectPath.value = '/ai-chat'
    showLoginDialog.value = true
    return
  }
  router.push('/ai-chat')
}

// 登录成功处理
function handleLoginSuccess(message = '登录成功') {
  showLoginDialog.value = false
  if (isLogin.value) {
    loadUserInfo()
    loadUnreadCount()
    // 启动定时轮询
    if (!unreadTimer) {
      unreadTimer = window.setInterval(() => {
        if (isLogin.value) {
          loadUnreadCount()
        }
      }, 60000)
    }
  }
  ElMessage.success(message)
  
  // 如果有重定向路径，跳转到目标页面
  if (redirectPath.value) {
    const path = redirectPath.value
    redirectPath.value = ''
    router.push(path)
  }
}

// 注册成功处理
function handleRegisterSuccess() {
  showRegisterDialog.value = false
  handleLoginSuccess('注册成功，已自动登录')
}

// 切换到注册
function switchToRegister() {
  showLoginDialog.value = false
  showRegisterDialog.value = true
}

// 切换到登录
function switchToLogin() {
  showRegisterDialog.value = false
  showLoginDialog.value = true
}

function handleCoverError(e: Event, originalCover?: string) {
  const target = e.target as HTMLImageElement
  const currentSrc = target.src
  
  // 缩略图加载失败，回退到原图
  if (currentSrc.includes('/thumbnails/') && originalCover) {
    target.src = getImageUrl(originalCover)
    return
  }
  
  // 原图也加载失败，显示默认封面
  target.src = 'data:image/svg+xml,%3Csvg width="300" height="180" xmlns="http://www.w3.org/2000/svg"%3E%3Crect width="300" height="180" fill="%23f0f2f5"/%3E%3Ctext x="150" y="90" font-family="Arial" font-size="24" fill="%23999" text-anchor="middle" dominant-baseline="middle"%3EEasyJob%3C/text%3E%3Ctext x="150" y="120" font-family="Arial" font-size="14" fill="%23ccc" text-anchor="middle" dominant-baseline="middle"%3E默认封面%3C/text%3E%3C/svg%3E'
}

// 去除HTML标签
function stripHtmlTags(str: string): string {
  if (!str) return ''
  return str.replace(/<[^>]*>/g, '')
}

</script>

<style scoped src="./Home.scoped.css"></style>

<!-- 全局样式用于弹窗 -->
<style>
.modern-dialog .el-dialog {
  border-radius: 15px;
  overflow: hidden;
  box-shadow: 0 10px 40px rgba(0, 0, 0, 0.15);
}

.modern-dialog .el-dialog__header {
  padding: 0;
  margin: 0;
  height: 0;
}

.modern-dialog .el-dialog__body {
  padding: 0;
}

.modern-dialog .el-dialog__headerbtn {
  top: 12px;
  right: 12px;
  width: 32px;
  height: 32px;
  font-size: 18px;
  z-index: 10;
  background: rgba(0, 0, 0, 0.05);
  border-radius: 50%;
  transition: all 0.2s;
}

.modern-dialog .el-dialog__headerbtn:hover {
  background: rgba(0, 0, 0, 0.1);
}

.modern-dialog .el-dialog__headerbtn .el-dialog__close {
  color: var(--ej-body);
}

.modern-dialog .el-dialog__headerbtn:hover .el-dialog__close {
  color: var(--ej-ink);
}

/* 移动端弹窗宽度适配 */
@media (max-width: 480px) {
  .modern-dialog .el-dialog {
    width: calc(100vw - 30px) !important;
    max-width: calc(100vw - 30px) !important;
    margin: 15px auto !important;
    border-radius: 12px;
  }
  
  .modern-dialog .el-dialog__headerbtn {
    top: 8px;
    right: 8px;
    width: 28px;
    height: 28px;
    font-size: 16px;
  }
}

/* 额外的移动端适配 */
@media (max-width: 480px) {
  .modern-dialog .el-dialog {
    width: 90% !important;
  }
}
</style>

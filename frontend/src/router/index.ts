import { createRouter, createWebHistory } from 'vue-router'
import { ElMessage } from 'element-plus'
import { isChunkLoadError, recoverFromChunkError, setPendingRoutePath } from '@/utils/chunkRecovery'

declare module 'vue-router' {
  interface RouteMeta {
    /**
     * AI 任务浮窗默认停靠在右下角；页面在该区域有固定控件时声明避让方式：
     * top - 底部是输入区，改停在顶部；above-actions - 窄屏右下角有浮动按钮组，排到按钮组上方
     */
    aiRunDock?: 'top' | 'above-actions'
  }
}

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(to, from, savedPosition) {
    // Article headings arrive asynchronously and account for the sticky reading toolbar.
    if (to.name === 'ArticleDetail' && to.hash) return false
    // Switching channel/topic/sort on Home updates query in-place without jumping back to top.
    if (to.name === 'Home' && from.name === 'Home' && to.path === from.path) return false
    return savedPosition || { top: 0, left: 0 }
  },
  routes: [
    { path: '/growth-shop', name: 'GrowthShop', component: () => import('@/views/GrowthShop.vue') },
    { path: '/account-security', name: 'AccountSecurity', component: () => import('@/views/AccountSecurity.vue') },
    { path: '/password-reset', name: 'PasswordReset', component: () => import('@/views/PasswordReset.vue') },
    { path: '/admin', name: 'AdminConsole', component: () => import('@/views/AdminConsole.vue') },
    { path: '/ai-plugins', name: 'AiPlugins', component: () => import('@/views/AiPlugins.vue') },
    { path: '/ai-plugins/callback', name: 'AiPluginCallback', component: () => import('@/views/AiPlugins.vue') },
    { path: '/ai-memory', name: 'MemoryManagement', component: () => import('@/views/MemoryManagement.vue') },
    {
      path: '/',
      name: 'Home',
      component: () => import('@/views/Home.vue')
    },
    {
      path: '/login',
      name: 'Login',
      redirect: { path: '/', query: { login: 'true' } }
    },
    {
      path: '/register',
      name: 'Register',
      redirect: { path: '/', query: { register: 'true' } }
    },
    {
      path: '/article/:id',
      name: 'ArticleDetail',
      component: () => import('@/views/ArticleDetail.vue'),
      meta: { aiRunDock: 'above-actions' }
    },
    {
      path: '/video/:id',
      name: 'VideoDetail',
      component: () => import('@/views/VideoWatch.vue')
    },
    {
      path: '/user-space/:id?',
      name: 'UserSpace',
      component: () => import('@/views/UserSpace.vue')
    },
    {
      path: '/create-article',
      name: 'CreateArticle',
      component: () => import('@/views/CreateArticle.vue')
    },
    {
      path: '/submit-video/:id?',
      name: 'SubmitVideo',
      component: () => import('@/views/VideoSubmit.vue')
    },
    {
      path: '/edit-article',
      name: 'EditArticle',
      component: () => import('@/views/EditArticle.vue')
    },
    ...(import.meta.env.VITE_COLLAB_ENABLED === 'true' ? [
      {
        path: '/collab/:session/join',
        name: 'CollabInvite',
        component: () => import('@/views/CollabInvite.vue')
      },
      {
        path: '/collab/:session',
        name: 'CollabDraft',
        component: () => import('@/views/CollabDraft.vue')
      }
    ] : []),
    {
      path: '/draft-box',
      name: 'DraftBox',
      component: () => import('@/views/DraftBox.vue')
    },
    {
      path: '/edit-profile',
      name: 'EditProfile',
      component: () => import('@/views/EditProfile.vue')
    },
    {
      path: '/my-media',
      name: 'MyMedia',
      component: () => import('@/views/MyMedia.vue')
    },
    {
      path: '/space-customization',
      name: 'SpaceCustomization',
      component: () => import('@/views/SpaceCustomization.vue')
    },
    {
      path: '/followers-following',
      name: 'FollowersFollowing',
      component: () => import('@/views/FollowersFollowing.vue')
    },
    {
      path: '/search',
      name: 'Search',
      component: () => import('@/views/SearchResult.vue')
    },
    {
      path: '/chat',
      name: 'Chat',
      component: () => import('@/views/Chat.vue'),
      meta: { aiRunDock: 'top' }
    },
    {
      path: '/notifications',
      name: 'Notifications',
      component: () => import('@/views/Notifications.vue')
    },
    {
      path: '/ai-chat',
      name: 'AiChat',
      component: () => import('@/views/AiChat.vue')
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'NotFound',
      component: () => import('@/views/NotFound.vue')
    }
  ]
})

// 路由守卫 - 需要登录的页面
router.beforeEach((to, _from, next) => {
  setPendingRoutePath(to.fullPath)
  const token = localStorage.getItem('token')
  const needAuth = ['AccountSecurity', 'AdminConsole', 'CreateArticle', 'EditArticle', 'SubmitVideo', 'CollabDraft', 'DraftBox', 'EditProfile', 'SpaceCustomization', 'FollowersFollowing', 'Chat', 'AiChat', 'MemoryManagement', 'AiPlugins', 'AiPluginCallback', 'Notifications']
  
  if ((to.name === 'GrowthShop' || to.name === 'MyMedia' || needAuth.includes(to.name as string)) && !token) {
    // A restarted authorization must be initiated under the new login.
    const redirect = to.name === 'AiPluginCallback' ? '/ai-plugins' : to.fullPath
    next({ path: '/', query: { login: 'true', redirect } })
  } else {
    next()
  }
})

router.afterEach(() => {
  setPendingRoutePath(null)
})

router.onError((error, to) => {
  setPendingRoutePath(null)
  if (!isChunkLoadError(error)) return
  if (!recoverFromChunkError(to?.fullPath)) {
    ElMessage.warning('页面资源已更新，请刷新浏览器后重试')
  }
})

export default router

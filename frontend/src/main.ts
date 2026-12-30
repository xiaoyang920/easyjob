import { createApp } from 'vue'
import { createPinia } from 'pinia'
import './style.css'
import './styles/controls.css'
import App from './App.vue'
import router from './router'
import 'element-plus/theme-chalk/base.css'
import 'element-plus/theme-chalk/el-message.css'
import 'element-plus/theme-chalk/el-message-box.css'
import 'element-plus/theme-chalk/el-notification.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import lazyload from './directives/lazyload'
import { startAuthRenewal } from './utils/authSession'
import { getPendingRoutePath, recoverFromChunkError } from './utils/chunkRecovery'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from './utils/eventBus'
import { useSessionStore } from './stores/session'

const app = createApp(App)
const pinia = createPinia()
app.use(pinia)
const session = useSessionStore(pinia)
session.refresh()
eventBus.on(EVENT_AUTH_CHANGED, () => session.refresh())
eventBus.on(EVENT_AUTH_EXPIRED, () => session.refresh())
window.addEventListener('storage', event => {
  if (event.storageArea !== localStorage || (event.key !== null && event.key !== 'token' && event.key !== 'userId')) return
  const { signedIn, userId } = session
  session.refresh()
  if (signedIn !== session.signedIn || userId !== session.userId) eventBus.emit(EVENT_AUTH_CHANGED)
})
app.config.errorHandler = (error, _component, context) => {
  console.error('[EasyJob] 页面运行异常', context, error)
}
window.addEventListener('vite:preloadError', event => {
  const target = getPendingRoutePath() || window.location.href
  if (recoverFromChunkError(target)) event.preventDefault()
})
window.addEventListener('unhandledrejection', event => {
  console.error('[EasyJob] 异步操作异常', event.reason)
})

// 注册懒加载指令
app.directive('lazyload', lazyload)

app.use(router)
// Avoid exposing interactive navigation before the initial route is resolved.
void router.isReady().then(() => { app.mount('#app'); startAuthRenewal() }).catch(error => {
  console.error('[EasyJob] 应用启动失败', error)
  const root = document.getElementById('app')
  if (root) root.textContent = '页面加载失败，请刷新后重试。'
})

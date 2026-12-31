<template>
  <div ref="root" class="app-navigation" @keydown.esc="closeMenus">
    <template v-if="signedIn">
      <div class="app-nav-account" :class="{ 'is-open': accountOpen }" @pointerenter="enterAccount" @pointerleave="leaveAccount" @focusout="leaveAccountFocus">
        <button class="app-nav-avatar" :aria-expanded="accountOpen" aria-controls="app-account-panel" aria-label="账户菜单" @pointerenter="hoverAvatar" @pointerdown="beginAvatarPress" @click="toggleAccount" @keydown.down.prevent="openAccount">
          <SpaceAvatar class="app-nav-avatar-visual" :src="avatarUrl" :name="displayName" :user-id="accountUserId" />
        </button>
        <Transition name="app-account" :duration="{ enter: 1300, leave: 250 }">
          <div v-if="accountOpen" id="app-account-panel" class="app-account-menu">
            <div
              ref="cardShell"
              class="app-account-card-shell"
              @pointermove="onCardPointerMove"
              @pointerleave="resetCardTilt"
            >
              <div class="app-account-tilt" :style="cardTiltStyle">
                <span class="app-account-strap" aria-hidden="true" />
                <div class="app-account-card">
                  <span class="app-account-sheen" aria-hidden="true" />
                  <div class="app-account-scene" aria-hidden="true">
                    <img :src="bookmarkHeaderArt" alt="" class="app-account-scene-img" decoding="async" />
                    <span class="app-account-slot" />
                  </div>
                  <div class="app-account-body">
                    <div class="app-account-identity">
                      <RouterLink to="/user-space" class="app-account-name" :aria-label="displayName ? `${displayName}的个人空间` : '个人空间'" title="查看个人空间">{{ displayName }}</RouterLink>
                      <span v-if="readingLevel !== undefined" class="app-account-level" :aria-label="`阅读等级 L${readingLevel}`" title="累计有效阅读获得的等级">L{{ readingLevel }}</span>
                    </div>
                    <div class="app-account-stats" aria-label="用户统计">
                      <RouterLink :to="followingPath"><strong>{{ accountStats?.followingCount ?? '—' }}</strong><span>关注</span></RouterLink>
                      <RouterLink :to="followersPath"><strong>{{ accountStats?.followerCount ?? '—' }}</strong><span>粉丝</span></RouterLink>
                      <RouterLink to="/user-space"><strong>{{ accountStats?.articleCount ?? '—' }}</strong><span>文章</span></RouterLink>
                    </div>
                    <nav class="app-account-items" aria-label="账户设置">
                      <RouterLink to="/edit-profile">
                        <SpaceIcon site name="compose"><EditPen /></SpaceIcon>
                        <span class="app-account-item-label">编辑资料</span>
                        <svg class="app-account-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5" /></svg>
                      </RouterLink>
                      <RouterLink to="/account-security">
                        <Lock />
                        <span class="app-account-item-label">账号安全</span>
                        <svg class="app-account-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5" /></svg>
                      </RouterLink>
                      <RouterLink to="/growth-shop">
                        <SpaceIcon site name="coin"><Coin /></SpaceIcon>
                        <span class="app-account-item-label">硬币商城</span>
                        <svg class="app-account-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5" /></svg>
                      </RouterLink>
                      <RouterLink v-if="administrator" to="/admin" class="app-account-admin">
                        <Monitor />
                        <span class="app-account-item-label">管理后台</span>
                        <svg class="app-account-chevron" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5 10.5 8 6 12.5" /></svg>
                      </RouterLink>
                    </nav>
                    <div class="app-account-footer">
                      <button class="app-account-logout" @click="signOut"><SwitchButton /><span>退出登录</span></button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </Transition>
      </div>
      <button class="app-nav-toggle" :aria-expanded="mobileOpen" aria-controls="app-navigation-links" @click="mobileOpen = !mobileOpen; accountOpen = false">
        <component :is="mobileOpen ? Close : Menu" /><span>{{ currentLabel }}</span>
      </button>
      <nav id="app-navigation-links" class="app-nav-links" :class="{ 'is-open': mobileOpen }" aria-label="平台导航">
        <template v-for="item in links" :key="item.path">
          <div
            v-if="item.path === '/create-article'"
            class="app-nav-create-wrap"
            :class="{ 'is-open': createMenuOpen }"
            @pointerenter="enterCreateMenu"
            @pointerleave="leaveCreateMenu"
            @focusout="leaveCreateFocus"
          >
            <RouterLink
              :to="item.path"
              title="创作（写文章或投稿视频）"
              class="app-nav-link"
              :class="{ 'is-current': currentPath === '/create-article' || currentPath === '/submit-video' }"
              :aria-current="currentPath === '/create-article' || currentPath === '/submit-video' ? 'page' : undefined"
              @focus="createMenuOpen = true"
            >
              <span class="app-nav-icon">
                <SpaceIcon site :name="item.decoration" :fallback-name="item.fallback" :active="currentPath === '/create-article' || currentPath === '/submit-video'"><component :is="item.icon" /></SpaceIcon>
              </span>
              <span>{{ item.label }}</span>
            </RouterLink>
            <div v-if="createMenuOpen" class="app-create-menu" role="menu" aria-label="选择创作方式">
              <RouterLink to="/create-article" class="app-create-option" role="menuitem" @click="closeMenus">
                <EditPen />
                <div><strong>写文章</strong><small>支持草稿保存与多人协作</small></div>
              </RouterLink>
              <RouterLink to="/submit-video" class="app-create-option" role="menuitem" @click="closeMenus">
                <VideoCamera />
                <div><strong>投稿视频</strong><small>边传边填，送审后公开发布</small></div>
              </RouterLink>
              <RouterLink to="/my-media" class="app-create-option is-subtle" role="menuitem" @click="closeMenus">
                <FolderOpened />
                <div><strong>我的媒体库</strong><small>管理私有视频与音频素材</small></div>
              </RouterLink>
            </div>
          </div>
          <RouterLink
            v-else
            :to="item.path"
            :title="item.path==='/chat' ? `私信未读 ${unread}，新消息请求 ${requestUnread}` : item.label"
            class="app-nav-link"
            :class="{ 'is-current': currentPath === item.path }"
            :aria-current="currentPath === item.path ? 'page' : undefined"
          >
            <span class="app-nav-icon">
              <SpaceIcon site :name="item.decoration" :fallback-name="item.fallback" :active="currentPath === item.path"><component :is="item.icon" /></SpaceIcon>
              <span v-if="badge(item.path)" class="app-nav-badge">{{ badge(item.path) > 99 ? '99+' : badge(item.path) }}</span>
            </span>
            <span>{{ item.label }}</span>
          </RouterLink>
        </template>
        <div class="app-mobile-create-row">
          <RouterLink to="/submit-video" class="app-mobile-create-link" @click="closeMenus"><VideoCamera /><span>投稿视频</span></RouterLink>
          <RouterLink to="/my-media" class="app-mobile-create-link" @click="closeMenus"><FolderOpened /><span>我的媒体</span></RouterLink>
        </div>
      </nav>
    </template>
    <template v-else>
      <button class="nav-btn" @click="login">登录</button>
      <button class="nav-btn primary" @click="register">注册</button>
    </template>
  </div>
</template>

<script setup lang="ts">
import { signOutSession } from '@/utils/authSession'
import { subscribeChatEvents } from '@/utils/chatRealtime'
import { aiRunCount } from '@/utils/aiRuns'
import { ElMessage } from 'element-plus'
import { computed, ref, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSessionStore } from '@/stores/session'
import { EditPen, Document, ChatDotRound, Bell, User, Menu, Close, SwitchButton, Lock, Monitor, Coin, Cpu, VideoCamera, FolderOpened } from '@element-plus/icons-vue'
import request from '@/utils/request'
import { latestRequest } from '@/utils/latestRequest'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import SpaceIcon from '@/components/SpaceIcon.vue'
import bookmarkHeaderArt from '@/assets/account-bookmark-header.webp'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from '@/utils/eventBus'
import { notifyUnreadCount, fetchNotifyUnreadCount, receiveNotification, scheduleNotificationRefresh, resetNotifyState } from '@/utils/notification'

type AccountStats = { followingCount: number; followerCount: number; articleCount: number }
const props = withDefaults(defineProps<{ authenticated?: boolean; unreadMessages?: number; avatar?: string; nickname?: string; stats?: AccountStats }>(), { authenticated: undefined })
const emit = defineEmits<{ login: []; register: []; logout: [] }>()
const route = useRoute()
const router = useRouter()
const root = ref<HTMLElement>()
const cardShell = ref<HTMLElement>()
const session = useSessionStore()
const signedIn = computed(() => props.authenticated ?? session.signedIn)
const mobileOpen = ref(false)
const accountOpen = ref(false)
const createMenuOpen = ref(false)
let createCloseTimer: ReturnType<typeof setTimeout> | undefined
function enterCreateMenu(event: PointerEvent) {
  if (event.pointerType !== 'mouse') return
  clearTimeout(createCloseTimer)
  createMenuOpen.value = true
}
function leaveCreateMenu(event: PointerEvent) {
  if (event.pointerType !== 'mouse') return
  clearTimeout(createCloseTimer)
  createCloseTimer = setTimeout(() => { createMenuOpen.value = false }, 180)
}
function leaveCreateFocus(event: FocusEvent) {
  if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null)) {
    clearTimeout(createCloseTimer)
    createMenuOpen.value = false
  }
}

// 真实 3D 悬挂弹簧微倾与柔和丝绸光泽（二阶阻尼弹簧 + 帧率无关步长，120Hz 屏同样舒缓）
const tiltX = ref(0)
const tiltY = ref(0)
const glareX = ref(50)
const glareY = ref(20)
const glareOpacity = ref(0)
let targetTiltX = 0
let targetTiltY = 0
let velTiltX = 0
let velTiltY = 0
let targetGlareX = 50
let targetGlareY = 20
let targetGlareOpacity = 0
let tiltRaf = 0
let lastTiltTime = 0

const cardTiltStyle = computed(() => {
  const rx = tiltX.value.toFixed(2)
  const ry = tiltY.value.toFixed(2)
  const sx = (-tiltY.value * 2.8).toFixed(1)
  const sy = (24 + tiltX.value * 2.1).toFixed(1)
  return {
    transform: `rotateX(${rx}deg) rotateY(${ry}deg)`,
    '--glare-x': `${glareX.value.toFixed(1)}%`,
    '--glare-y': `${glareY.value.toFixed(1)}%`,
    '--glare-opacity': glareOpacity.value.toFixed(3),
    '--card-shadow-x': `${sx}px`,
    '--card-shadow-y': `${sy}px`,
  }
})

function stepTilt(now: number) {
  const dt = lastTiltTime ? Math.min(Math.max((now - lastTiltTime) / 16.6667, 0.25), 2) : 1
  lastTiltTime = now
  // 二阶欠阻尼弹簧：幅度更舒展、摆动更慢、离开时带极轻余韵回正
  const stiffness = 0.045
  const damping = Math.pow(0.86, dt)
  velTiltX = (velTiltX + (targetTiltX - tiltX.value) * stiffness * dt) * damping
  velTiltY = (velTiltY + (targetTiltY - tiltY.value) * stiffness * dt) * damping
  tiltX.value += velTiltX * dt
  tiltY.value += velTiltY * dt
  const glareLerp = 1 - Math.pow(0.9, dt)
  glareX.value += (targetGlareX - glareX.value) * glareLerp
  glareY.value += (targetGlareY - glareY.value) * glareLerp
  glareOpacity.value += (targetGlareOpacity - glareOpacity.value) * glareLerp
  const settled =
    Math.abs(targetTiltX - tiltX.value) < 0.015 &&
    Math.abs(targetTiltY - tiltY.value) < 0.015 &&
    Math.abs(velTiltX) < 0.01 &&
    Math.abs(velTiltY) < 0.01 &&
    Math.abs(targetGlareOpacity - glareOpacity.value) < 0.005
  if (settled) {
    tiltX.value = targetTiltX
    tiltY.value = targetTiltY
    velTiltX = 0
    velTiltY = 0
    glareX.value = targetGlareX
    glareY.value = targetGlareY
    glareOpacity.value = targetGlareOpacity
    tiltRaf = 0
    lastTiltTime = 0
    return
  }
  tiltRaf = window.requestAnimationFrame(stepTilt)
}

function scheduleTilt() {
  if (!tiltRaf) {
    lastTiltTime = 0
    tiltRaf = window.requestAnimationFrame(stepTilt)
  }
}

function onCardPointerMove(event: PointerEvent) {
  if (event.pointerType !== 'mouse' || !cardShell.value) return
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const rect = cardShell.value.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  const nx = Math.max(-1, Math.min(1, ((event.clientX - rect.left) / rect.width) * 2 - 1))
  const ny = Math.max(-1, Math.min(1, ((event.clientY - rect.top) / rect.height) * 2 - 1))
  targetTiltY = nx * 8.5
  targetTiltX = -ny * 6.5
  targetGlareX = 50 + nx * 38
  targetGlareY = 26 + ny * 34
  targetGlareOpacity = 1
  scheduleTilt()
}

function resetCardTilt() {
  targetTiltX = 0
  targetTiltY = 0
  targetGlareX = 50
  targetGlareY = 20
  targetGlareOpacity = 0
  scheduleTilt()
}

function stopCardTiltImmediate() {
  if (tiltRaf) {
    window.cancelAnimationFrame(tiltRaf)
    tiltRaf = 0
  }
  lastTiltTime = 0
  targetTiltX = targetTiltY = tiltX.value = tiltY.value = 0
  velTiltX = velTiltY = 0
  targetGlareOpacity = glareOpacity.value = 0
}
const unread = ref(0)
const avatarUrl = ref('')
const displayName = ref('')
const fetchedStats = ref<AccountStats>()
const readingLevel = ref<number>()
const administrator = ref(false)
const accountStats = computed(() => props.stats ?? fetchedStats.value)
const accountUserId = ref(localStorage.getItem('userId') || '')
const followingPath = computed(() => ({ path: '/followers-following', query: { userId: accountUserId.value, tab: 'following' } }))
const followersPath = computed(() => ({ path: '/followers-following', query: { userId: accountUserId.value, tab: 'followers' } }))
let accountCloseTimer: ReturnType<typeof setTimeout> | undefined
let pointerInAccount = false
const accountRequests = latestRequest()
const permissionRequests = latestRequest()
function cancelAccountClose() { clearTimeout(accountCloseTimer); accountCloseTimer = undefined }
function loadAccountProfile() {
  if (!accountUserId.value || !signedIn.value) return
  const userId = accountUserId.value
  const run = accountRequests.begin()
  void request.get(`/user/space/${userId}`, { signal: run.signal }).then(({ data }) => {
    if (!run.isCurrent() || localStorage.getItem('userId') !== userId || !signedIn.value) return
    if (typeof data.avatar === 'string' || data.avatar === null) {
      localStorage.setItem('avatar', data.avatar ?? '')
      avatarUrl.value = props.avatar || data.avatar || ''
    }
    if (typeof data.nickName === 'string' && data.nickName) {
      localStorage.setItem('nickName', data.nickName)
      displayName.value = props.nickname || data.nickName
    }
    fetchedStats.value = { followingCount: Number(data.followingCount) || 0, followerCount: Number(data.followerCount) || 0, articleCount: Number(data.articleCount) || 0 }
    const level = data.readingProgress?.level
    if (Number.isInteger(level) && level >= 0) readingLevel.value = level
  }).catch(() => { /* Keep the cached profile and retry on focus or when the menu opens. */ })
}
function loadAccountPermissions() {
  if (!accountUserId.value || !signedIn.value) return
  const userId = accountUserId.value
  const run = permissionRequests.begin()
  const isCurrent = () => run.isCurrent() && accountUserId.value === userId
  void request.get<{ permissions: string[] }>('/admin/me', { signal: run.signal }).then(({ data }) => {
    if (isCurrent()) administrator.value = (data?.permissions?.length ?? 0) > 0
  }).catch(() => {
    if (isCurrent()) administrator.value = false
  })
}
function openAccount() {
  cancelAccountClose()
  if (accountOpen.value) return
  accountOpen.value = true
  mobileOpen.value = false
  loadAccountProfile()
  loadAccountPermissions()
}
function enterAccount(event: PointerEvent) {
  if (event.pointerType !== 'mouse') return
  pointerInAccount = true
  cancelAccountClose()
}
function hoverAvatar(event: PointerEvent) {
  if (event.pointerType === 'mouse' && window.matchMedia('(hover: hover)').matches) openAccount()
}
function leaveAccount(event: PointerEvent) {
  if (event.pointerType !== 'mouse') return
  pointerInAccount = false; cancelAccountClose(); accountCloseTimer = setTimeout(() => { if (!root.value?.querySelector('.app-nav-account')?.matches(':hover')) accountOpen.value = false }, 240)
}
function toggleAccount(event: MouseEvent) {
  if (pressedPointer === 'touch') {
    if (pressedOpen) closeMenus(); else openAccount()
    pressedPointer = ''
    return
  }
  // 鼠标进入时已经展开，点击不应立刻把悬停面板关掉。
  if (event.detail > 0 && pointerInAccount && window.matchMedia('(hover: hover)').matches) { openAccount(); return }
  if (accountOpen.value) closeMenus(); else openAccount()
}
let pressedPointer = '', pressedOpen = false
function beginAvatarPress(event: PointerEvent) {
  pressedPointer = event.pointerType; pressedOpen = accountOpen.value
  if (event.pointerType === 'touch') { pointerInAccount = false; event.preventDefault() }
}
function leaveAccountFocus(event: FocusEvent) {
  if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null) && !pointerInAccount) { cancelAccountClose(); accountOpen.value = false }
}
const links = [
  { path: '/create-article', label: '创作', icon: EditPen, decoration: 'compose', fallback: 'article' },
  { path: '/draft-box', label: '草稿', icon: Document, decoration: 'draft' },
  { path: '/chat', label: '消息', icon: ChatDotRound, decoration: 'message' },
  { path: '/notifications', label: '通知', icon: Bell, decoration: 'bell', fallback: 'notice' },
  { path: '/user-space', label: '空间', icon: User, decoration: 'space' },
  { path: '/ai-chat', label: 'AI', icon: Cpu, decoration: 'assistant' },
]
const currentPath = computed(() =>
  route.path.startsWith('/user-space')
    ? '/user-space'
    : route.path === '/edit-article'
      ? '/create-article'
      : route.path.startsWith('/submit-video')
        ? '/submit-video'
        : route.path,
)
const currentLabel = computed(() =>
  currentPath.value === '/submit-video'
    ? '投稿视频'
    : links.find(item => item.path === currentPath.value)?.label || '导航',
)
const requestUnread = ref(0)
let stopChatRealtime: (() => void) | undefined
let summaryTimer: ReturnType<typeof setTimeout> | undefined
let summaryRequest: AbortController | undefined
let summaryDirty = false
const seenReadCursors = new Map<string, bigint>()

function scheduleMessageSummary() {
  if (!signedIn.value || !accountUserId.value) return
  summaryDirty = true
  if (summaryRequest || summaryTimer !== undefined) return
  summaryTimer = setTimeout(() => {
    summaryTimer = undefined
    void syncMessageSummary()
  }, 60)
}

async function syncMessageSummary() {
  if (!summaryDirty || !signedIn.value) return
  summaryDirty = false
  const owner = accountUserId.value
  const run = new AbortController()
  summaryRequest = run
  try {
    const { data } = await request.get<{ messageUnread: number; requestUnseen: number }>('/social/summary', { signal: run.signal })
    if (summaryRequest !== run || owner !== localStorage.getItem('userId')) return
    unread.value = Number(data.messageUnread) || 0
    requestUnread.value = Number(data.requestUnseen) || 0
  } catch { /* Refresh on the next event or focus. */ }
  finally {
    if (summaryRequest === run) {
      summaryRequest = undefined
      if (summaryDirty) scheduleMessageSummary()
    }
  }
}

function resetMessageSummary() {
  clearTimeout(summaryTimer)
  summaryTimer = undefined
  summaryRequest?.abort()
  summaryRequest = undefined
  summaryDirty = false
  seenReadCursors.clear()
}

function readConfirmed(event: { conversationId?: string; lastReadMessageId?: string }) {
  const { conversationId, lastReadMessageId } = event
  if (conversationId && typeof lastReadMessageId === 'string' && /^\d+$/.test(lastReadMessageId)) {
    const cursor = BigInt(lastReadMessageId)
    if (cursor <= (seenReadCursors.get(conversationId) ?? -1n)) return
    seenReadCursors.set(conversationId, cursor)
  }
  scheduleMessageSummary()
}

function chatEvent(data: any) {
  if (data.type === 'notification_update') receiveNotification(data.comment, data.video)
  if (data.type === 'connected') scheduleNotificationRefresh()
  if (data.type === 'social_update') eventBus.emit('social:updated')
  if (data.type === 'unread_update') readConfirmed(data)
  else if (['connected', 'message', 'social_update', 'recall'].includes(data.type)) scheduleMessageSummary()
}
function badge(path: string) { return path === '/chat' ? (props.unreadMessages ?? unread.value)+requestUnread.value : path === '/notifications' ? notifyUnreadCount.value : path === '/ai-chat' ? aiRunCount.value : 0 }
function closeMenus() { cancelAccountClose(); clearTimeout(createCloseTimer); stopCardTiltImmediate(); mobileOpen.value = false; accountOpen.value = false; createMenuOpen.value = false }
function clickOutside(event: PointerEvent) { if (!root.value?.contains(event.target as Node)) closeMenus() }
async function syncAccount() {
  session.refresh()
  const uid = session.userId
  if (accountUserId.value !== uid || !session.signedIn) {
    accountRequests.cancel()
    permissionRequests.cancel()
    resetMessageSummary()
    resetNotifyState()
    stopChatRealtime?.()
    stopChatRealtime = undefined
    unread.value = 0
    requestUnread.value = 0
    fetchedStats.value = undefined
    readingLevel.value = undefined
    administrator.value = false
  }
  accountUserId.value = uid
  displayName.value = props.nickname || localStorage.getItem('nickName') || ''
  avatarUrl.value = props.avatar || localStorage.getItem('avatar') || ''
  if (!session.signedIn || !signedIn.value) return
  loadAccountProfile()
  if (accountOpen.value) loadAccountPermissions()
  if(!stopChatRealtime)stopChatRealtime=subscribeChatEvents(chatEvent)
  scheduleMessageSummary()
  await fetchNotifyUnreadCount()
}
function refreshOnFocus() {
  loadAccountProfile()
  scheduleMessageSummary()
}
function login() { emit('login'); if (props.authenticated === undefined) router.push({path:'/',query:{login:'true',redirect:route.fullPath}}) }
function register() { emit('register'); if (props.authenticated === undefined) router.push({path:'/',query:{register:'true',redirect:route.fullPath}}) }
async function signOut() {
  closeMenus()
  if (route.path !== '/') {
    const failure = await router.push('/')
    if (failure) return
  }
  const revocation = signOutSession()
  session.refresh()
  resetNotifyState()
  emit('logout')
  try { await revocation } catch { ElMessage.warning('本地已退出，服务端注销失败，请联网后再次退出') }
}
// Route changes keep the same navigation instance and notification subscription.
watch(() => route.path, closeMenus)
watch(() => [props.authenticated, props.avatar, props.nickname], syncAccount)
onMounted(() => {
  void syncAccount()
  document.addEventListener('pointerdown', clickOutside)
  eventBus.on(EVENT_AUTH_CHANGED, syncAccount)
  eventBus.on(EVENT_AUTH_EXPIRED, syncAccount)
  eventBus.on('chat:read-confirmed', readConfirmed)
  window.addEventListener('focus', refreshOnFocus)
})
onUnmounted(() => {
  accountRequests.cancel()
  permissionRequests.cancel()
  resetMessageSummary()
  cancelAccountClose()
  clearTimeout(createCloseTimer)
  stopCardTiltImmediate()
  document.removeEventListener('pointerdown', clickOutside)
  eventBus.off(EVENT_AUTH_CHANGED, syncAccount)
  eventBus.off(EVENT_AUTH_EXPIRED, syncAccount)
  eventBus.off('chat:read-confirmed', readConfirmed)
  window.removeEventListener('focus', refreshOnFocus)
  stopChatRealtime?.()
})
</script>

<style>
#app .app-navigation { position: relative; display: flex; align-items: center; gap: 18px; flex-shrink: 0; }
#app .app-navigation > .nav-btn { min-height: 40px; padding: 9px 18px; font: inherit; font-size: 14px; cursor: pointer; }
#app .app-nav-links { display: flex; align-items: center; gap: 6px; }
#app .app-nav-create-wrap { position: relative; }
#app .app-create-menu {
  position: absolute;
  top: calc(100% + 10px);
  left: 50%;
  transform: translateX(-50%);
  z-index: 40;
  width: 224px;
  padding: 6px;
  border: 1px solid var(--ej-line);
  border-radius: 10px;
  background: var(--ej-surface);
  box-shadow: var(--ej-shadow-lift);
  display: grid;
  gap: 2px;
}
#app .app-create-menu::before { content: ''; position: absolute; inset: -12px 0 auto; height: 12px; }
#app .app-create-option {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  border-radius: 10px;
  color: var(--ej-ink);
  text-decoration: none;
  text-shadow: none;
  transition: background 150ms ease;
}
#app .app-create-option:hover { background: var(--ej-soft); }
#app .app-create-option svg { width: 18px; height: 18px; flex-shrink: 0; color: var(--ej-ink); }
#app .app-create-option strong { display: block; font-size: 13.5px; font-weight: 700; line-height: 1.25; }
#app .app-create-option small { display: block; font-size: 11px; color: var(--ej-muted); margin-top: 2px; line-height: 1.3; }
#app .app-create-option.is-subtle { border-top: 1px solid var(--ej-hairline); margin-top: 2px; padding-top: 10px; border-radius: 0 0 10px 10px; }
#app .app-mobile-create-row { display: none; }
#app .app-nav-link { display: flex; flex-direction: column; align-items: center; gap: 2px; min-width: 48px; padding: 4px 8px; color: var(--ej-body); text-decoration: none; border: 0; border-radius: 8px; font-size: 11px; line-height: 1.3; transition: background 150ms ease, color 150ms ease; }
#app .app-nav-link:hover { background: var(--ej-soft); color: var(--ej-ink); transform: none; }
#app .app-nav-link.is-current { background: var(--ej-accent-soft); border-color: transparent; color: var(--ej-accent); }
#app .app-account-items { --space-icon-size: 20px; }
#app .app-nav-icon {
  --space-icon-size: 28px;
  position: relative;
  display: grid;
  place-items: center;
  width: var(--space-icon-size);
  height: var(--space-icon-size);
}
#app .app-navigation svg { width: 20px; height: 20px; }
#app .app-nav-badge { position: absolute; top: -4px; left: calc(100% - 8px); min-width: 15px; padding: 1px 4px; border: 0; border-radius: 99px; background: var(--studio-coral); font-size: 9px; line-height: 12px; text-align: center; color: #ffffff; }
#app .app-nav-account { position: relative; }
#app .app-nav-avatar { position: relative; z-index: 2; width: 36px; height: 36px; display: grid; place-items: center; padding: 0; border: 0; border-radius: 50%; background: transparent; color: var(--ej-ink); cursor: pointer; }
/* 按钮及外层命中区域不动，只缩放没有指针事件的头像视觉层。 */
#app .app-nav-avatar-visual { position: absolute; inset: 0; width: 100%; height: 100%; box-sizing: border-box; border: 1.5px solid var(--ej-line); border-radius: 50%; background: var(--ej-surface); pointer-events: none; transition: transform 300ms cubic-bezier(.4,0,.2,1), box-shadow 220ms, border-color 220ms; }
#app .app-nav-account.is-open .app-nav-avatar-visual { transform: scale(2); border: 1.5px solid #ffffff; box-shadow: 0 6px 18px rgba(32, 24, 68, 0.28), 0 1px 4px rgba(0, 0, 0, 0.16); }
#app .app-account-menu { position: absolute; z-index: 1; left: calc(50% - 144px); top: 24px; padding-top: 26px; width: min(288px, calc(100vw - 32px)); perspective: 760px; perspective-origin: 50% 0%; }
#app .app-account-card-shell { position: relative; transform-origin: 50% -6px; perspective: 760px; perspective-origin: 50% 0%; will-change: transform, opacity; }
#app .app-account-tilt { position: relative; transform-origin: 50% 4%; will-change: transform; }
/* 立体编织挂绳：从头像底部垂下，穿入卡片顶部镂空挂孔，营造真实悬挂立体感 */
#app .app-account-strap {
  position: absolute;
  top: -12px;
  left: 50%;
  transform: translateX(-50%);
  transform-origin: top center;
  z-index: 4;
  width: 22px;
  height: 31px;
  border-radius: 0 0 5px 5px;
  pointer-events: none;
  background:
    linear-gradient(90deg, rgba(64, 52, 124, 0.24) 0%, rgba(255, 255, 255, 0.34) 30%, rgba(255, 255, 255, 0.08) 68%, rgba(58, 46, 112, 0.26) 100%),
    repeating-linear-gradient(45deg, rgba(255, 255, 255, 0.24) 0 2px, transparent 2px 5px),
    repeating-linear-gradient(-45deg, rgba(94, 78, 168, 0.18) 0 2px, transparent 2px 5px),
    linear-gradient(180deg, #b6aaf7 0%, #d3c9ff 52%, #b0a2f0 100%);
  box-shadow:
    inset 0 -2px 3px rgba(56, 42, 110, 0.36),
    inset 1px 0 0 rgba(255, 255, 255, 0.35),
    0 3px 6px rgba(30, 22, 68, 0.32);
}
#app .app-account-card {
  position: relative;
  border: 1.5px solid rgba(176, 162, 236, 0.8);
  border-radius: 18px;
  background: linear-gradient(180deg, #fffcf7 0%, #fff9f2 100%);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.9),
    var(--card-shadow-x, 0px) var(--card-shadow-y, 24px) 48px -12px rgba(28, 22, 58, 0.3),
    0 10px 22px -6px rgba(28, 22, 58, 0.16),
    0 2px 5px rgba(28, 22, 58, 0.08);
  max-height: calc(100dvh - 108px);
  overflow-y: auto;
  overflow-x: hidden;
}
/* 随鼠标 3D 倾斜柔和滑动的丝绸高光层 */
#app .app-account-sheen {
  position: absolute;
  inset: 0;
  z-index: 3;
  border-radius: inherit;
  pointer-events: none;
  opacity: var(--glare-opacity, 0);
  background: radial-gradient(
    240px circle at var(--glare-x, 50%) var(--glare-y, 20%),
    rgba(255, 255, 255, 0.32) 0%,
    rgba(255, 255, 255, 0.08) 42%,
    transparent 74%
  );
}
/* 顶部暮色湖畔猫咪插画头图 + 立体凹陷挂孔 */
#app .app-account-scene {
  position: relative;
  width: 100%;
  height: 98px;
  overflow: hidden;
  pointer-events: none;
  user-select: none;
}
#app .app-account-scene-img {
  position: absolute;
  inset: -2px;
  width: calc(100% + 4px);
  height: calc(100% + 4px);
  object-fit: cover;
  object-position: center 45%;
  display: block;
}
#app .app-account-slot {
  position: absolute;
  top: 10px;
  left: 50%;
  transform: translateX(-50%);
  width: 44px;
  height: 11px;
  border-radius: 999px;
  background: rgba(30, 24, 62, 0.44);
  box-shadow:
    inset 0 2px 4px rgba(10, 8, 26, 0.62),
    0 1px 0 rgba(255, 255, 255, 0.48);
}
#app .app-account-body { position: relative; z-index: 1; padding: 0 10px 8px; margin-top: -6px; }
#app .app-account-identity { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 2px 10px 10px; }
#app .app-account-name { min-width: 0; color: #1b1924; font-size: 19px; font-weight: 750; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
#app .app-account-level { flex-shrink: 0; padding: 2px 8px; border: 0; border-radius: 99px; background: var(--ej-accent-soft); color: var(--ej-accent); font-size: 11px; font-weight: 600; line-height: 1.25; }
#app .app-account-menu :is(a, button) { display: flex; align-items: center; gap: 11px; width: 100%; padding: 9px 12px; font: inherit; font-size: 14px; text-decoration: none; color: #1d1b26; border: 0; border-radius: 10px; background: transparent; text-align: left; cursor: pointer; transition: background 160ms ease, color 160ms ease; }
#app .app-account-menu :is(a, button):hover { background: rgba(166, 150, 232, 0.14); }
#app .app-account-identity .app-account-name { display: block; width: auto; padding: 0; border-radius: 0; font-size: 19px; font-weight: 750; line-height: 1.35; text-align: center; }
#app .app-account-identity .app-account-name:hover { background: transparent; text-decoration: underline; text-underline-offset: 4px; }
#app .app-account-stats { display: grid; grid-template-columns: repeat(3, 1fr); padding: 4px 4px 12px; margin-inline: 6px; border-bottom: 1px solid rgba(28, 24, 48, 0.09); }
#app .app-account-stats a { position: relative; flex-direction: column; gap: 3px; justify-content: center; padding: 6px 4px; border-radius: 10px; }
#app .app-account-stats a:not(:last-child)::after { content: ''; position: absolute; right: 0; top: 22%; bottom: 22%; width: 1px; background: rgba(28, 24, 48, 0.1); pointer-events: none; }
#app .app-account-stats strong { font-size: 20px; font-weight: 750; color: #181622; line-height: 1.2; }
#app .app-account-stats span { font-size: 11.5px; color: #7a7686; }
#app .app-account-items { padding: 8px 2px 6px; display: grid; gap: 2px; }
#app .app-account-items a { color: #22202c; font-weight: 500; }
#app .app-account-items a svg { width: 18px; height: 18px; flex-shrink: 0; color: #363344; }
#app .app-account-item-label { flex: 1; min-width: 0; }
#app .app-account-items a .app-account-chevron { width: 14px; height: 14px; color: #9c97aa; transition: transform 160ms ease, color 160ms ease; }
#app .app-account-items a:hover .app-account-chevron { transform: translateX(2px); color: #5b4db8; }
#app .app-account-footer { margin: 4px 6px 2px; padding-top: 6px; border-top: 1px solid rgba(28, 24, 48, 0.09); }
#app .app-account-menu .app-account-logout { padding: 9px 10px; color: #b84a3c; font-weight: 500; }
#app .app-account-menu .app-account-logout svg { width: 18px; height: 18px; color: #b84a3c; }
#app .app-account-menu .app-account-logout:hover { background: rgba(194, 72, 56, 0.09); color: #a5382a; }

/* 夜间模式：星夜深墨书签卡片 + 紫罗兰微光细边 */
html.dark #app .app-nav-account.is-open .app-nav-avatar-visual { border-color: rgba(236, 232, 255, 0.9); box-shadow: 0 6px 20px rgba(0, 0, 0, 0.55); }
html.dark #app .app-account-strap {
  background:
    linear-gradient(90deg, rgba(24, 18, 56, 0.36) 0%, rgba(255, 255, 255, 0.24) 30%, rgba(255, 255, 255, 0.06) 68%, rgba(20, 14, 48, 0.42) 100%),
    repeating-linear-gradient(45deg, rgba(255, 255, 255, 0.16) 0 2px, transparent 2px 5px),
    repeating-linear-gradient(-45deg, rgba(64, 50, 130, 0.26) 0 2px, transparent 2px 5px),
    linear-gradient(180deg, #8b7cd6 0%, #aa9bf0 52%, #7f6fc9 100%);
}
html.dark #app .app-account-card {
  border-color: rgba(182, 168, 245, 0.4);
  background: linear-gradient(180deg, #21202c 0%, #191822 100%);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.12),
    var(--card-shadow-x, 0px) var(--card-shadow-y, 26px) 52px -10px rgba(0, 0, 0, 0.68),
    0 10px 24px -6px rgba(0, 0, 0, 0.48);
}
html.dark #app .app-account-sheen {
  background: radial-gradient(
    240px circle at var(--glare-x, 50%) var(--glare-y, 20%),
    rgba(218, 206, 255, 0.16) 0%,
    rgba(218, 206, 255, 0.04) 44%,
    transparent 74%
  );
}
html.dark #app .app-account-scene-img { filter: brightness(0.86) saturate(1.06); }
html.dark #app .app-account-slot { background: rgba(10, 8, 22, 0.65); box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.8), 0 1px 0 rgba(255, 255, 255, 0.22); }
html.dark #app .app-account-name,
html.dark #app .app-account-stats strong { color: #f3f1f9; }
html.dark #app .app-account-stats { border-bottom-color: rgba(255, 255, 255, 0.09); }
html.dark #app .app-account-stats a:not(:last-child)::after { background: rgba(255, 255, 255, 0.1); }
html.dark #app .app-account-stats span { color: #9c98ad; }
html.dark #app .app-account-menu :is(a, button) { color: #ebe8f5; }
html.dark #app .app-account-menu :is(a, button):hover { background: rgba(190, 176, 255, 0.12); }
html.dark #app .app-account-items a svg { color: #c7c1dc; }
html.dark #app .app-account-items a .app-account-chevron { color: #7e7994; }
html.dark #app .app-account-items a:hover .app-account-chevron { color: #c6b7ff; }
html.dark #app .app-account-footer { border-top-color: rgba(255, 255, 255, 0.09); }
html.dark #app .app-account-menu .app-account-logout,
html.dark #app .app-account-menu .app-account-logout svg { color: #f08a7c; }
html.dark #app .app-account-menu .app-account-logout:hover { background: rgba(240, 138, 124, 0.12); color: #ffa699; }

/* 真实 3D 挂孔阻尼单摆动效：更大摆幅、更慢周期，每段正弦缓动在波峰自然降速为零再回摆 */
@keyframes bookmark-fade {
  0%   { opacity: 0; }
  100% { opacity: 1; }
}
@keyframes bookmark-3d-unfold {
  0% {
    transform: translateY(-18px) rotateX(-46deg) scale(0.93);
    animation-timing-function: cubic-bezier(0.22, 0.61, 0.36, 1);
  }
  27% {
    transform: translateY(2px) rotateX(14.5deg) scale(1);
    animation-timing-function: cubic-bezier(0.45, 0.05, 0.55, 0.95);
  }
  53% {
    transform: translateY(-0.5px) rotateX(-7.2deg) scale(1);
    animation-timing-function: cubic-bezier(0.45, 0.05, 0.55, 0.95);
  }
  75% {
    transform: translateY(0.5px) rotateX(3.1deg) scale(1);
    animation-timing-function: cubic-bezier(0.45, 0.05, 0.55, 0.95);
  }
  90% {
    transform: translateY(0) rotateX(-1deg) scale(1);
    animation-timing-function: cubic-bezier(0.45, 0.05, 0.55, 0.95);
  }
  100% {
    transform: translateY(0) rotateX(0deg) scale(1);
  }
}
@keyframes bookmark-strap-unfurl {
  0%   { opacity: 0; transform: translateX(-50%) scaleY(0.25); }
  100% { opacity: 1; transform: translateX(-50%) scaleY(1); }
}
#app .app-account-enter-active .app-account-card-shell {
  animation:
    bookmark-fade 210ms ease-out both,
    bookmark-3d-unfold 1280ms both;
}
#app .app-account-enter-active .app-account-strap { animation: bookmark-strap-unfurl 380ms cubic-bezier(0.22, 1, 0.36, 1) both; }
#app .app-account-leave-active .app-account-card-shell { transition: opacity 220ms ease-in, transform 240ms cubic-bezier(0.4, 0, 0.2, 1); }
#app .app-account-leave-to .app-account-card-shell { opacity: 0; transform: translateY(-10px) rotateX(-20deg) scale(0.95); }
#app .app-account-leave-active { pointer-events: none; }
@media (prefers-reduced-motion: reduce) {
  #app .app-account-enter-active .app-account-card-shell,
  #app .app-account-enter-active .app-account-strap { animation: none; }
  #app .app-account-leave-active .app-account-card-shell { transition: none; }
}
#app .app-nav-toggle { display: none; }
#app .app-navigation :is(a,button):focus-visible { outline: 2px solid var(--ej-ink); outline-offset: 3px; }
@media(max-width: 1100px) {
  #app .app-navigation { gap: 10px; }
  #app .app-nav-account { position: static; }
  #app .app-account-menu { left: auto; right: 0; top: calc(100% + 6px); padding-top: 10px; }
  #app .app-account-menu::before { content: ''; position: absolute; inset: -10px 0 auto; height: 14px; }
  #app .app-account-scene { height: 84px; }
  #app .app-account-strap { top: 0; height: 17px; border-radius: 2px 2px 5px 5px; }
  #app .app-account-card { max-height: calc(100dvh - 88px); }
  #app .app-account-menu :is(a, button) { padding: 8px 11px; font-size: 13.5px; }
  #app .app-nav-account.is-open .app-nav-avatar-visual { transform: scale(1.25); }
  #app .app-nav-toggle { display: flex; align-items: center; gap: 8px; padding: 7px 12px; border: 1px solid var(--ej-line); border-radius: 6px; background: var(--ej-surface); color: var(--ej-ink); font: inherit; font-size: 12px; cursor: pointer; }
  #app .app-nav-links { display: none; }
  #app .app-nav-links.is-open { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 8px; position: absolute; right: 0; top: calc(100% + 12px); width: min(330px,calc(100vw - 32px)); padding: 12px; border: 1px solid var(--ej-line); border-radius: 12px; background: var(--ej-surface); box-shadow: var(--ej-shadow-lift); }
  #app .app-create-menu { display: none; }
  #app .app-mobile-create-row { grid-column: 1 / -1; display: grid; grid-template-columns: 1fr 1fr; gap: 8px; padding-top: 8px; border-top: 1px solid var(--ej-hairline); }
  #app .app-mobile-create-link { display: inline-flex; align-items: center; justify-content: center; gap: 6px; padding: 8px 10px; border-radius: 10px; border: 1px solid var(--ej-line); background: var(--ej-canvas); color: var(--ej-ink); font-size: 12px; font-weight: 600; text-decoration: none; }
  #app .app-mobile-create-link svg { width: 15px; height: 15px; }
  #app .app-nav-link { padding: 10px 12px; font-size: 12px; }
}
@media(prefers-reduced-motion: reduce) {
  #app .app-nav-avatar-visual,
  #app .app-account-enter-active .app-account-card-shell,
  #app .app-account-enter-active .app-account-strap,
  #app .app-account-leave-active .app-account-card-shell { animation: none; transition: none; }
}
</style>

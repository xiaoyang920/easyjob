<template>
  <div class="connector-shell">
    <main class="connector-page">
      <RouterLink to="/ai-chat" class="back-link">
        <svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16" fill="none">
          <path d="M10 3.5L5.5 8L10 12.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
        <span>智能助手</span>
      </RouterLink>

      <header class="connector-header">
        <div class="header-copy">
          <h1>AI 连接器</h1>
          <p class="connector-subtitle">连接外部工具与技能，让智能助手在对话中按需协作。</p>
        </div>
        <div class="header-actions">
          <RouterLink to="/growth-shop?tab=plugins" class="toolbar-button">硬币商城</RouterLink>
          <button type="button" class="toolbar-button" :disabled="busy" @click="run(load)">刷新</button>
          <button v-if="section === 'skills'" type="button" class="toolbar-button primary" :disabled="busy"
            @click="showSkillUpload = true">＋ 上传技能</button>
          <button v-else type="button" class="toolbar-button primary" :disabled="busy" @click="submissions?.open()">＋ 添加连接器</button>
        </div>
      </header>

      <p v-if="error && !showFeishu" role="alert" class="feedback error">{{ error }}</p>
      <p v-if="notice" role="status" class="feedback notice">{{ notice }}</p>

      <div class="connector-layout">
        <aside class="connector-sidebar">
          <nav aria-label="连接器管理" class="connector-nav">
            <span aria-hidden="true" class="nav-heading">自定义</span>
            <button
              v-for="item in sections"
              :key="item.id"
              type="button"
              class="nav-item"
              :aria-pressed="section === item.id"
              @click="section = item.id"
            >
              <svg v-if="item.id === 'directory'" aria-hidden="true" class="nav-icon" width="16" height="16" viewBox="0 0 18 18" fill="none">
                <rect x="2.5" y="2.5" width="5.2" height="5.2" rx="1.4" stroke="currentColor" stroke-width="1.5" />
                <rect x="10.3" y="2.5" width="5.2" height="5.2" rx="1.4" stroke="currentColor" stroke-width="1.5" />
                <rect x="2.5" y="10.3" width="5.2" height="5.2" rx="1.4" stroke="currentColor" stroke-width="1.5" />
                <rect x="10.3" y="10.3" width="5.2" height="5.2" rx="1.4" stroke="currentColor" stroke-width="1.5" />
              </svg>
              <svg v-else-if="item.id === 'installed'" aria-hidden="true" class="nav-icon" width="16" height="16" viewBox="0 0 18 18" fill="none">
                <path d="M7.5 3.5V6.5M10.5 3.5V6.5M5 6.5H13V9.3C13 11.5 11.2 13.3 9 13.3C6.8 13.3 5 11.5 5 9.3V6.5ZM9 13.3V15.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
              </svg>
              <svg v-else aria-hidden="true" class="nav-icon" width="16" height="16" viewBox="0 0 18 18" fill="none">
                <path d="M9 2.6L10.6 6.8L14.8 8.4L10.6 10L9 14.2L7.4 10L3.2 8.4L7.4 6.8L9 2.6Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" />
              </svg>
              <span>{{ item.label }}</span>
            </button>

            <div class="nav-divider" aria-hidden="true"></div>
            <span aria-hidden="true" class="nav-heading">已连接</span>
            <template v-if="plugins.length">
              <button
                v-for="plugin in plugins"
                v-show="section !== 'installed'"
                :key="plugin.id"
                type="button"
                class="nav-installed"
                @click="section = 'installed'"
              >
                <span aria-hidden="true" class="status-dot" :class="pluginStatusClass(plugin)"></span>
                <span class="nav-installed-name">{{ plugin.name }}</span>
              </button>
              <p v-if="section === 'installed'" aria-hidden="true" class="nav-empty">共 {{ plugins.length }} 个已添加连接器</p>
            </template>
            <p v-else aria-hidden="true" class="nav-empty">暂未安装连接器</p>
          </nav>
        </aside>

        <div class="connector-right">
          <div class="connector-main">
            <ContentState v-if="loading" kind="loading" title="正在加载连接器…" />
            <template v-else-if="section === 'directory'">
              <div class="directory-toolbar">
                <div v-if="categories.length > 1" class="category-pills" role="group" aria-label="按分类筛选">
                  <button
                    type="button"
                    class="category-pill"
                    :class="{ active: activeCategory === 'all' }"
                    @click="activeCategory = 'all'"
                  >全部</button>
                  <button
                    v-for="cat in categories"
                    :key="cat"
                    type="button"
                    class="category-pill"
                    :class="{ active: activeCategory === cat }"
                    @click="activeCategory = cat"
                  >{{ cat }}</button>
                </div>
                <label class="search">
                  <span class="sr-only">搜索连接器</span>
                  <svg aria-hidden="true" class="search-icon" width="15" height="15" viewBox="0 0 18 18" fill="none">
                    <circle cx="8" cy="8" r="5.2" stroke="currentColor" stroke-width="1.6" />
                    <path d="M12.1 12.1L15.4 15.4" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
                  </svg>
                  <input v-model.trim="search" type="search" placeholder="搜索连接器">
                </label>
              </div>

              <section v-for="group in groups" :key="group.category" class="directory-group">
                <div class="group-heading">
                  <h2>{{ group.category }}</h2>
                  <span aria-hidden="true" class="group-count">{{ group.items.length }}</span>
                </div>
                <div class="entry-grid">
                  <article v-for="item in group.items" :key="item.id" class="entry">
                    <div aria-hidden="true" class="entry-icon" :class="iconTone(item.id)">
                      <svg v-if="item.id === 'github'" width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M12 2C6.48 2 2 6.58 2 12.26c0 4.54 2.87 8.39 6.84 9.75.5.1.68-.22.68-.49 0-.24-.01-.88-.01-1.72-2.78.62-3.37-1.37-3.37-1.37-.45-1.18-1.11-1.5-1.11-1.5-.91-.64.07-.62.07-.62 1 .07 1.53 1.06 1.53 1.06.89 1.56 2.34 1.11 2.91.85.09-.66.35-1.11.63-1.37-2.22-.26-4.56-1.14-4.56-5.08 0-1.12.39-2.04 1.03-2.76-.1-.26-.45-1.3.1-2.72 0 0 .84-.27 2.75 1.05A9.3 9.3 0 0 1 12 6.84c.85 0 1.71.12 2.51.35 1.91-1.32 2.75-1.05 2.75-1.05.55 1.42.2 2.46.1 2.72.64.72 1.03 1.64 1.03 2.76 0 3.95-2.34 4.82-4.57 5.07.36.32.68.94.68 1.9 0 1.37-.01 2.48-.01 2.82 0 .27.18.6.69.49A10.22 10.22 0 0 0 22 12.26C22 6.58 17.52 2 12 2Z" />
                      </svg>
                      <svg v-else-if="item.id === 'qq_mail'" width="22" height="22" viewBox="0 0 24 24" fill="none">
                        <rect x="3" y="5" width="18" height="14" rx="2" stroke="currentColor" stroke-width="1.7" />
                        <path d="M4 7L12 13L20 7" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" />
                      </svg>
                      <svg v-else-if="item.id === 'feishu'" width="20" height="20" viewBox="0 0 24 24" fill="none">
                        <path d="M21 4L3 11L10 14L13 21L21 4ZM10 14L15 9" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
                      </svg>
                      <svg v-else-if="item.id === 'context7'" width="19" height="19" viewBox="0 0 24 24" fill="none">
                        <path d="M4 6.5L12 3L20 6.5L12 10L4 6.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
                        <path d="M4 12L12 15.5L20 12" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
                        <path d="M4 17.5L12 21L20 17.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
                      </svg>
                      <svg v-else-if="item.id === 'deepwiki'" width="19" height="19" viewBox="0 0 24 24" fill="none">
                        <path d="M4 5.5C4 4.7 4.7 4 5.5 4H10.5C11.3 4 12 4.7 12 5.5V19.5C12 18.7 11.3 18 10.5 18H5.5C4.7 18 4 17.3 4 16.5V5.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
                        <path d="M20 5.5C20 4.7 19.3 4 18.5 4H13.5C12.7 4 12 4.7 12 5.5V19.5C12 18.7 12.7 18 13.5 18H18.5C19.3 18 20 17.3 20 16.5V5.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
                      </svg>
                      <svg v-else width="18" height="18" viewBox="0 0 24 24" fill="none">
                        <path d="M9 3V8M15 3V8M6 8H18V11.5C18 14.8 15.3 17.5 12 17.5C8.7 17.5 6 14.8 6 11.5V8ZM12 17.5V21" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
                      </svg>
                    </div>
                    <div class="entry-copy">
                      <div class="entry-title-row">
                        <h3>{{ item.name }}</h3>
                        <span aria-hidden="true" class="auth-tag">{{ item.id === 'feishu' ? 'CLI' : authTag(item.authMode) }}</span>
                      </div>
                      <p>{{ item.description }}</p>
                    </div>
                    <button v-if="item.installed" class="toolbar-button installed-pill" type="button" @click="section = 'installed'">已添加</button>
                    <span v-else-if="item.reviewStatus === 'pending'" class="entry-status">待审核</span>
                    <button
                      v-else
                      class="entry-add"
                      type="button"
                      :aria-label="'选择 ' + item.name"
                      :disabled="busy || !item.available"
                      @click="addPreset(item)"
                    >{{ item.available ? '+' : '未配置' }}</button>
                  </article>
                </div>
              </section>
              <ContentState v-if="!groups.length" kind="empty" title="没有匹配的连接器" />
            </template>

            <template v-else-if="section === 'skills'">
              <div class="panel-heading">
                <h2>技能</h2>
                <p>启用后，智能助手会按需加载相关技能的工作步骤。</p>
              </div>
              <ContentState v-if="!skills.length" kind="empty" title="还没有可使用的技能" />
              <div v-else class="managed-list">
                <article v-for="skill in skills" :key="skill.id || skill.pluginId" class="managed-entry">
                  <div aria-hidden="true" class="entry-icon tone-skill">
                    <svg width="18" height="18" viewBox="0 0 18 18" fill="none">
                      <path d="M9 2.6L10.6 6.8L14.8 8.4L10.6 10L9 14.2L7.4 10L3.2 8.4L7.4 6.8L9 2.6Z" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" />
                    </svg>
                  </div>
                  <div class="entry-copy">
                    <div class="entry-title-row">
                      <h3>{{ skill.name }}</h3>
                      <span aria-hidden="true" class="auth-tag">{{ skill.enabled ? '已启用' : '已停用' }}</span>
                    </div>
                    <p>{{ skill.description }}</p>
                    <small>{{ skill.pluginName || (skill.public ? '公开技能' : '个人技能') }}</small>
                  </div>
                  <button
                    type="button"
                    class="toolbar-button"
                    :class="{ primary: !skill.enabled }"
                    :disabled="busy"
                    :aria-pressed="skill.enabled"
                    @click="toggleSkill(skill)"
                  >{{ skill.enabled ? '停用技能' : '启用技能' }}</button>
                </article>
              </div>
              <div v-if="skillSubmissions.length" class="panel-heading skill-submission-heading">
                <h2>我的技能提交</h2>
              </div>
              <div v-if="skillSubmissions.length" class="managed-list">
                <article v-for="item in skillSubmissions" :key="item.id" class="managed-entry">
                  <div class="entry-copy">
                    <div class="entry-title-row">
                      <h3>{{ item.name }}</h3>
                      <span class="auth-tag">{{ skillReviewStatus[item.status] }}</span>
                    </div>
                    <p>{{ item.marketplace ? '公开上架' : '仅自己使用' }}</p>
                    <small v-if="item.reviewNote">{{ item.reviewNote }}</small>
                  </div>
                </article>
              </div>
            </template>

            <template v-else>
              <div class="panel-heading">
                <h2>已安装</h2>
                <p>管理连接器的启停状态与个人账号凭据，随时可重新授权或解除连接。</p>
              </div>
              <ContentState v-if="!plugins.length" kind="empty" title="还没有添加连接器" />
              <div v-else class="managed-list">
                <article v-for="plugin in plugins" :key="plugin.id" class="managed-entry">
                  <div aria-hidden="true" class="entry-icon" :class="iconTone(plugin.id)">
                    <svg v-if="plugin.id === 'github'" width="20" height="20" viewBox="0 0 24 24" fill="currentColor">
                      <path d="M12 2C6.48 2 2 6.58 2 12.26c0 4.54 2.87 8.39 6.84 9.75.5.1.68-.22.68-.49 0-.24-.01-.88-.01-1.72-2.78.62-3.37-1.37-3.37-1.37-.45-1.18-1.11-1.5-1.11-1.5-.91-.64.07-.62.07-.62 1 .07 1.53 1.06 1.53 1.06.89 1.56 2.34 1.11 2.91.85.09-.66.35-1.11.63-1.37-2.22-.26-4.56-1.14-4.56-5.08 0-1.12.39-2.04 1.03-2.76-.1-.26-.45-1.3.1-2.72 0 0 .84-.27 2.75 1.05A9.3 9.3 0 0 1 12 6.84c.85 0 1.71.12 2.51.35 1.91-1.32 2.75-1.05 2.75-1.05.55 1.42.2 2.46.1 2.72.64.72 1.03 1.64 1.03 2.76 0 3.95-2.34 4.82-4.57 5.07.36.32.68.94.68 1.9 0 1.37-.01 2.48-.01 2.82 0 .27.18.6.69.49A10.22 10.22 0 0 0 22 12.26C22 6.58 17.52 2 12 2Z" />
                    </svg>
                    <svg v-else-if="plugin.id === 'qq_mail'" width="22" height="22" viewBox="0 0 24 24" fill="none">
                      <rect x="3" y="5" width="18" height="14" rx="2" stroke="currentColor" stroke-width="1.7" />
                      <path d="M4 7L12 13L20 7" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" />
                    </svg>
                    <svg v-else-if="plugin.id === 'feishu'" width="20" height="20" viewBox="0 0 24 24" fill="none">
                      <path d="M21 4L3 11L10 14L13 21L21 4ZM10 14L15 9" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" />
                    </svg>
                    <svg v-else-if="plugin.id === 'context7'" width="19" height="19" viewBox="0 0 24 24" fill="none">
                      <path d="M4 6.5L12 3L20 6.5L12 10L4 6.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
                      <path d="M4 12L12 15.5L20 12" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
                      <path d="M4 17.5L12 21L20 17.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
                    </svg>
                    <svg v-else-if="plugin.id === 'deepwiki'" width="19" height="19" viewBox="0 0 24 24" fill="none">
                      <path d="M4 5.5C4 4.7 4.7 4 5.5 4H10.5C11.3 4 12 4.7 12 5.5V19.5C12 18.7 11.3 18 10.5 18H5.5C4.7 18 4 17.3 4 16.5V5.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
                      <path d="M20 5.5C20 4.7 19.3 4 18.5 4H13.5C12.7 4 12 4.7 12 5.5V19.5C12 18.7 12.7 18 13.5 18H18.5C19.3 18 20 17.3 20 16.5V5.5Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" />
                    </svg>
                    <svg v-else width="18" height="18" viewBox="0 0 24 24" fill="none">
                      <path d="M9 3V8M15 3V8M6 8H18V11.5C18 14.8 15.3 17.5 12 17.5C8.7 17.5 6 14.8 6 11.5V8ZM12 17.5V21" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" />
                    </svg>
                  </div>
                  <div class="entry-copy">
                    <div class="entry-title-row">
                      <h3>{{ plugin.name }}</h3>
                      <span aria-hidden="true" class="status-dot" :class="pluginStatusClass(plugin)"></span>
                    </div>
                    <p>{{ plugin.description }}</p>
                    <small v-if="!plugin.available">站点尚未配置连接</small>
                    <small v-else-if="plugin.id === 'github'">{{ plugin.connected ? '已连接 GitHub' : '未连接 GitHub' }}</small>
                    <small v-else>{{ plugin.connected ? '已连接' : '未连接' }}{{ plugin.personal ? ' · 个人' : '' }}</small>
                  </div>
                  <div class="entry-actions">
                    <button v-if="plugin.id !== 'qq_mail' || plugin.connected" type="button" class="toolbar-button" :disabled="busy || !plugin.available"
                      @click="toggle(plugin)">{{ plugin.enabled ? '停用' : '启用' }}</button>
                    <button v-if="plugin.id === 'github' && plugin.enabled && plugin.available" type="button" class="toolbar-button primary"
                      :disabled="busy" @click="connectGithub">{{ plugin.connected ? '重新授权' : '连接 GitHub' }}</button>
                    <button v-else-if="plugin.id === 'feishu' && plugin.available" type="button" class="toolbar-button primary"
                      :disabled="busy" @click="showFeishu = true">{{ plugin.connected ? '重新授权' : '连接飞书' }}</button>
                    <button v-else-if="requiresToken(plugin)" type="button" class="toolbar-button primary"
                      :disabled="busy || !plugin.available" @click="connection = plugin">{{ plugin.connected ? '更新凭据' : '连接' }}</button>
                    <button v-if="plugin.connected && (plugin.id === 'github' || plugin.id === 'feishu' || requiresToken(plugin))" type="button" class="toolbar-button"
                      :disabled="busy" @click="disconnect(plugin)">解除连接</button>
                    <button v-if="plugin.personal" type="button" class="toolbar-button danger" :disabled="busy" @click="remove(plugin)">移除</button>
                  </div>
                </article>
              </div>
            </template>
          </div>

          <PluginSubmissionForm v-show="section !== 'skills'" ref="submissions" @submitted="refreshCatalog" />
        </div>
      </div>
    </main>

    <ConnectorSetup v-if="connection" :connection="connection" @dismiss="connection = undefined" @saved="onInstalled" />
    <SkillSubmission v-if="showSkillUpload" @dismiss="showSkillUpload = false" @submitted="onSkillSubmitted" />
    <ElDialog v-if="showFeishu" :model-value="true" title="连接飞书" width="min(540px, 94vw)"
      class="ej-dialog" append-to-body align-center @close="closeFeishu">
      <div class="feishu-setup">
        <p>使用自己的飞书账号登录并授权后，可以在对话里搜索和阅读你有权访问的文档与消息。</p>
        <ul v-if="!feishuSetup" aria-label="使用示例">
          <li>查找飞书里的项目周报，并整理成摘要。</li>
          <li>搜索聊天中提到「上线计划」的消息。</li>
        </ul>
        <p v-if="error" class="feedback error" role="alert">{{ error }}</p>
        <template v-if="feishuSetup">
          <p v-if="feishuSetup.stage === 'prepare'" role="status">正在准备飞书权限授权…</p>
          <template v-else-if="feishuSetup.authorizationUrl">
            <a class="toolbar-button primary" :href="feishuSetup.authorizationUrl" target="_blank" rel="noopener noreferrer">
              {{ feishuSetup.stage === 'register' ? '在飞书登录并确认' : '前往飞书确认权限' }}
            </a>
            <p v-if="feishuSetup.userCode">授权页要求输入时，请填写验证码 {{ feishuSetup.userCode }}。</p>
            <p role="status">在飞书操作完成后，本页会自动更新。</p>
          </template>
        </template>
        <button v-else class="toolbar-button primary" type="button" :disabled="busy"
          @click="connectFeishu">{{ busy ? '正在准备…' : '连接飞书账号' }}</button>
      </div>
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElDialog, ElMessageBox } from 'element-plus'
import request from '@/utils/request'
import ContentState from '@/components/ContentState.vue'
import ConnectorSetup from '@/components/ConnectorSetup.vue'
import PluginSubmissionForm from '@/components/PluginSubmissionForm.vue'
import SkillSubmission from '@/components/SkillSubmission.vue'

type Plugin = { id: string; name: string; description: string; available: boolean; enabled: boolean;
  connected: boolean; authMode?: 'none' | 'api_key' | 'bearer' | 'mail_code' | 'oauth2'; authHeader?: string | null; personal?: boolean }
type Preset = { id: string; name: string; description: string; category: string;
  authMode: 'none' | 'api_key' | 'bearer' | 'oauth2' | 'mail_code'; available: boolean; installed: boolean;
  endpoint?: string; reviewStatus?: 'pending' | 'approved' | 'rejected' | null }
type Skill = { id: string; pluginId?: string; pluginName?: string; name: string; description: string; enabled: boolean; public?: boolean }
type SkillProposal = { id: string; name: string; status: 'pending' | 'approved' | 'rejected'; reviewNote: string; marketplace?: object }

const router = useRouter()
const base = '/agent/plugins'
const sections = [{ id: 'directory', label: '插件目录' }, { id: 'installed', label: '已安装' }, { id: 'skills', label: '技能' }]
const initialTab = router.currentRoute.value.query.tab
const section = ref(initialTab === 'installed' || initialTab === 'skills' ? initialTab : 'directory')
const plugins = ref<Plugin[]>([])
const presets = ref<Preset[]>([])
const skills = ref<Skill[]>([])
const skillSubmissions = ref<SkillProposal[]>([])
const showSkillUpload = ref(false)
const showFeishu = ref(false)
type FeishuSetup = { setupId: string; stage: 'register' | 'prepare' | 'authorize'; authorizationUrl?: string
  userCode?: string; retryAfterMs: number }
type FeishuStatus = FeishuSetup | { stage: 'connected' } | { stage: 'failed'; message: string }
const feishuSetup = ref<FeishuSetup>()
let feishuPollTimer: number | undefined
let feishuFlow = 0
const skillReviewStatus = { pending: '待审核', approved: '审核通过', rejected: '已退回' }
const connection = ref<Plugin>()
const submissions = ref<InstanceType<typeof PluginSubmissionForm>>()
const search = ref('')
const activeCategory = ref('all')
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const notice = ref('')

const categories = computed(() => {
  const seen = new Set<string>()
  for (const item of presets.value) {
    if (item.category) seen.add(item.category)
  }
  return Array.from(seen)
})

const groups = computed(() => {
  const byCategory = new Map<string, Preset[]>()
  const term = search.value.toLowerCase()
  for (const item of presets.value) {
    if (!item.category) continue
    if (activeCategory.value !== 'all' && item.category !== activeCategory.value) continue
    if (term && ![item.name, item.description, item.category].some(value => value.toLowerCase().includes(term))) continue
    const items = byCategory.get(item.category) ?? []
    byCategory.set(item.category, [...items, item])
  }
  return Array.from(byCategory, ([category, items]) => ({ category, items }))
})

function iconTone(id: string) {
  if (id === 'github') return 'tone-github'
  if (id === 'qq_mail') return 'tone-mail'
  if (id === 'feishu') return 'tone-feishu'
  if (id === 'context7') return 'tone-context7'
  if (id === 'deepwiki') return 'tone-deepwiki'
  return 'tone-custom'
}

function authTag(mode: Preset['authMode']) {
  if (mode === 'oauth2') return 'OAuth'
  if (mode === 'mail_code') return '邮箱授权码'
  if (mode === 'bearer') return 'Token'
  if (mode === 'api_key') return 'API Key'
  return '公开'
}

function pluginStatusClass(plugin: Plugin) {
  if (!plugin.enabled || !plugin.available) return 'dot-muted'
  return plugin.connected ? 'dot-ready' : 'dot-pending'
}

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  notice.value = ''
  try { await action() }
  catch (cause) { error.value = cause instanceof Error ? cause.message : '连接器操作失败，请稍后重试' }
  finally { busy.value = false }
}

async function load() {
  const [installed, catalog, allSkills, proposals] = await Promise.all([
    request.get<Plugin[]>(base), request.get<Preset[]>(base + '/catalog'), request.get<Skill[]>(base + '/skills'),
    request.get<SkillProposal[]>(base + '/skill-submissions')
  ])
  plugins.value = installed.data
  presets.value = catalog.data
  skills.value = allSkills.data
  skillSubmissions.value = proposals.data
}

const refreshCatalog = () => run(async () => {
  presets.value = (await request.get<Preset[]>(base + '/catalog')).data
})

function requiresToken(plugin: Plugin) { return ['api_key', 'bearer', 'mail_code'].includes(plugin.authMode || '') }

async function startGithubOAuth() {
  const { data } = await request.post<{ authorizationUrl: string }>(base + '/github/oauth/start')
  const target = new URL(data.authorizationUrl)
  if (target.origin !== 'https://github.com' || target.pathname !== '/login/oauth/authorize' || target.username || target.password)
    throw new Error('GitHub 授权地址无效')
  window.location.assign(target.href)
}

const connectGithub = () => run(startGithubOAuth)

function closeFeishu() {
  feishuFlow += 1
  window.clearTimeout(feishuPollTimer)
  feishuSetup.value = undefined
  showFeishu.value = false
}

onBeforeUnmount(closeFeishu)

function showFeishuStep(step: FeishuSetup, flow: number) {
  if (step.authorizationUrl) {
    const target = new URL(step.authorizationUrl)
    const allowedHosts = ['https://open.feishu.cn', 'https://accounts.feishu.cn', 'https://www.feishu.cn']
    if (!allowedHosts.includes(target.origin) || target.username || target.password)
      throw new Error('飞书授权地址无效')
  }
  feishuSetup.value = step
  feishuPollTimer = window.setTimeout(() => void pollFeishu(step.setupId, flow), step.retryAfterMs)
}

async function pollFeishu(setupId: string, flow: number) {
  try {
    const { data } = await request.post<FeishuStatus>(base + '/feishu/oauth/status', { setup_id: setupId })
    if (flow !== feishuFlow) return
    if (data.stage === 'connected') {
      closeFeishu()
      await run(async () => { await load(); notice.value = '飞书已连接' })
    } else if (data.stage === 'failed') {
      feishuSetup.value = undefined
      error.value = data.message
    } else {
      showFeishuStep(data, flow)
    }
  } catch (cause) {
    if (flow !== feishuFlow) return
    feishuSetup.value = undefined
    error.value = cause instanceof Error ? cause.message : '飞书授权暂时无法查询，请重试'
  }
}

const connectFeishu = () => run(async () => {
  const flow = ++feishuFlow
  plugins.value = (await request.put<Plugin[]>(base + '/feishu', { enabled: true })).data
  if (flow !== feishuFlow) return
  const { data } = await request.post<FeishuSetup>(base + '/feishu/oauth/start')
  if (flow === feishuFlow) showFeishuStep(data, flow)
})
const toggle = (plugin: Plugin) => run(async () => {
  plugins.value = (await request.put<Plugin[]>(base + '/' + plugin.id, { enabled: !plugin.enabled })).data
})
const toggleSkill = (skill: Skill) => run(async () => {
  const url = skill.pluginId ? '/' + skill.pluginId + '/skill' : '/skills/' + skill.id
  await request.put(base + url, { enabled: !skill.enabled })
  skills.value = (await request.get<Skill[]>(base + '/skills')).data
})

function onSkillSubmitted() {
  showSkillUpload.value = false
  return run(async () => {
    skillSubmissions.value = (await request.get<SkillProposal[]>(base + '/skill-submissions')).data
    notice.value = '技能已提交审核'
  })
}

function addPreset(preset: Preset) {
  if (preset.authMode !== 'oauth2' && preset.authMode !== 'mail_code') {
    submissions.value?.open({ ...preset, authMode: preset.authMode })
    return
  }
  void run(async () => {
    if (preset.reviewStatus !== 'approved') {
      await request.post(base + '/' + preset.id + '/submission')
      await load()
      notice.value = '已提交 ' + preset.name + ' 审核'
      return
    }
    await request.post('/coins/plugins/' + preset.id + '/acquire', { expectedPrice: 0 })
    section.value = 'installed'
    if (preset.authMode === 'mail_code') {
      await load()
      connection.value = plugins.value.find(plugin => plugin.id === preset.id)
      return
    }
    if (preset.id === 'feishu') {
      await load()
      showFeishu.value = true
      return
    }
    plugins.value = (await request.put<Plugin[]>(base + '/github', { enabled: true })).data
    await startGithubOAuth()
  })
}

const disconnect = (plugin: Plugin) => run(async () => {
  const path = plugin.id === 'github' || plugin.id === 'qq_mail' || plugin.id === 'feishu'
    ? '/' + plugin.id + '/connection' : '/remote/' + plugin.id + '/connection'
  plugins.value = (await request.delete<Plugin[]>(base + path)).data
})
async function remove(plugin: Plugin) {
  try { await ElMessageBox.confirm('移除后会清除该连接器保存的凭据。', '移除连接器', { confirmButtonText: '移除', cancelButtonText: '取消' }) }
  catch { return }
  await run(async () => {
    await request.delete(base + '/personal/' + plugin.id)
    await load()
  })
}

async function onInstalled() {
  connection.value = undefined
  section.value = 'installed'
  await run(async () => { await load(); notice.value = '连接器已保存' })
}

onMounted(async () => {
  const callback = router.currentRoute.value.name === 'AiPluginCallback'
  const query = new URLSearchParams(window.location.search)
  if (callback) window.history.replaceState(window.history.state, '', window.location.pathname)
  await run(load)
  if (callback && !error.value) {
    section.value = 'installed'
    await run(async () => {
      const code = query.get('code'), state = query.get('state')
      if (!code || !state) throw new Error('GitHub 授权未完成，请重新连接')
      plugins.value = (await request.post<Plugin[]>(base + '/github/oauth/finish', { code, state })).data
      notice.value = 'GitHub 已连接'
    })
  }
  loading.value = false
})
</script>

<style scoped>
.entry-icon.tone-mail { background: #ffe5a8; color: #80420b; }
.entry-icon.tone-feishu { background: #d9f0ed; color: #125c72; }
.feishu-setup { display: grid; justify-items: start; gap: 14px; }
.feishu-setup p { margin: 0; }
.feishu-setup ul { margin: 0; padding-left: 1.2em; color: var(--ej-muted); }
.feishu-setup li + li { margin-top: 6px; }

.skill-submission-heading { margin-top: 24px; }

.connector-shell {
  min-height: 100vh;
  padding-top: var(--ej-header-height);
  color: var(--ej-ink);
  background: var(--ej-canvas);
}

.connector-page {
  max-width: 1140px;
  margin: 0 auto;
  padding: 28px clamp(16px, 4vw, 40px) 72px;
}

.back-link {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--ej-muted);
  font-size: 13px;
  font-weight: 500;
  text-decoration: none;
  transition: color 160ms ease;
}

.back-link:hover {
  color: var(--ej-ink);
}

.connector-header {
  display: flex;
  gap: 16px;
  justify-content: space-between;
  align-items: flex-end;
  flex-wrap: wrap;
  margin: 14px 0 26px;
}

.header-copy h1 {
  margin: 0;
  font-size: clamp(26px, 3.6vw, 34px);
  font-weight: 800;
  letter-spacing: -0.03em;
  line-height: 1.15;
}

.connector-subtitle {
  margin: 6px 0 0;
  font-size: 14px;
  color: var(--ej-muted);
  line-height: 1.5;
}

.header-actions,
.entry-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.toolbar-button,
.entry-add {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  border-radius: 999px;
  padding: 7px 14px;
  color: var(--ej-ink);
  font: inherit;
  font-size: 13px;
  font-weight: 550;
  text-decoration: none;
  cursor: pointer;
  transition: background 160ms ease, color 160ms ease, border-color 160ms ease, transform 180ms var(--ej-ease), box-shadow 180ms ease;
}

.toolbar-button:hover:not(:disabled),
.entry-add:hover:not(:disabled) {
  border-color: var(--ej-ink);
  background: var(--ej-canvas);
}

.toolbar-button:disabled,
.entry-add:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.toolbar-button.primary {
  background: var(--ej-ink);
  border-color: var(--ej-ink);
  color: var(--ej-surface);
  font-weight: 600;
}

.toolbar-button.primary:hover:not(:disabled) {
  background: color-mix(in srgb, var(--ej-ink) 86%, var(--ej-accent));
  border-color: var(--ej-ink);
  color: var(--ej-surface);
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgb(17 17 15 / 0.12);
}

.toolbar-button.danger:hover:not(:disabled) {
  border-color: color-mix(in srgb, var(--ej-coral-text) 55%, var(--ej-line));
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  color: var(--ej-coral-text);
}

.toolbar-button.installed-pill {
  padding: 5px 12px;
  font-size: 12px;
  border-color: color-mix(in srgb, #4f7a28 28%, var(--ej-line));
  background: color-mix(in srgb, var(--studio-lime-soft) 55%, var(--ej-surface));
  color: var(--ej-on-color);
}

.toolbar-button.installed-pill:hover:not(:disabled) {
  background: var(--studio-lime-soft);
  border-color: var(--ej-ink);
}

.connector-layout {
  display: grid;
  grid-template-columns: 204px minmax(0, 1fr);
  gap: 24px;
  align-items: start;
}

.connector-sidebar {
  position: sticky;
  top: calc(var(--ej-header-height) + 18px);
}

.connector-nav {
  display: grid;
  gap: 3px;
}

.nav-heading {
  padding: 4px 12px 6px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.06em;
  color: var(--ej-muted);
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 12px;
  text-align: left;
  border: 1px solid transparent;
  color: var(--ej-body);
  background: transparent;
  border-radius: 12px;
  font: inherit;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: background 150ms ease, color 150ms ease, border-color 150ms ease, box-shadow 150ms ease;
}

.nav-item:hover {
  background: color-mix(in srgb, var(--ej-surface) 70%, transparent);
  color: var(--ej-ink);
}

.nav-item[aria-pressed="true"] {
  background: var(--ej-surface);
  border-color: var(--ej-line);
  color: var(--ej-ink);
  font-weight: 650;
  box-shadow: 0 1px 3px rgb(17 17 15 / 0.06);
}

.nav-icon {
  flex-shrink: 0;
  color: var(--ej-muted);
  transition: color 150ms ease;
}

.nav-item[aria-pressed="true"] .nav-icon {
  color: var(--ej-ink);
}

.nav-divider {
  height: 1px;
  margin: 12px 10px 10px;
  background: var(--ej-hairline);
}

.nav-installed {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  text-align: left;
  border: 1px solid transparent;
  border-radius: 10px;
  background: transparent;
  font: inherit;
  font-size: 13px;
  color: var(--ej-muted);
  cursor: pointer;
  min-width: 0;
  transition: background 150ms ease, color 150ms ease;
}

.nav-installed:hover {
  background: color-mix(in srgb, var(--ej-surface) 70%, transparent);
  color: var(--ej-ink);
}

.nav-installed-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.nav-empty {
  margin: 2px 12px 0;
  font-size: 12px;
  color: var(--ej-muted);
}

.status-dot {
  width: 7px;
  height: 7px;
  border-radius: 999px;
  flex-shrink: 0;
}

.status-dot.dot-ready {
  background: #2f9e59;
}

.status-dot.dot-pending {
  background: #d98a1f;
}

.status-dot.dot-muted {
  background: var(--ej-line);
}

.connector-right {
  display: grid;
  gap: 20px;
  min-width: 0;
}

.connector-main {
  border: 1px solid var(--ej-line);
  border-radius: 20px;
  padding: clamp(18px, 3vw, 28px);
  min-height: 280px;
  background: var(--ej-surface);
  box-shadow: 0 2px 12px rgb(17 17 15 / 0.04);
}

.directory-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 24px;
}

.category-pills {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.category-pill {
  padding: 6px 13px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: color-mix(in srgb, var(--ej-canvas) 82%, var(--ej-surface));
  color: var(--ej-body);
  font: inherit;
  font-size: 13px;
  font-weight: 550;
  cursor: pointer;
  transition: background 150ms ease, color 150ms ease, border-color 150ms ease;
}

.category-pill:hover {
  background: var(--ej-soft);
  color: var(--ej-ink);
}

.category-pill.active {
  background: var(--ej-ink);
  color: var(--ej-surface);
  font-weight: 600;
}

.search {
  position: relative;
  display: flex;
  align-items: center;
  flex: 1 1 220px;
  max-width: 280px;
  margin-left: auto;
}

.search-icon {
  position: absolute;
  left: 12px;
  color: var(--ej-muted);
  pointer-events: none;
}

.search input {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 14px 8px 34px;
  border: 1px solid var(--ej-line);
  border-radius: 999px;
  color: var(--ej-ink);
  background: color-mix(in srgb, var(--ej-canvas) 75%, var(--ej-surface));
  font: inherit;
  font-size: 13px;
  transition: border-color 160ms ease, background 160ms ease, box-shadow 160ms ease;
}

.search input:focus {
  outline: none;
  background: var(--ej-surface);
  border-color: var(--ej-ink);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--ej-accent) 14%, transparent);
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

.directory-group + .directory-group {
  margin-top: 26px;
}

.group-heading {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}

.group-heading h2,
.panel-heading h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
  color: var(--ej-ink);
}

.group-count {
  display: inline-grid;
  place-items: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: 999px;
  background: var(--ej-canvas);
  color: var(--ej-muted);
  font-size: 11px;
  font-weight: 650;
}

.panel-heading {
  margin-bottom: 18px;
}

.panel-heading h2 {
  font-size: 17px;
}

.panel-heading p {
  margin: 5px 0 0;
  font-size: 13px;
  color: var(--ej-muted);
  line-height: 1.5;
}

.entry-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.managed-list {
  display: grid;
  gap: 10px;
}

.entry,
.managed-entry {
  display: flex;
  gap: 12px;
  align-items: center;
  border: 1px solid var(--ej-hairline);
  border-radius: 14px;
  padding: 13px 14px;
  background: var(--ej-surface);
  transition: background 160ms ease, border-color 160ms ease, box-shadow 180ms ease;
}

.entry:hover,
.managed-entry:hover {
  background: color-mix(in srgb, var(--ej-canvas) 55%, var(--ej-surface));
  border-color: var(--ej-line);
}

.entry-icon {
  width: 40px;
  height: 40px;
  flex-shrink: 0;
  display: grid;
  place-items: center;
  border-radius: 11px;
  border: 1px solid var(--ej-hairline);
}

.entry-icon.tone-github {
  background: color-mix(in srgb, #e8e6df var(--ej-tint), var(--ej-canvas));
  color: var(--ej-ink);
}

.entry-icon.tone-context7 {
  background: color-mix(in srgb, #ebe5ff var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #5336d6 var(--ej-shade), var(--ej-ink));
}

.entry-icon.tone-deepwiki {
  background: color-mix(in srgb, #dff1f3 var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #146a74 var(--ej-shade), var(--ej-ink));
}

.entry-icon.tone-custom {
  background: color-mix(in srgb, #f5ead9 var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #8b5a19 var(--ej-shade), var(--ej-ink));
}

.entry-icon.tone-skill {
  background: color-mix(in srgb, var(--studio-lime-soft) var(--ej-tint), var(--ej-canvas));
  color: var(--ej-on-color);
}

.entry-copy {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}

.entry-title-row {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}

.entry-copy h3 {
  font-size: 14px;
  font-weight: 650;
  margin: 0;
  color: var(--ej-ink);
}

.auth-tag {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--ej-canvas);
  border: 1px solid var(--ej-hairline);
  font-size: 10.5px;
  font-weight: 600;
  color: var(--ej-muted);
  line-height: 1.5;
}

.entry-copy p,
.entry-copy small {
  display: block;
  margin: 4px 0 0;
  font-size: 12.5px;
  line-height: 1.45;
  color: var(--ej-muted);
}

.entry-copy small {
  font-size: 12px;
}

.entry-add {
  padding: 0;
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  font-size: 18px;
  font-weight: 450;
  line-height: 1;
  color: var(--ej-ink);
  background: transparent;
  border-color: var(--ej-line);
}

.entry-add:hover:not(:disabled) {
  background: var(--ej-ink);
  border-color: var(--ej-ink);
  color: var(--ej-surface);
}

.entry-add:disabled {
  width: auto;
  padding: 4px 10px;
  font-size: 12px;
}

.entry-status {
  padding: 4px 10px;
  border-radius: 999px;
  background: color-mix(in srgb, #f6e7c8 var(--ej-tint), var(--ej-canvas));
  color: color-mix(in srgb, #8c5a08 var(--ej-shade), var(--ej-ink));
  font-size: 11.5px;
  font-weight: 650;
  white-space: nowrap;
}

.feedback {
  margin: 0 0 16px;
  padding: 11px 15px;
  border: 1px solid var(--ej-line);
  border-radius: 12px;
  background: var(--ej-surface);
  font-size: 13px;
  line-height: 1.5;
}

.feedback.notice {
  background: color-mix(in srgb, var(--studio-lime-soft) 65%, var(--ej-surface));
  border-color: color-mix(in srgb, #4f7a28 32%, var(--ej-line));
  color: var(--ej-on-color);
}

.feedback.error {
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  border-color: color-mix(in srgb, var(--ej-coral-text) 40%, var(--ej-line));
  color: var(--ej-coral-text);
}

@media (max-width: 820px) {
  .connector-layout,
  .entry-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .connector-sidebar {
    position: static;
  }

  .connector-nav {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .nav-heading,
  .nav-divider,
  .nav-installed,
  .nav-empty {
    display: none;
  }

  .search {
    max-width: none;
    margin-left: 0;
  }

  .managed-entry {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>

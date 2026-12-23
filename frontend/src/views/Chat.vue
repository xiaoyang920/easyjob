<template>
  <div class="chat-page">
    <!-- 主容器 -->
    <div class="chat-container">
      <!-- 左侧：会话列表 -->
      <div :class="['conversation-list', { hidden: !showConversationList && currentConversation }]">
        <ChatSidebar :conversations="conversations" :conversations-loading="loadingConversations" :current-id="currentConversation?.conversationId" :refresh-key="socialVersion" @select="selectConversation" @target="createConversation" />
      </div>

      <!-- 右侧：聊天区域 -->
      <div class="chat-area">
        <!-- 未选择会话 -->
        <div v-if="!currentConversation" class="chat-placeholder">
          <div class="placeholder-icon">
            <svg viewBox="0 0 1024 1024" fill="currentColor">
              <path d="M535.552 796.444444H739.555556q70.712889 0 120.661333-50.005333Q910.222222 696.490667 910.222222 625.777778V341.333333q0-70.712889-50.005333-120.661333Q810.268444 170.666667 739.555556 170.666667H284.444444q-70.712889 0-120.661333 50.005333Q113.777778 270.620444 113.777778 341.333333v284.444445q0 70.712889 50.005333 120.661333Q213.731556 796.444444 284.444444 796.444444h13.084445q4.266667 8.533333 9.898667 16.497778 21.219556 30.151111 55.751111 44.487111 34.531556 14.279111 70.883555 7.964445 39.310222-6.826667 68.152889-35.612445L535.552 796.444444zM739.555556 682.666667H512a56.888889 56.888889 0 0 0-40.220444 16.668444l-50.005334 50.005333q-6.485333 6.485333-15.018666 2.958223Q398.222222 748.771556 398.222222 739.555556a56.888889 56.888889 0 0 0-56.888889-56.888889H284.444444q-23.552 0-40.220444-16.668445T227.555556 625.777778V341.333333q0-23.552 16.668444-40.220444T284.444444 284.444444h455.111112q23.552 0 40.220444 16.668445T796.444444 341.333333v284.444445q0 23.552-16.668444 40.220444T739.555556 682.666667zM341.333333 540.444444a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z m170.666667 0a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z m170.666667 0a56.888889 56.888889 0 1 0 0-113.777777 56.888889 56.888889 0 0 0 0 113.777777z"/>
            </svg>
          </div>
          <p>选择一个会话开始聊天</p>
        </div>

        <!-- 聊天内容 -->
        <template v-else>
          <!-- 聊天头部 -->
          <div class="chat-header">
            <button class="mobile-back-btn" @click="backToList">
              <svg viewBox="0 0 24 24" fill="currentColor">
                <path d="M20 11H7.83l5.59-5.59L12 4l-8 8 8 8 1.41-1.41L7.83 13H20v-2z"/>
              </svg>
            </button>
            <SpaceAvatar
              :src="currentConversation.otherUserAvatar" :name="currentConversation.otherUserName" :user-id="currentConversation.otherUserId"
              :alt="currentConversation.otherUserName"
              class="chat-avatar"
              @click="goToUserSpace(currentConversation.otherUserId)" />
            <div class="chat-user-info">
              <div class="chat-user-name" @click="goToUserSpace(currentConversation.otherUserId)">
                {{ currentConversation.remark || currentConversation.otherUserName }}
              </div>
              <div v-if="onlineStatus" :class="['chat-user-status', onlineStatus === '在线' ? 'online' : 'offline']">{{ onlineStatus }}</div>
            </div>
            <div class="chat-social-actions">
              <FollowButton :user-id="currentConversation.otherUserId" @changed="refreshSocial" />
              <details><summary aria-label="会话设置">•••</summary><div class="chat-options">
                <button @click="editRemark">设置备注</button><button @click="setPreference('isTop',!currentConversation.isTop)">{{currentConversation.isTop?'取消置顶':'置顶会话'}}</button>
                <button @click="setPreference('isMuted',!currentConversation.isMuted)">{{currentConversation.isMuted?'关闭免打扰':'消息免打扰'}}</button>
                <button @click="removeConversation">移出消息列表</button><button @click="toggleBlock">{{currentConversation.isBlockedByMe?'解除拉黑':'拉黑用户'}}</button>
              </div></details>
            </div>
          </div>

          <div v-if="currentConversation.requestIncoming && currentConversation.requestState==='PENDING'" class="chat-request-banner"><span>这是一条消息请求，查看不会自动接受。<small>接受或回复后即可正常聊天。</small></span><button :disabled="actionBusy" @click="handleRequest('accept')">接受</button><button :disabled="actionBusy" @click="handleRequest('decline')">拒绝</button></div>
          <div v-else-if="currentConversation.sendReason" class="chat-request-banner" role="status">{{currentConversation.sendReason}}</div>
          <button v-if="replyContext" class="return-latest" @click="selectConversation(currentConversation)">返回最新消息</button>
          <!-- 消息列表 -->
          <div class="message-list" ref="messageListRef" @scroll="readVisible" :data-message-count="messages.length" :data-virtualized="messages.length > 60">
            <div v-if="loadingMessages" class="loading-messages">加载中...</div>
            <div v-if="hasMoreMessages && !loadingMessages" class="load-more" @click="loadMoreMessages">
              加载更多消息
            </div>
            
            <div :ref="virtual.spacer" class="virtual-spacer" :style="{height:`${virtual.before.value}px`}" aria-hidden="true"></div>
            <div v-for="{item:msg,index} in virtual.items.value" :key="msg.messageId" :ref="virtual.measure" :data-virtual-key="String(msg.messageId)">
              <!-- 时间分隔线 -->
              <div v-if="showTimeDivider(index)" class="time-divider">
                {{ formatFullTime(msg.createTime) }}
              </div>
              
              <!-- 撤回消息 -->
              <div v-if="msg.status === 1" class="message-recalled">
                {{ msg.senderId === myUserId ? '你撤回了一条消息' : `${msg.senderName}撤回了一条消息` }}
              </div>
              
              <!-- 正常消息 -->
              <div v-else :class="['message-item', msg.senderId === myUserId ? 'self' : 'other']">
                <SpaceAvatar
                  v-if="msg.senderId !== myUserId"
                  :src="msg.senderAvatar" :name="msg.senderName" :user-id="msg.senderId"
                  alt=""
                  class="msg-avatar" />
                <div class="msg-content" :class="{ 'image-content': msg.messageType === 2 }">
                  <div class="msg-bubble" :class="{ 'image-bubble': msg.messageType === 2, 'sticker-bubble': msg.messageType === 4, 'decoration-bubble': bubbleStyle(msg) }"
                    :style="bubbleStyle(msg)" @contextmenu.prevent="showMessageMenu($event, msg)">
                    <button v-if="msg.replyToMessageId" class="message-quote" @click.stop="locateReply(msg)"><strong>{{msg.replyToSenderName||'引用消息'}}</strong><span>{{msg.replyToStatus ? '原消息已撤回' : msg.replyToContent||'查看原消息'}}</span></button>
                    <!-- 文本消息 -->
                    <template v-if="msg.messageType === 1">
                      {{ msg.content }}
                    </template>
                    <!-- 图片消息 -->
                    <template v-else-if="msg.messageType === 2">
                      <button class="image-message-button" aria-label="查看完整图片" @click="previewImage(msg.content, $event)">
                        <img :src="msg.content" alt="聊天图片" class="msg-image" loading="lazy">
                      </button>
                    </template>
                    <template v-else-if="msg.messageType === 4">
                      <img v-if="msg.sticker?.available" :src="msg.sticker.url" :alt="msg.sticker.name" :title="msg.sticker.name" class="msg-sticker" loading="lazy">
                      <span v-else class="chat-article-unavailable">{{ msg.content }}（表情已不可用）</span>
                    </template>
                    <template v-else-if="msg.messageType === 3"><router-link v-if="msg.article?.available" class="chat-article-card" :to="`/article/${msg.article.articleId}`"><img v-if="msg.article.coverImage" :src="msg.article.coverImage" alt=""><strong>{{msg.article.title}}</strong><small>{{msg.article.authorName}} · 文章</small></router-link><span v-else class="chat-article-unavailable">文章已不可用</span></template>
                  </div>
                  <button v-if="currentConversation.canSendRich !== false" class="inline-reply" @click="replyTo=msg">回复</button>
                  <div class="msg-time">{{ formatMsgTime(msg.createTime) }}</div>
                </div>
                <SpaceAvatar
                  v-if="msg.senderId === myUserId"
                  :src="myAvatar" :name="myNickName" :user-id="myUserId"
                  alt=""
                  class="msg-avatar" />
              </div>
            </div>
            <div class="virtual-spacer" :style="{height:`${virtual.after.value}px`}" aria-hidden="true"></div>
          </div>

          <!-- 输入区域 -->
          <div v-if="replyTo" class="reply-draft"><span>回复 {{replyTo.senderName}}：{{replyTo.messageType===2?'[图片]':replyTo.messageType===3?'[文章]':replyTo.content}}</span><button aria-label="取消引用回复" @click="replyTo=null">×</button></div>
          <div class="input-area">
            <div class="input-tools">
              <!-- 表情按钮 -->
              <div class="tool-btn emoji-trigger" title="表情" @click.stop="toggleEmojiPicker">
                <svg viewBox="0 0 24 24" fill="currentColor">
                  <path d="M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zM12 20c-4.42 0-8-3.58-8-8s3.58-8 8-8 8 3.58 8 8-3.58 8-8 8zm3.5-9c.83 0 1.5-.67 1.5-1.5S16.33 8 15.5 8 14 8.67 14 9.5s.67 1.5 1.5 1.5zm-7 0c.83 0 1.5-.67 1.5-1.5S9.33 8 8.5 8 7 8.67 7 9.5 7.67 11 8.5 11zm3.5 6.5c2.33 0 4.31-1.46 5.11-3.5H6.89c.8 2.04 2.78 3.5 5.11 3.5z"/>
                </svg>
                <!-- 表情选择面板 -->
                <div v-if="showEmojiPicker" class="emoji-picker" @click.stop>
                  <div class="emoji-tabs">
                    <span 
                      v-for="(tab, index) in emojiTabs" 
                      :key="index"
                      :class="['emoji-tab', { active: currentEmojiTab === index }]"
                      @click="currentEmojiTab = index"
                    >{{ tab.name }}</span>
                    <button v-for="(pack, index) in stickerPacks" :key="pack.artworkId" type="button"
                      :class="['emoji-tab', 'sticker-tab', { active: currentEmojiTab === emojiTabs.length + index }]"
                      :title="pack.name" :aria-label="'表情包：' + pack.name" @click="currentEmojiTab = emojiTabs.length + index">
                      <img :src="pack.assets.images.cover" alt="">
                    </button>
                  </div>
                  <div v-if="currentStickerPack" class="emoji-list sticker-list">
                    <p v-if="currentConversation.canSendRich === false" class="sticker-locked">对方回复后才能发送表情包</p>
                    <button v-for="item in currentStickerPack.assets.items" :key="item.key" type="button" class="sticker-item"
                      :title="item.name" :aria-label="'发送表情：' + item.name"
                      :disabled="currentConversation.canSendRich === false || !!stickerSending" @click="sendSticker(currentStickerPack, item)">
                      <img :src="item.url" alt="" loading="lazy">
                    </button>
                  </div>
                  <div v-else class="emoji-list">
                    <span 
                      v-for="emoji in emojiTabs[currentEmojiTab]?.emojis"
                      :key="emoji"
                      class="emoji-item"
                      @click="insertEmoji(emoji)"
                    >{{ emoji }}</span>
                  </div>
                </div>
              </div>
              <!-- 图片按钮 -->
              <label class="tool-btn" title="发送图片">
                <svg viewBox="0 0 1024 1024" fill="currentColor">
                  <path d="M853.161077 892.549156 362.595248 892.549156l-209.432916-0.413416c-0.605797-0.001023-1.210571-0.031722-1.813299-0.092098-24.848944-2.484587-47.825238-14.060227-64.696488-32.594349-16.990976-18.665105-26.349111-42.85504-26.349111-68.112284L60.303434 264.62596c0-55.80805 45.403073-101.211123 101.211123-101.211123l691.645496 0c55.80805 0 101.2101 45.403073 101.2101 101.211123l0 225.51315c0 0.275269-0.00614 0.551562-0.01842 0.825808-0.021489 0.494257-1.971911 51.723012 15.481599 85.46244 4.716418 9.118682 1.14815 20.335141-7.970532 25.052582-9.116635 4.714372-20.335141 1.149173-25.052582-7.970532-21.300119-41.176818-19.844977-97.642854-19.618826-103.738689L917.191392 264.62596c0-35.307134-28.724205-64.031339-64.031339-64.031339L161.51558 200.594621c-35.307134 0-64.031339 28.724205-64.031339 64.031339l0 526.71105c0 32.755008 24.320918 59.957557 56.717769 63.61997l208.4311 0.412392 490.528989 0c35.307134 0 64.031339-28.725228 64.031339-64.032362l-0.382717-93.676519c-0.104377-1.749854-1.587148-19.548218-19.549242-42.499953-0.050142-0.063445-0.098237-0.125867-0.147356-0.190335L875.401614 626.481358 758.174726 471.362464c-0.415462-0.550539-38.995129-50.852178-86.271876-45.534056-38.335097 4.314259-75.954903 45.163619-108.789729 118.131491-17.615193 39.141462-34.650171 68.26885-52.082192 89.046059-17.607006 20.985964-35.679617 33.519418-55.251372 38.316677-43.422975 10.638291-81.049944-18.99461-120.886231-50.372248l-5.057179-3.980661c-46.555315-36.57808-68.750827-28.223808-158.330028 59.60247-7.330966 7.187703-19.101033 7.071046-26.288736-0.25992-7.187703-7.330966-7.071046-19.101033 0.25992-26.287713 46.658669-45.74588 77.544097-72.726372 107.085924-84.282568 33.357735-13.048177 64.274886-6.266727 100.242052 21.99392l5.092995 4.00829c33.9226 26.719548 63.219857 49.795103 89.028663 43.466977 25.618471-6.279007 53.30095-42.114167 82.279958-106.508779 39.139415-86.97591 85.837994-134.027529 138.79716-139.849118 68.454068-7.515161 117.823476 57.404408 119.891578 60.171428l117.122511 154.980747 21.599947 28.343535c26.276457 33.630958 27.333532 61.638849 27.367301 64.72514 0.001023 0.042979 0.001023 0.084934 0.001023 0.127913l0.38374 94.059236C954.371176 847.146083 908.969127 892.549156 853.161077 892.549156z"/>
                  <path d="M312.328401 446.967868c-42.324968 0-76.759221-34.434254-76.759221-76.759221s34.434254-76.759221 76.759221-76.759221 76.759221 34.434254 76.759221 76.759221S354.654392 446.967868 312.328401 446.967868zM312.328401 330.628186c-21.824051 0-39.579437 17.755386-39.579437 39.579437s17.755386 39.579437 39.579437 39.579437 39.579437-17.755386 39.579437-39.579437S334.153476 330.628186 312.328401 330.628186z"/>
                </svg>
                <input type="file" accept="image/*" :disabled="currentConversation.canSendRich===false" @change="handleImageUpload" hidden>
              </label>
            </div>
            <div class="input-wrapper">
              <textarea 
                v-model="messageInput"
                :disabled="currentConversation.canMessage===false" :placeholder="currentConversation.canMessage===false ? currentConversation.sendReason : '输入消息...'"
                @keydown.enter.exact.prevent="sendMessage"
                @keydown.enter.shift.exact="newLine"
                rows="1"
                ref="inputRef"
              ></textarea>
            </div>
            <!-- 上传进度 -->
            <div v-if="imageUploading" class="chat-upload-progress">
              <div class="progress-bar" :style="{ width: imageUploadProgress + '%' }"></div>
              <span class="progress-text">{{ imageUploadProgress }}%</span>
            </div>
            <button class="send-btn" aria-label="发送消息" @click="sendMessage" :disabled="!messageInput.trim() || sending || currentConversation.canMessage===false">
              <svg viewBox="0 0 24 24" fill="currentColor">
                <path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/>
              </svg>
            </button>
          </div>
        </template>
      </div>
    </div>

    <Teleport to="body">
    <!-- 图片预览 -->
    <div v-if="previewImageUrl" class="image-preview-overlay" role="dialog" aria-modal="true" aria-label="图片预览" @click="closeImagePreview" @keydown.esc="closeImagePreview" @keydown.tab.prevent="previewCloseRef?.focus()">
      <button ref="previewCloseRef" class="preview-close" aria-label="关闭图片预览" @click.stop="closeImagePreview">×</button>
      <img :src="previewImageUrl" alt="完整聊天图片" class="preview-image" @click.stop>
    </div>

    </Teleport>

    <!-- 消息右键菜单 -->
    <div 
      v-if="contextMenu.visible" 
      class="context-menu"
      :style="{ left: contextMenu.x + 'px', top: contextMenu.y + 'px' }"
      @click.stop
    >
      <div 
        v-if="contextMenu.message?.senderId === myUserId && canRecall(contextMenu.message)" 
        class="menu-item" 
        @click="recallMessage"
      >
        撤回
      </div>
      <div v-if="currentConversation?.canSendRich!==false" class="menu-item" @click="replyTo=contextMenu.message;contextMenu.visible=false">引用回复</div>
      <div class="menu-item" @click="copyMessage">复制</div>
    </div>

  </div>
</template>

<script setup lang="ts">
import { useAuthDialog } from '@/composables/useAuthDialog'
import { useVirtualMessages } from '@/composables/useVirtualMessages'
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ChatSidebar from '@/components/ChatSidebar.vue'
import FollowButton from '@/components/FollowButton.vue'
import request from '@/utils/request'
import { uploadFile } from '@/utils/upload'
import { subscribeChatEvents } from '@/utils/chatRealtime'
import { eventBus, EVENT_AUTH_EXPIRED } from '@/utils/eventBus'
import SpaceAvatar from '@/components/SpaceAvatar.vue'
import { chatBubbleStyle, type SpaceArtwork, type SpaceArtworkItem } from '@/utils/spaceSkins'

const router = useRouter()
const route = useRoute()

// 当前用户信息（从本地缓存读取）
const myUserId = ref(localStorage.getItem('userId') || '')
const myAvatar = ref(localStorage.getItem('avatar') || '')
const myNickName = ref(localStorage.getItem('nickName') || '')

const socialVersion=ref(0),actionBusy=ref(false),replyTo=ref<any>(null),replyContext=ref(false)
let routeOpenedTarget='',conversationFetch=0,selectionGeneration=0,openingTarget=0
// 会话列表
const conversations = ref<any[]>([])
const currentConversation = ref<any>(null)
const loadingConversations = ref(false)
const showConversationList = ref(true)  // 移动端控制会话列表显示

// 消息列表
const messages = ref<any[]>([])
const loadingMessages = ref(false)
const hasMoreMessages = ref(false)
const lastMessageId = ref<string | null>(null)

// 输入
const messageInput = ref('')
const messageListRef = ref<HTMLElement>()
const virtual = useVirtualMessages(() => messages.value, messageListRef, m => String(m.messageId), m => m.messageType === 1 ? 300 : 100 + Math.min(300,String(m.content || '').length / 40 * 22))
const inputRef = ref<HTMLTextAreaElement>()
const imageUploading = ref(false)
const imageUploadProgress = ref(0)

// 图片预览
const previewImageUrl = ref('')
const previewCloseRef = ref<HTMLButtonElement>()
let previewTrigger: HTMLElement | null = null

// 表情选择
const showEmojiPicker = ref(false)
const currentEmojiTab = ref(0)
/** Sticker packs the user owns; they follow the built-in emoji tabs in the picker. */
const stickerPacks = ref<SpaceArtwork[]>([])
const stickerSending = ref('')
const currentStickerPack = computed(() => stickerPacks.value[currentEmojiTab.value - emojiTabs.length])
const emojiTabs = [
  {
    name: '常用',
    emojis: ['😀', '😁', '😂', '🤣', '😃', '😄', '😅', '😆', '😉', '😊', '😋', '😎', '😍', '🥰', '😘', '😗', '😙', '😚', '🙂', '🤗', '🤩', '🤔', '🤨', '😐', '😑', '😶', '🙄', '😏', '😣', '😥', '😮', '🤐', '😯', '😪', '😫', '🥱', '😴', '😌', '😛', '😜', '😝', '🤤', '😒', '😓', '😔', '😕', '🙃', '🤑', '😲', '🙁', '😖', '😞', '😟', '😤', '😢', '😭', '😦', '😧', '😨', '😩', '🤯', '😬', '😰', '😱']
  },
  {
    name: '手势',
    emojis: ['👍', '👎', '👌', '🤌', '🤏', '✌️', '🤞', '🤟', '🤘', '🤙', '👈', '👉', '👆', '👇', '☝️', '👋', '🤚', '🖐️', '✋', '🖖', '👏', '🙌', '🤲', '🤝', '🙏', '✍️', '💪', '🦵', '🦶', '👂', '🦻', '👃', '👀', '👁️', '👅', '👄', '💋', '❤️', '🧡', '💛', '💚', '💙', '💜', '🖤', '🤍', '🤎', '💔', '❤️‍🔥', '💕', '💞', '💓', '💗', '💖', '💘', '💝']
  },
  {
    name: '动物',
    emojis: ['🐶', '🐱', '🐭', '🐹', '🐰', '🦊', '🐻', '🐼', '🐨', '🐯', '🦁', '🐮', '🐷', '🐸', '🐵', '🐔', '🐧', '🐦', '🐤', '🦆', '🦅', '🦉', '🦇', '🐺', '🐗', '🐴', '🦄', '🐝', '🐛', '🦋', '🐌', '🐞', '🐜', '🦟', '🦗', '🕷️', '🦂', '🐢', '🐍', '🦎', '🦖', '🦕', '🐙', '🦑', '🦐', '🦞', '🦀', '🐡', '🐠', '🐟', '🐬', '🐳', '🐋', '🦈', '🐊']
  },
  {
    name: '食物',
    emojis: ['🍎', '🍐', '🍊', '🍋', '🍌', '🍉', '🍇', '🍓', '🫐', '🍈', '🍒', '🍑', '🥭', '🍍', '🥥', '🥝', '🍅', '🍆', '🥑', '🥦', '🥬', '🥒', '🌶️', '🫑', '🌽', '🥕', '🫒', '🧄', '🧅', '🥔', '🍠', '🥐', '🥯', '🍞', '🥖', '🥨', '🧀', '🥚', '🍳', '🧈', '🥞', '🧇', '🥓', '🥩', '🍗', '🍖', '🦴', '🌭', '🍔', '🍟', '🍕', '🫓', '🥪', '🥙', '🧆', '🌮']
  }
]

// 右键菜单
const contextMenu = ref({
  visible: false,
  x: 0,
  y: 0,
  message: null as any
})

let stopRealtime:(()=>void)|undefined
// 用户在线状态缓存
const onlineUsers = ref<Set<string> | null>(null)

// 在线状态
const onlineStatus = computed(() => {
  const conversation = currentConversation.value
  if (!conversation || !onlineUsers.value || conversation.isBlockedByMe || conversation.canSendRich === false) return ''
  if (conversation.requestState !== 'ACCEPTED' && !(conversation.isFollowing && conversation.isFollowedBy)) return ''
  return onlineUsers.value.has(conversation.otherUserId) ? '在线' : '离线'
})

// 检查并加载用户信息（兆底逻辑，确保头像和昵称已缓存）
async function ensureUserInfo() {
  // 如果本地缓存没有头像或昵称，调用接口获取
  if (!myAvatar.value || !myNickName.value) {
    try {
      const userId = localStorage.getItem('userId')
      if (!userId) return
      
      const res = await request.get(`/user/space/${userId}`)
      if (res.code === 200 && res.data) {
        if (res.data.nickName) {
          myNickName.value = res.data.nickName
          localStorage.setItem('nickName', res.data.nickName)
        }
        if (res.data.avatar) {
          myAvatar.value = res.data.avatar
          localStorage.setItem('avatar', res.data.avatar)
        }
      }
    } catch (error) {
      console.error('获取用户信息失败:', error)
    }
  }
}

// 获取会话列表
async function fetchConversations() {
  const ticket=++conversationFetch
  loadingConversations.value = true
  try {
    const res = await request.get('/chat/conversations')
    if(ticket!==conversationFetch)return
    if (res.code === 200 && res.data) {
      conversations.value = res.data
      if(currentConversation.value){const updated=res.data.find((c:any)=>c.conversationId===currentConversation.value.conversationId);if(updated)currentConversation.value={...currentConversation.value,...updated}}
      socialVersion.value++
      
      // 如果URL有指定用户，自动选中或创建会话
      const targetUserId = route.query.userId
      if (targetUserId && routeOpenedTarget!==String(targetUserId)) {
        routeOpenedTarget=String(targetUserId)
        const existConv = conversations.value.find(c => c.otherUserId == targetUserId)
        if (existConv) {
          selectConversation(existConv)
        } else {
          await createConversation(targetUserId as string)
        }
      }
    }
  } catch (error) {
    console.error('获取会话列表失败:', error)
  } finally {
    if(ticket===conversationFetch)loadingConversations.value = false
  }
}

// 创建新会话
async function createConversation(targetUserId: string) {
  const opening=++openingTarget
  try {
    const res = await request.post('/chat/conversation/create', { targetUserId: String(targetUserId) })
    if(opening!==openingTarget)return
    if (res.code === 200 && res.data) {
      // 检查是否已存在（可能是返回的已有会话）
      const existIndex = conversations.value.findIndex(c => c.conversationId === res.data.conversationId)
      if (existIndex === -1) {
        conversations.value.unshift(res.data)
      }
      selectConversation(res.data)
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '创建会话失败')
  }
}

// 选择会话
async function selectConversation(conv: any) {
  openingTarget++
  const selection=++selectionGeneration
  currentConversation.value = conv
  replyTo.value=null;replyContext.value=false
  if(conv.requestIncoming && conv.requestState==='PENDING'){try{const viewed=await request.post(`/social/requests/${conv.conversationId}/view`);if(currentConversation.value?.conversationId===conv.conversationId)Object.assign(currentConversation.value,viewed.data);socialVersion.value++}catch(e){ElMessage.error(e instanceof Error?e.message:'请求加载失败')}}
  if(selection!==selectionGeneration)return
  lastMessageId.value = null
  messages.value = []
  
  // 移动端隐藏会话列表
  if (window.innerWidth <= 768) {
    showConversationList.value = false
  }
  
  // 获取消息历史
  await fetchMessages()
  
  // 标记已读
  if(currentConversation.value?.conversationId!==conv.conversationId)return
  
  // 滚动到底部
  scrollToBottom()
}

// 移动端返回会话列表
function backToList() {
  showConversationList.value = true
}

// 获取消息历史
async function fetchMessages(loadMore = false) {
  if (!currentConversation.value) return
  
  const cid = currentConversation.value.conversationId
  loadingMessages.value = true
  try {
    const params: any = {
      conversationId: currentConversation.value.conversationId,
      size: 20
    }
    if (loadMore && lastMessageId.value) {
      params.lastMessageId = lastMessageId.value
    }
    
    const res = await request.get('/chat/messages', { params })
    if (currentConversation.value?.conversationId !== cid) return
    
    if (res.code === 200 && res.data) {
      const newMessages = res.data.records || []
      hasMoreMessages.value = res.data.hasMore
      
      if (newMessages.length > 0) {
        // 记录最早的消息ID，用于下次分页
        lastMessageId.value = newMessages.at(-1).messageId
      }
      
      if (loadMore) {
        // 加载更多：插入到前面
        mergeMessages(newMessages)
      } else {
        // 首次加载：反转顺序（接口返回倒序，显示要正序）
        mergeMessages(newMessages)
      }
    }
  } catch (error) {
    console.error('获取消息失败:', error)
  } finally {
    loadingMessages.value = false
  }
}

// 加载更多消息
async function loadMoreMessages() {
  const anchor = virtual.captureAnchor()
  await fetchMessages(true)
  await nextTick()
  await virtual.restoreAnchor(anchor)
}

// 发送消息
const sending = ref(false)
let pendingSend: { cid: string, content: string, id: string, replyId?:string } | null = null

function mergeMessages(incoming: any[]) {
  const byId = new Map(messages.value.map(m => [m.messageId, m]))
  for (const message of incoming) byId.set(message.messageId, { ...byId.get(message.messageId), ...message })
  messages.value = [...byId.values()].sort((a, b) => BigInt(a.messageId) < BigInt(b.messageId) ? -1 : BigInt(a.messageId) > BigInt(b.messageId) ? 1 : 0)
}

async function catchUpMessages() {
  const cid = currentConversation.value?.conversationId
  if (!cid) return
  // Refresh the visible page as well to catch recalls during disconnection.
  const latest = await request.get('/chat/messages', { params: { conversationId: cid, size: 100 } })
  if (currentConversation.value?.conversationId !== cid) return
  let after = messages.value.at(-1)?.messageId || '0'
  mergeMessages(latest.data?.records || [])
  for (let page = 0; page < 20; page++) {
    const res = await request.get('/chat/messages/after', { params: { conversationId: cid, afterMessageId: after, size: 100 } })
    if (currentConversation.value?.conversationId !== cid) return
    const rows = res.data?.records || []
    mergeMessages(rows)
    if (!res.data?.hasMore || !rows.length) break
    after = rows.at(-1).messageId
  }
  await markAsRead(cid)
}

async function sendMessage() {
  const content = messageInput.value.trim()
  if (!content || !currentConversation.value || sending.value) return
  if(currentConversation.value.canMessage===false)return
  const cid = currentConversation.value.conversationId
  if (!pendingSend || pendingSend.cid !== cid || pendingSend.content !== content || pendingSend.replyId!==replyTo.value?.messageId) pendingSend = { cid, content, id: crypto.randomUUID(),replyId:replyTo.value?.messageId }
  sending.value = true
  try {
    const res = await request.post('/chat/message/send', {
      conversationId: currentConversation.value.conversationId,
      messageType: 1,
      content: content,
      replyToMessageId: replyTo.value?.messageId,
      clientMessageId: pendingSend.id
    })
    
    if (res.code === 200 && res.data) {
      // 使用本地缓存的用户信息，避免后端重复查询
      // 添加到消息列表
      if (currentConversation.value?.conversationId === cid) mergeMessages([res.data])
      pendingSend = null
      if(currentConversation.value?.conversationId===cid){replyTo.value=null;if(messageInput.value.trim()===content)messageInput.value=''}
      void refreshSocial()
      
      // 更新会话列表的最后消息
      if(currentConversation.value?.conversationId===cid)updateConversationLastMessage(content)
      
      // 滚动到底部
      scrollToBottom()
    } else {
      ElMessage.error(res.message || '发送失败')
    }
  } catch (error: any) {
    ElMessage.error(error.message || '发送失败，可再次发送重试')
  } finally { sending.value = false }
}

// 处理图片上传
async function handleImageUpload(e: Event) {
  const target = e.target as HTMLInputElement
  const file = target.files?.[0]
  if (!file || !currentConversation.value || currentConversation.value.canSendRich===false) return
  const imageCid=currentConversation.value.conversationId
  
  if (file.size > 5 * 1024 * 1024) {
    ElMessage.warning('图片大小不能超过5MB')
    return
  }
  
  imageUploading.value = true
  imageUploadProgress.value = 0
  
  try {
    // 上传图片
    const uploadRes = await uploadFile({
      url: '/file/upload-message',
      file,
      onProgress: (percent) => {
        imageUploadProgress.value = percent
      }
    })
    
    if (uploadRes.code === 200 && uploadRes.data?.url) {
      // 发送图片消息
      const res = await request.post('/chat/message/send', {
        conversationId: imageCid,
        messageType: 2,
        content: uploadRes.data.url,
        clientMessageId: crypto.randomUUID()
      })
      
      if (res.code === 200 && res.data) {
        // 使用本地缓存的用户信息
        if(currentConversation.value?.conversationId===imageCid)mergeMessages([res.data])
        void refreshSocial()
        if(currentConversation.value?.conversationId===imageCid)updateConversationLastMessage('[图片]', 2)
        scrollToBottom()
      }
    }
  } catch (error: any) {
    ElMessage.error(error.message || '发送图片失败')
  } finally {
    imageUploading.value = false
    imageUploadProgress.value = 0
  }
  
  target.value = ''
}

type ReadState = { unreadCount: number; lastReadMessageId: string }
const readInFlight = new Set<string>()
const confirmedReadCursors = new Map<string, bigint>()
let readingDisposed = false

function applyReadState(conversationId: string, state: ReadState) {
  if (typeof state.lastReadMessageId === 'string' && /^\d+$/.test(state.lastReadMessageId)) {
    const cursor = BigInt(state.lastReadMessageId)
    if (cursor < (confirmedReadCursors.get(conversationId) ?? 0n)) return
    confirmedReadCursors.set(conversationId, cursor)
  }
  const row = conversations.value.find(c => c.conversationId === conversationId)
  if (row) row.unreadCount = state.unreadCount ?? row.unreadCount
}

async function markAsRead(conversationId: string) {
  const element = messageListRef.value, conv = currentConversation.value
  const owner = localStorage.getItem('userId')
  if (readingDisposed || !owner || owner !== myUserId.value || !element || !conv || conv.conversationId !== conversationId
      || document.hidden || !document.hasFocus() || replyContext.value || (window.innerWidth <= 768 && showConversationList.value)
      || element.scrollHeight - element.scrollTop - element.clientHeight > 45
      || (conv.requestIncoming && conv.requestState === 'PENDING')) return
  const through = messages.value.at(-1)?.messageId
  if (!through || readInFlight.has(conversationId)) return
  const known = BigInt(conv.lastReadMessageId || '0')
  const requested = BigInt(through)
  if (requested <= known || requested <= (confirmedReadCursors.get(conversationId) ?? 0n)) return

  readInFlight.add(conversationId)
  let confirmed = false
  try {
    const { data } = await request.post<ReadState>(`/chat/conversation/${conversationId}/read`, { lastReadMessageId: through })
    if (readingDisposed || owner !== localStorage.getItem('userId') || !data?.lastReadMessageId) return
    applyReadState(conversationId, data)
    confirmed = true
    eventBus.emit('chat:read-confirmed', { conversationId, lastReadMessageId: data.lastReadMessageId })
  } catch { /* Retry on the next visible scroll or focus. */ }
  finally { readInFlight.delete(conversationId) }

  if (confirmed && currentConversation.value?.conversationId === conversationId && messages.value.at(-1)?.messageId !== through) {
    readVisible()
  }
}

function readVisible() {
  void nextTick(() => { if (currentConversation.value) void markAsRead(currentConversation.value.conversationId) })
}
async function refreshSocial(){
  await fetchConversations()
  const cid=currentConversation.value?.conversationId
  if(cid){try{const res=await request.get(`/social/conversations/${cid}`);if(currentConversation.value?.conversationId===cid)Object.assign(currentConversation.value,res.data)}catch{/* Keep history visible while metadata reload is unavailable. */}}
  socialVersion.value++;eventBus.emit('social:updated')
}
async function setPreference(key:string,value:boolean){if(!currentConversation.value||actionBusy.value)return;actionBusy.value=true;const cid=currentConversation.value.conversationId;try{const res=await request.put(`/social/conversations/${cid}/preferences`,{[key]:value});if(currentConversation.value?.conversationId===cid)Object.assign(currentConversation.value,res.data);await refreshSocial()}catch(e){ElMessage.error(e instanceof Error?e.message:'设置失败')}finally{actionBusy.value=false}}
async function editRemark(){if(!currentConversation.value)return;const person=currentConversation.value;try{const result=await ElMessageBox.prompt('备注仅自己可见，最多50字','设置备注',{inputValue:person.remark||'',inputValidator:v=>[...v].length<=50||'最多50字',confirmButtonText:'保存',cancelButtonText:'取消'});await request.put(`/social/relationships/${person.otherUserId}/remark`,{remark:result.value});await refreshSocial()}catch(e){if(e instanceof Error)ElMessage.error(e.message)}}
async function toggleBlock(){if(!currentConversation.value)return;const person=currentConversation.value;try{if(!person.isBlockedByMe)await ElMessageBox.confirm('拉黑后将取消双方关注，并停止接收和发送彼此的私信。解除拉黑不会恢复关注。','拉黑用户',{confirmButtonText:'拉黑',cancelButtonText:'取消'});await request.put(`/social/relationships/${person.otherUserId}/block`,{blocked:!person.isBlockedByMe});await refreshSocial()}catch(e){if(e instanceof Error)ElMessage.error(e.message)}}
async function removeConversation(){if(!currentConversation.value)return;const cid=currentConversation.value.conversationId;try{await request.post(`/chat/conversation/${cid}/delete`);if(currentConversation.value?.conversationId===cid){currentConversation.value=null;showConversationList.value=true;routeOpenedTarget=String(route.query.userId||'')}await refreshSocial()}catch(e){ElMessage.error(e instanceof Error?e.message:'操作失败')}}
async function handleRequest(action:string){if(!currentConversation.value||actionBusy.value)return;actionBusy.value=true;const cid=currentConversation.value.conversationId;try{const res=await request.post(`/social/requests/${cid}/${action}`);if(currentConversation.value?.conversationId===cid)Object.assign(currentConversation.value,res.data);await refreshSocial();if(currentConversation.value?.conversationId!==cid)return;if(action==='decline'){currentConversation.value=null;showConversationList.value=true}else scrollToBottom()}catch(e){ElMessage.error(e instanceof Error?e.message:'操作失败')}finally{actionBusy.value=false}}
async function locateReply(msg:any){const cid=currentConversation.value?.conversationId;if(!cid)return;let index=messages.value.findIndex(m=>m.messageId===msg.replyToMessageId);try{if(index<0){const res=await request.get(`/chat/message/${msg.replyToMessageId}/context`,{params:{conversationId:cid}});if(currentConversation.value?.conversationId!==cid)return;messages.value=[];mergeMessages(res.data.records||[]);lastMessageId.value=messages.value[0]?.messageId||null;hasMoreMessages.value=true;replyContext.value=true;index=messages.value.findIndex(m=>m.messageId===msg.replyToMessageId)}await nextTick();await virtual.scrollToIndex(index)}catch(e){ElMessage.error(e instanceof Error?e.message:'无法定位原消息')}}

// 更新会话最后消息
function updateConversationLastMessage(content: string, messageType: number = 1) {
  if (!currentConversation.value) return
  
  const conv = conversations.value.find(c => c.conversationId === currentConversation.value.conversationId)
  if (conv) {
    // 如果是图片消息，显示[图片]而不是路径
    conv.lastMessage = messageType === 2 ? '[图片]' : content
    conv.lastMessageTime = new Date().toISOString()
    
    // 移动到顶部
    const index = conversations.value.indexOf(conv)
    if (index > 0) {
      conversations.value.splice(index, 1)
      conversations.value.unshift(conv)
    }
  }
}

// 撤回消息
async function recallMessage() {
  if (!contextMenu.value.message) return
  
  try {
    const res = await request.post(`/chat/message/${contextMenu.value.message.messageId}/recall`)
    if (res.code === 200) {
      // 更新本地消息状态
      const msg = messages.value.find(m => m.messageId === contextMenu.value.message.messageId)
      if (msg) {
        msg.status = 1
      }
      // 同步更新左侧会话列表的 lastMessage
      refreshLastMessageAfterRecall()
      ElMessage.success('消息已撤回')
    } else {
      ElMessage.error(res.message || '撤回失败')
    }
  } catch (error: any) {
    ElMessage.error(error.message || '撤回失败')
  }
  
  contextMenu.value.visible = false
}

// 撤回后刷新会话列表的最后一条消息
function refreshLastMessageAfterRecall() {
  if (!currentConversation.value) return
  
  const conv = conversations.value.find(c => c.conversationId === currentConversation.value.conversationId)
  if (conv) {
    conv.lastMessage = '你撤回了一条消息'
  }
}

// 复制消息
function copyMessage() {
  if (!contextMenu.value.message) return
  
  navigator.clipboard.writeText(contextMenu.value.message.content)
  ElMessage.success('已复制到剪贴板')
  contextMenu.value.visible = false
}

// 判断是否可以撤回（2分钟内）
function canRecall(msg: any): boolean {
  if (!msg) return false
  const createTime = new Date(msg.createTime).getTime()
  const now = Date.now()
  return now - createTime < 2 * 60 * 1000
}

// 显示消息右键菜单
function showMessageMenu(e: MouseEvent, msg: any) {
  contextMenu.value = {
    visible: true,
    x: e.clientX,
    y: e.clientY,
    message: msg
  }
}

// 初始化WebSocket
async function initWebSocket(){
  if(stopRealtime)return
  stopRealtime=subscribeChatEvents(data=>{if(data.type==='connected'){void fetchConversations();void catchUpMessages().catch(()=>ElMessage.warning('消息同步失败，请重新打开会话'))}else handleWsMessage(data)})
}

// 处理WebSocket消息
function handleWsMessage(data: any) {
  if (data.type === 'social_update') { void refreshSocial(); return }
  if (data.type === 'message') {
    socialVersion.value++;void fetchConversations()
    // 收到新消息
    if (currentConversation.value && data.conversationId === currentConversation.value.conversationId) {
      // 当前会话的消息
      const el=messageListRef.value,atBottom=!!el && el.scrollHeight-el.scrollTop-el.clientHeight<45
      mergeMessages([data])
      if(atBottom && !replyContext.value)scrollToBottom()
    } else {
      // 其他会话的消息，更新未读数
      const conv = conversations.value.find(c => c.conversationId === data.conversationId)
      if (conv) {
        conv.unreadCount = data.senderId === myUserId.value ? 0 : (conv.unreadCount || 0) + 1
        conv.lastMessage = data.messageType === 2 ? '[图片]' : data.content
        conv.lastMessageTime = data.createTime
        // 将会话移动到顶部
        moveConversationToTop(conv)
      }
    }
  } else if (data.type === 'recall') {
    // 消息撤回
    const msg = messages.value.find(m => m.messageId === data.messageId)
    if (msg) { msg.status = 1 }
    for(const quoted of messages.value)if(quoted.replyToMessageId===data.messageId){quoted.replyToStatus=1;quoted.replyToContent='原消息已撤回'}
    // 同步更新会话列表的 lastMessage
    const conv = conversations.value.find(c => c.conversationId === data.conversationId)
    if (conv) {
      conv.lastMessage = data.senderId === myUserId.value ? '你撤回了一条消息' : '[消息已撤回]'
    }
  } else if (data.type === 'online') {
    // 用户上线
    onlineUsers.value?.add(data.userId)
  } else if (data.type === 'offline') {
    // 用户下线
    onlineUsers.value?.delete(data.userId)
  } else if (data.type === 'online_users') {
    // 初始化在线用户列表
    onlineUsers.value = Array.isArray(data.userIds) ? new Set(data.userIds) : null
  } else if (data.type === 'disconnected') {
    onlineUsers.value = null
  } else if (data.type === 'unread_update') {
    applyReadState(data.conversationId, data)
  }
}

// 将会话移动到列表顶部
function moveConversationToTop(conv: any) {
  const index = conversations.value.indexOf(conv)
  if (index > 0) {
    conversations.value.splice(index, 1)
    conversations.value.unshift(conv)
  }
}

// 滚动到底部
function scrollToBottom() {
  nextTick(() => {
    if (messageListRef.value) {
      messageListRef.value.scrollTop = messageListRef.value.scrollHeight
      readVisible()
    }
  })
}

// 跳转到用户空间
function goToUserSpace(userId: string) {
  router.push(`/user-space/${userId}`)
}

// 预览图片
/** The sender's chat bubble artwork; received messages show it mirrored on the left. */
function bubbleStyle(msg: any) {
  return chatBubbleStyle(msg.senderBubble, msg.senderId !== myUserId.value)
}

function previewImage(url: string, event: MouseEvent) {
  previewTrigger = event.currentTarget as HTMLElement
  previewImageUrl.value = url
  nextTick(() => previewCloseRef.value?.focus())
}

function closeImagePreview() {
  previewImageUrl.value = ''
  nextTick(() => previewTrigger?.focus())
}

// 是否显示时间分隔线
function showTimeDivider(index: number): boolean {
  if (index === 0) return true
  const curr = new Date(messages.value[index].createTime)
  const prev = new Date(messages.value[index - 1].createTime)
  // 超过5分钟显示时间
  return curr.getTime() - prev.getTime() > 5 * 60 * 1000
}

function formatMsgTime(timeStr: string): string {
  if (!timeStr) return ''
  const date = new Date(timeStr)
  return `${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`
}

function formatFullTime(timeStr: string): string {
  if (!timeStr) return ''
  const date = new Date(timeStr)
  const now = new Date()
  const isToday = date.toDateString() === now.toDateString()
  
  if (isToday) {
    return `今天 ${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`
  }
  
  return `${date.getMonth() + 1}月${date.getDate()}日 ${date.getHours().toString().padStart(2, '0')}:${date.getMinutes().toString().padStart(2, '0')}`
}

// 换行
function newLine() {
  messageInput.value += '\n'
}

// 切换表情选择器
function toggleEmojiPicker() {
  showEmojiPicker.value = !showEmojiPicker.value
  if (showEmojiPicker.value) void loadStickerPacks()
}

/** Reloads on every open so packs bought in the shop appear without a page refresh. */
async function loadStickerPacks() {
  try {
    const response = await request.get('/user/space-customization/stickers')
    if (!Array.isArray(response.data)) throw new Error('表情包列表格式异常')
    stickerPacks.value = response.data
    if (currentEmojiTab.value >= emojiTabs.length + stickerPacks.value.length) currentEmojiTab.value = 0
  } catch (error: any) {
    ElMessage.error(error.message || '表情包加载失败')
  }
}

async function sendSticker(pack: SpaceArtwork, item: SpaceArtworkItem) {
  const conversation = currentConversation.value
  if (!conversation || stickerSending.value || conversation.canSendRich === false) return
  const cid = conversation.conversationId
  stickerSending.value = item.key
  try {
    const res = await request.post('/chat/message/send', {
      conversationId: cid, messageType: 4, stickerPackId: pack.artworkId, stickerKey: item.key,
      replyToMessageId: replyTo.value?.messageId, clientMessageId: crypto.randomUUID()
    })
    if (res.code === 200 && res.data) {
      if (currentConversation.value?.conversationId === cid) {
        mergeMessages([res.data])
        replyTo.value = null
        updateConversationLastMessage(res.data.content, 4)
        scrollToBottom()
      }
      showEmojiPicker.value = false
      void refreshSocial()
    } else {
      ElMessage.error(res.message || '发送失败')
    }
  } catch (error: any) {
    ElMessage.error(error.message || '发送表情失败')
  } finally {
    stickerSending.value = ''
  }
}

// 插入表情
function insertEmoji(emoji: string) {
  messageInput.value += emoji
  // 聚焦输入框
  inputRef.value?.focus()
}

// 点击其他区域关闭右键菜单和表情选择器
function closeContextMenu() {
  contextMenu.value.visible = false
  showEmojiPicker.value = false
}

// 监听路由变化
watch(() => route.query.userId, (newUserId) => {
  if (newUserId) {
    const existConv = conversations.value.find(c => c.otherUserId == newUserId)
    if (existConv) {
      selectConversation(existConv)
    } else {
      createConversation(newUserId as string)
    }
  }
})

// 登录弹窗状态
const openAuthDialog = useAuthDialog(() => location.reload())

// 登录过期处理：跳转首页并弹出登录弹窗
function handleAuthExpired() {
  stopRealtime?.();stopRealtime=undefined
  openAuthDialog()
}

onMounted(async () => {
  if (!localStorage.getItem('token')) {
    openAuthDialog()
    return
  }
  
  // 监听登录过期事件
  eventBus.on(EVENT_AUTH_EXPIRED, handleAuthExpired)
  
  // 确保用户信息已缓存（兆底逻辑）
  await ensureUserInfo()
  
  fetchConversations()
  initWebSocket()
  
  // 监听点击事件关闭右键菜单
  document.addEventListener('click', closeContextMenu)
  document.addEventListener('visibilitychange',readVisible);window.addEventListener('focus',readVisible)
})

onUnmounted(() => {
  readingDisposed = true
  // 移除登录过期事件监听
  eventBus.off(EVENT_AUTH_EXPIRED, handleAuthExpired)
  stopRealtime?.();stopRealtime=undefined
  document.removeEventListener('click', closeContextMenu)
  document.removeEventListener('visibilitychange',readVisible);window.removeEventListener('focus',readVisible)
})
</script>

<style scoped src="./Chat.scoped.css"></style>

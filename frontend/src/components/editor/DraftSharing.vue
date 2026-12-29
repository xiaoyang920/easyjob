<template>
  <Teleport to="body">
    <dialog ref="panel" aria-labelledby="share-title" @close="stop" @click.self="panel?.close()">
      <div class="sheet">
        <header>
          <h2 id="share-title">分享文档</h2>
          <button class="icon" aria-label="关闭分享" @click="panel?.close()">
            <X :size="20" />
          </button>
        </header>
        <section class="link-box">
          <div class="line">
            <span class="badge"><Link2 :size="20" /></span>
            <strong>链接访问</strong>
            <select
              aria-label="链接访问范围"
              :value="token ? 'link' : 'private'"
              :disabled="busy || !loaded"
              @change="setAccess"
            >
              <option value="private">仅指定成员</option>
              <option value="link">获得链接的内测成员可阅读</option>
            </select>
          </div>
          <p>
            {{
              token
                ? '链接可转发，仅内测账号登录后可阅读。关闭后，仅单独授权的成员可访问。'
                : '只有下方指定的内测成员能打开链接。你也可以开启链接阅读，再为加入的人单独设置权限。'
            }}
          </p>
          <button class="primary" :disabled="busy || !loaded" @click="copy">
            <Copy :size="16" />复制{{ token ? '分享' : '成员' }}链接
          </button>
          <input
            v-if="manual"
            readonly
            aria-label="手动复制链接"
            :value="link"
            @focus="($event.target as HTMLInputElement).select()"
          />
        </section>
        <h3>单独邀请</h3>
        <form @submit.prevent="change(invitee, newRole)">
          <input
            v-model.trim="invitee"
            required
            pattern="[1-9][0-9]{0,18}"
            inputmode="numeric"
            aria-label="用户 ID"
            placeholder="输入对方的用户 ID"
          />
          <select v-model="newRole" aria-label="新成员权限">
            <option value="VIEWER">可阅读</option>
            <option value="EDITOR">可编辑</option>
          </select>
          <button :disabled="busy || !loaded">添加成员</button>
        </form>
        <h3>
          协作成员 <span>{{ members.length }}</span>
        </h3>
        <div class="list">
          <div
            class="member"
            v-for="member in members"
            :key="member.userId"
            :class="{ targeted: member.userId === target }"
          >
            <span class="badge" aria-hidden="true">{{ Array.from(member.name || '用')[0] }}</span>
            <div class="name">
              <strong>{{ member.name || '用户' }}</strong><small
                >ID {{ member.userId }}{{ member.viaLink ? ' · 通过链接加入' : '' }}</small
              >
            </div>
            <b v-if="member.role === 'OWNER'">作者</b>
            <template v-else>
              <select
                :disabled="busy"
                :aria-label="member.name + '的权限'"
                :value="member.viaLink ? 'LINK' : member.role"
                @change="setRole(member, $event)"
              >
                <option v-if="member.viaLink" disabled value="LINK">链接阅读</option>
                <option value="VIEWER">可阅读</option>
                <option value="EDITOR">可编辑</option>
              </select>
              <button
                class="remove"
                :disabled="busy"
                :aria-label="'移除' + member.name"
                @click="change(member.userId, 'REVOKE')"
              >
                移除
              </button>
            </template>
          </div>
        </div>
        <p v-if="message" role="status" :class="{ error: failed }">{{ message }}</p>
      </div>
    </dialog>
  </Teleport>
</template>
<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Copy, Link2, X } from '@lucide/vue'
import request from '@/utils/request'

type Member = { userId: string; name: string; role: string; viaLink: boolean }
const props = defineProps<{ session: string }>()
const router = useRouter()
const url = '/collab/' + encodeURIComponent(props.session)
const panel = ref<HTMLDialogElement>()
const members = ref<Member[]>([])
const target = ref<string>()
const token = ref(''),
  invitee = ref(''),
  newRole = ref('VIEWER')
const message = ref(''),
  failed = ref(false),
  manual = ref(false)
const busy = ref(false),
  loaded = ref(false)
const link = computed(
  () =>
    location.origin +
    router.resolve({
      name: token.value ? 'CollabInvite' : 'CollabDraft',
      params: { session: props.session },
      hash: token.value ? '#' + token.value : '',
    }).href,
)
let generation = 0,
  timer = 0
function notify(text: string, error = false) {
  message.value = text
  failed.value = error
}
function stop() {
  window.clearInterval(timer)
  generation++
  target.value = undefined
  members.value = []
  token.value = invitee.value = ''
  loaded.value = manual.value = busy.value = false
  newRole.value = 'VIEWER'
  notify('')
}
onBeforeUnmount(stop)
async function refresh(current: number) {
  try {
    const [access, list] = await Promise.all([
      request.get<{ token?: string }>(url + '/sharing'),
      request.get<Member[]>(url + '/members'),
    ])
    if (generation !== current) return
    if (token.value !== (access.data.token || '')) manual.value = false
    token.value = access.data.token || ''
    members.value = list.data
    const focusTarget = !loaded.value && target.value
    loaded.value = true
    if (failed.value) notify('')
    if (focusTarget) {
      await nextTick()
      if (generation !== current || !panel.value?.open) return
      const field = panel.value.querySelector<HTMLSelectElement>('.targeted select')
      if (!field) return notify('该成员已不在当前协作列表中')
      field.scrollIntoView({ block: 'nearest' })
      field.focus({ preventScroll: true })
    }
  } catch (e: any) {
    if (generation !== current) return
    loaded.value = false
    manual.value = false
    notify(e.message, true)
  }
}
function open(user?: string) {
  target.value = user
  panel.value?.showModal()
  scheduleRefresh()
}
function scheduleRefresh() {
  window.clearTimeout(timer)
  const current = ++generation
  async function poll() {
    if (!document.hidden) await refresh(current)
    if (generation === current) timer = window.setTimeout(poll, 5000)
  }
  void poll()
}
defineExpose({ open })
async function update(action: () => Promise<unknown>, success: string) {
  if (busy.value) return
  busy.value = true
  manual.value = false
  window.clearTimeout(timer)
  const current = ++generation
  try {
    await action()
    if (generation !== current) return
    notify(success)
    await refresh(current)
  } catch (e: any) {
    if (generation === current) notify(e.message, true)
  } finally {
    if (generation === current) {
      busy.value = false
      timer = window.setTimeout(scheduleRefresh, 5000)
    }
  }
}
function setAccess(event: Event) {
  const select = event.target as HTMLSelectElement
  const enabled = select.value === 'link'
  select.value = token.value ? 'link' : 'private'
  void update(
    () => request.put(url + '/sharing', { enabled }),
    enabled ? '已开启链接阅读' : '已关闭链接阅读，原分享链接已失效',
  )
}
function setRole(member: Member, event: Event) {
  const select = event.target as HTMLSelectElement
  const role = select.value
  select.value = member.viaLink ? 'LINK' : member.role
  void change(member.userId, role)
}
async function change(user: string, role: string) {
  if (!/^[1-9]\d{0,18}$/.test(user)) return
  await update(
    () => request.put(url + '/members/' + user, { role }),
    role === 'REVOKE' ? '已移除，对方无法通过链接重新加入' : '已单独授权，关闭链接后仍可访问',
  )
  if (!failed.value && user === invitee.value) invitee.value = ''
}
async function copy() {
  try {
    await navigator.clipboard.writeText(link.value)
    notify('链接已复制')
  } catch {
    manual.value = true
    notify('请选中上方链接手动复制')
  }
}
</script>
<style scoped>
dialog {
  width: min(492px, calc(100vw - 24px));
  margin: auto;
  max-width: calc(100vw - 24px);
  padding: 0;
  color: var(--ej-ink);
  background: var(--ej-surface);
  border: 1.5px solid var(--ej-ink);
  border-radius: 22px;
  box-shadow: var(--ej-shadow-lift);
  font: 14px var(--ej-font);
  max-height: 90dvh;
}
dialog::backdrop {
  background: #15141255;
  backdrop-filter: blur(3px);
}
.sheet {
  padding: 22px 24px;
}
header,
.line,
form,
.member,
button,
.badge {
  display: flex;
  align-items: center;
  gap: 10px;
}
header {
  justify-content: space-between;
}
h2 {
  font-size: 21px;
  margin: 0;
}
h3 {
  font-size: 15px;
  margin: 20px 0 10px;
}
h3 span {
  font-size: 13px;
  padding: 1px 7px;
  border-radius: 12px;
  background: var(--ej-canvas);
}
select,
input,
button {
  border: 1px solid var(--ej-line);
  background: var(--ej-surface);
  padding: 8px;
  font: inherit;
  color: inherit;
  border-radius: 10px;
  min-height: 36px;
  box-sizing: border-box;
}
button,
select {
  cursor: pointer;
}
button {
  border-radius: 24px;
  padding: 8px 13px;
  font-weight: 600;
  justify-content: center;
  white-space: nowrap;
}
button:hover,
select:hover {
  border-color: var(--ej-ink);
}
button:disabled,
select:disabled {
  opacity: 0.6;
  cursor: default;
}
input {
  min-width: 0;
  flex: 1;
  width: 100%;
}
.link-box {
  border-radius: 16px;
  border: 1px solid var(--ej-line);
  padding: 14px;
  background: var(--ej-canvas);
  margin-top: 16px;
}
.link-box p {
  margin: 10px 0 14px;
}
.line strong {
  margin-right: auto;
}
p,
small {
  color: var(--ej-muted);
  font-size: 13px;
  line-height: 1.65;
}
p[role='status'] {
  margin: 10px 0 0;
  color: var(--ej-accent);
}
p.error,
.remove {
  color: var(--ej-coral-text);
}
.primary {
  color: var(--ej-on-color);
  background: var(--studio-lime);
  border-color: var(--ej-ink);
  width: 100%;
}
.primary:hover {
  box-shadow: var(--ej-shadow);
}
form button {
  background: var(--ej-ink);
  color: var(--ej-surface);
}
.icon,
.remove {
  background: transparent;
  padding: 5px;
  border-color: transparent;
}
.badge {
  border-radius: 50%;
  width: 34px;
  height: 34px;
  flex: none;
  justify-content: center;
  background: var(--ej-accent-soft);
  font-weight: 650;
}
.member {
  padding: 10px 0;
  border-top: 1px solid var(--ej-hairline);
}
.member.targeted {
  background: var(--ej-accent-soft);
  border-radius: 12px;
}
.member:first-child .badge {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.name {
  flex: 1;
  min-width: 0;
  overflow-wrap: anywhere;
}
small {
  display: block;
  font-size: 12px;
}
.list {
  max-height: 32dvh;
  overflow-y: auto;
}
@media (max-width: 480px) {
  .sheet {
    padding: 16px;
  }
  form,
  .line,
  .member {
    gap: 6px;
  }
  form {
    flex-wrap: wrap;
  }
  form input {
    flex-basis: 100%;
  }
  form button,
  form select {
    flex: 1;
  }
  .line {
    flex-wrap: wrap;
  }
  .line select {
    max-width: 100%;
  }
  .member select {
    padding-inline: 4px;
  }
  .badge {
    width: 28px;
    height: 28px;
  }
}
</style>

<template>
  <el-popover
    ref="menu"
    trigger="click"
    placement="bottom-start"
    :width="268"
    :show-arrow="false"
    :persistent="false"
    popper-class="draft-peer-popover"
    @after-enter="card?.querySelector('button')?.focus({ preventScroll: true })"
  >
    <template #reference>
      <button
        ref="trigger"
        type="button"
        :class="more ? 'more' : 'peer'"
        :style="more ? undefined : { '--peer': peerColor(peers[0].user) }"
        :title="label"
        :aria-label="more ? label : '查看在线成员 ' + label"
        @keydown.esc="close"
      >
        {{ more ? '+' + peers.length : Array.from(label)[0] }}
      </button>
    </template>
    <div ref="card" class="card" @keydown.esc.stop="close">
      <div v-for="peer in peers" :key="peer.user" class="member">
        <div class="identity">
          <span class="badge" :style="{ '--peer': peerColor(peer.user) }" aria-hidden="true">{{
            Array.from(peer.name || peer.user)[0]
          }}</span>
          <div>
            <strong>{{ peer.name || peer.user }}</strong>
            <small>在线 · ID {{ peer.user }}</small>
          </div>
        </div>
        <div class="actions">
          <button type="button" @click="locate(peer.user)">
            <LocateFixed :size="15" />定位光标
          </button>
          <button v-if="canManage" type="button" class="manage" @click="manage(peer.user)">
            <Settings2 :size="15" />管理权限
          </button>
        </div>
      </div>
    </div>
  </el-popover>
</template>
<script setup lang="ts">
import { computed, ref } from 'vue'
import { LocateFixed, Settings2 } from '@lucide/vue'
import { peerColor, type Peer } from '@/collab/presence'

const props = defineProps<{ peers: Peer[]; more?: boolean; canManage: boolean }>()
const emit = defineEmits<{ locate: [user: string]; manage: [user: string] }>()
const menu = ref<{ hide(): void }>()
const trigger = ref<HTMLButtonElement>()
const card = ref<HTMLElement>()
const label = computed(() =>
  props.more
    ? '查看其余 ' + props.peers.length + ' 位在线成员'
    : props.peers[0].name || props.peers[0].user,
)
function locate(user: string) {
  close()
  emit('locate', user)
}
function manage(user: string) {
  close()
  emit('manage', user)
}
function close() {
  menu.value?.hide()
  trigger.value?.focus({ preventScroll: true })
}
</script>
<style scoped>
.peer,
.more,
.badge {
  flex: none;
  display: grid;
  place-items: center;
  border-radius: 50%;
  background: var(--peer);
  color: white;
  border: 0;
  padding: 0;
  width: 28px;
  height: 28px;
  font: 600 12px var(--ej-font);
}
button {
  cursor: pointer;
}
.more {
  background: var(--ej-surface);
  color: var(--ej-ink);
  border: 1px solid var(--ej-line);
  width: auto;
  min-width: 28px;
  padding: 0 5px;
  border-radius: 20px;
}
:is(.peer, .more):is(:hover, :focus-visible, [aria-expanded='true']) {
  outline: 2px solid var(--ej-ink);
  outline-offset: 2px;
}
:global(.el-popover.draft-peer-popover) {
  padding: 0;
  max-width: calc(100vw - 24px);
  background: var(--ej-surface);
  color: var(--ej-ink);
  border: 1px solid var(--ej-ink);
  border-radius: 16px;
  box-shadow: var(--ej-shadow-lift);
}
.card {
  max-height: min(420px, 60dvh);
  overflow-y: auto;
}
.member {
  padding: 14px;
}
.member + .member {
  border-top: 1px solid var(--ej-hairline);
}
.identity,
.actions,
.actions button {
  display: flex;
  align-items: center;
  gap: 8px;
}
.identity {
  overflow-wrap: anywhere;
}
.badge {
  width: 36px;
  height: 36px;
  font-size: 16px;
}
small {
  display: block;
  color: var(--ej-muted);
  font-size: 12px;
}
.actions {
  margin-top: 12px;
}
.actions button {
  flex: 1;
  justify-content: center;
  border: 1px solid var(--ej-ink);
  background: var(--ej-surface);
  color: inherit;
  padding: 7px 0;
  border-radius: 20px;
  font: 600 13px var(--ej-font);
}
.actions .manage {
  background: var(--studio-lime);
  color: var(--ej-on-color);
}
.actions button:hover {
  box-shadow: var(--ej-shadow);
}
</style>

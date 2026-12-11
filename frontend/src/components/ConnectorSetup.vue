<template>
  <ElDialog :model-value="true" :title="connection.name" width="min(480px, 94vw)" class="ej-dialog"
    append-to-body align-center @close="emit('dismiss')">
    <form class="setup-form" :novalidate="isMailbox" autocomplete="off" @submit.prevent="reconnect">
      <template v-if="isMailbox">
        <p class="mail-help mail-guide">
          请先在 QQ 邮箱开启 IMAP/SMTP，并生成授权码。
          <a href="https://help.mail.qq.com/detail/106/985" target="_blank" rel="noopener noreferrer">查看官方步骤</a>
        </p>
        <label>
          <span class="field-label">QQ 邮箱地址<span class="req" aria-hidden="true">*</span></span>
          <input v-model.trim="email" type="email" name="qq-mail-address" autocomplete="off"
            placeholder="yourname@qq.com" maxlength="160" required @input="error = ''">
        </label>
        <label>
          <span class="field-label">邮箱授权码<span class="req" aria-hidden="true">*</span></span>
          <input v-model.trim="token" type="password" name="qq-mail-authorization-code" autocomplete="new-password"
            placeholder="输入 16 位授权码" required @input="error = ''">
        </label>
        <p class="mail-help">请使用 QQ 邮箱「账号与安全」里生成的授权码。发送邮件前需要在聊天里确认。</p>
      </template>
      <label v-else>
        <span class="field-label">{{ connection.authMode === 'api_key' ? 'API Key' : 'Bearer Token' }}<span class="req" aria-hidden="true">*</span></span>
        <input v-model="token" type="password" autocomplete="off" maxlength="2048" required
          :placeholder="connection.authMode === 'api_key' ? '填写密钥内容' : 'Token 或 Bearer …'">
        <small v-if="connection.authMode === 'api_key'">请求头为 {{ connection.authHeader || '连接器配置的名称' }}，这里只填密钥。</small>
        <small v-else>可粘贴纯 Token 或带 Bearer 前缀的值。</small>
      </label>
      <p v-if="error" role="alert" class="form-error">{{ error }}</p>
      <div class="form-actions">
        <ElButton @click="emit('dismiss')">取消</ElButton>
        <ElButton native-type="submit" type="primary" :loading="busy">验证并连接</ElButton>
      </div>
    </form>
  </ElDialog>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import request from '@/utils/request'

const props = defineProps<{ connection: { id: string; name: string; authMode?: string; authHeader?: string | null } }>()
const emit = defineEmits<{ dismiss: []; saved: [] }>()
const email = ref('')
const token = ref('')
const busy = ref(false)
const error = ref('')
const isMailbox = computed(() => props.connection.authMode === 'mail_code')

async function reconnect() {
  if (busy.value) return
  error.value = ''
  if (isMailbox.value && !/^[a-z0-9_][a-z0-9_.-]*@qq\.com$/i.test(email.value)) {
    error.value = '请输入完整的 QQ 邮箱地址，例如 yourname@qq.com。'
    return
  }
  if (isMailbox.value && !/^[a-zA-Z0-9]{16}$/.test(token.value)) {
    error.value = '请输入 QQ 邮箱生成的 16 位授权码。'
    return
  }
  busy.value = true
  try {
    const body = isMailbox.value ? { email: email.value.toLowerCase(), code: token.value } : { token: token.value }
    await request.put('/agent/plugins/' + props.connection.id + '/connection', body, { timeout: 45000 })
    token.value = ''
    emit('saved')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '连接器操作失败'
  } finally {
    busy.value = false
  }
}
</script>

<style scoped>
.mail-help { margin: 0; font-size: 12.5px; line-height: 1.55; color: var(--ej-muted); }
.mail-guide { padding: 10px 13px; border-radius: 12px; background: color-mix(in srgb, var(--ej-canvas) 75%, var(--ej-surface)); border: 1px solid var(--ej-hairline); }
.mail-help a { color: var(--ej-accent); font-weight: 600; text-decoration: none; }
.mail-help a:hover { text-decoration: underline; }

.setup-form {
  display: grid;
  gap: 16px;
}

.setup-form label {
  display: grid;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--ej-ink);
}

.field-label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.req {
  color: var(--ej-coral-text);
  font-weight: 700;
  line-height: 1;
}

.setup-form input {
  box-sizing: border-box;
  width: 100%;
  padding: 10px 12px;
  border-radius: 12px;
  color: var(--ej-ink);
  background: var(--ej-canvas);
  border: 1px solid var(--ej-line);
  font: inherit;
  font-weight: 400;
  transition: border-color 160ms ease, background 160ms ease, box-shadow 160ms ease;
}

.setup-form input:focus {
  outline: none;
  background: var(--ej-surface);
  border-color: var(--ej-ink);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--ej-accent) 14%, transparent);
}

.setup-form input:user-invalid {
  border-color: color-mix(in srgb, var(--ej-coral-text) 60%, var(--ej-line));
}

.setup-form small {
  font-size: 12px;
  font-weight: 400;
  line-height: 1.5;
  color: var(--ej-muted);
}

.form-error {
  margin: 0;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
  background: color-mix(in srgb, #f7ded5 var(--ej-tint), var(--ej-surface));
  border: 1px solid color-mix(in srgb, var(--ej-coral-text) 40%, var(--ej-line));
  color: var(--ej-coral-text);
}

.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 2px;
}
</style>

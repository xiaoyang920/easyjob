<template>
  <el-dialog v-model="visible" title="" width="min(420px, 92vw)" class="modern-dialog ej-dialog" append-to-body destroy-on-close>
    <LoginForm v-if="session.dialog === 'login'" @success="session.completeDialog()" @switchToRegister="session.switchDialog('register')" />
    <RegisterForm v-else-if="session.dialog === 'register'" @success="session.completeDialog()" @switchToLogin="session.switchDialog('login')" />
  </el-dialog>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import LoginForm from './LoginForm.vue'
import RegisterForm from './RegisterForm.vue'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
const visible = computed({
  get: () => session.dialog !== null,
  set: value => { if (!value) session.closeDialog() },
})
</script>

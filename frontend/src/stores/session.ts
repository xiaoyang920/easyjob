import { defineStore } from 'pinia'
import { ref } from 'vue'

export type AuthDialogMode = 'login' | 'register'

export const useSessionStore = defineStore('session', () => {
  const signedIn = ref(false)
  const userId = ref('')
  const dialog = ref<AuthDialogMode | null>(null)
  let owner: symbol | undefined
  let onSuccess: ((mode: AuthDialogMode) => void) | undefined

  function refresh() {
    const id = localStorage.getItem('userId') || ''
    signedIn.value = Boolean(id && localStorage.getItem('token'))
    userId.value = signedIn.value ? id : ''
  }

  function openDialog(mode: AuthDialogMode, caller: symbol, callback?: (mode: AuthDialogMode) => void) {
    owner = caller
    onSuccess = callback
    dialog.value = mode
  }

  function switchDialog(mode: AuthDialogMode) {
    if (dialog.value) dialog.value = mode
  }

  function closeDialog(caller?: symbol) {
    if (caller && caller !== owner) return
    owner = undefined
    onSuccess = undefined
    dialog.value = null
  }

  function completeDialog() {
    const mode = dialog.value
    const callback = onSuccess
    closeDialog()
    if (mode) callback?.(mode)
  }

  return { signedIn, userId, dialog, refresh, openDialog, switchDialog, closeDialog, completeDialog }
})

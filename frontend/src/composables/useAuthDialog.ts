import { onScopeDispose } from 'vue'
import { useSessionStore, type AuthDialogMode } from '@/stores/session'

export function useAuthDialog(onSuccess?: (mode: AuthDialogMode) => void) {
  const session = useSessionStore()
  const owner = Symbol('auth dialog caller')
  onScopeDispose(() => session.closeDialog(owner))
  return (mode: AuthDialogMode = 'login') => session.openDialog(mode, owner, onSuccess)
}

import { defineStore } from 'pinia'

export const useSessionStore = defineStore('session', {
  state: () => ({ signedIn: false, userId: '' }),
  actions: {
    refresh() {
      const userId = localStorage.getItem('userId') || ''
      this.signedIn = Boolean(userId && localStorage.getItem('token'))
      this.userId = this.signedIn ? userId : ''
    }
  }
})

import { onUnmounted } from 'vue'
import { ensureAccessToken, openAuthenticatedSocket } from '@/utils/authSession'

export function useArticleChatSocket(articleId: string, onMessage: (message: any) => void) {
  let socket: WebSocket | null = null
  let heartbeat: number | undefined
  let reconnect: number | undefined
  let reconnectFailures = 0
  let generation = 0
  let disposed = false

  function disconnect() {
    generation++
    reconnectFailures = 0
    window.clearTimeout(reconnect)
    window.clearInterval(heartbeat)
    reconnect = undefined
    heartbeat = undefined
    const previous = socket
    socket = null
    previous?.close()
  }

  async function connect() {
    if (disposed || socket || reconnect !== undefined) return
    const attempt = generation
    const owner = localStorage.getItem('userId')
    let token: string | null
    try { token = await ensureAccessToken() } catch { return }
    if (!token || socket || disposed || attempt !== generation || owner !== localStorage.getItem('userId')) return

    const connection = openAuthenticatedSocket('/ws/article', token)
    let openedAt: number | undefined
    socket = connection
    connection.onopen = () => {
      if (socket !== connection) return
      openedAt = Date.now()
      connection.send(JSON.stringify({ type: 'join_article', articleId }))
      heartbeat = window.setInterval(() => {
        if (connection.readyState === WebSocket.OPEN) connection.send('{"type":"ping"}')
      }, 30000)
    }
    connection.onmessage = event => {
      if (socket !== connection || typeof event.data !== 'string') return
      let data
      try { data = JSON.parse(event.data) } catch { return }
      if (!data || data.articleId !== articleId) return
      if (data.type === 'article_users_update' && Array.isArray(data.users)) onMessage(data)
      if (data.type === 'article_chat_message' && typeof data.content === 'string') onMessage(data)
    }
    connection.onclose = event => {
      if (socket !== connection) return
      socket = null
      window.clearInterval(heartbeat)
      heartbeat = undefined
      if (disposed || event.code === 1008 || owner !== localStorage.getItem('userId')) return
      if (openedAt !== undefined && Date.now() - openedAt >= 30_000) reconnectFailures = 0
      const delay = Math.min(30_000, 3_000 * 2 ** Math.min(reconnectFailures++, 4))
      reconnect = window.setTimeout(() => {
        reconnect = undefined
        void connect()
      }, delay)
    }
    connection.onerror = () => connection.close()
  }

  function send(content: string) {
    if (socket?.readyState !== WebSocket.OPEN) return false
    socket.send(JSON.stringify({ type: 'article_chat_message', articleId, content }))
    return true
  }

  onUnmounted(() => {
    disposed = true
    disconnect()
  })
  return { connect, disconnect, send }
}

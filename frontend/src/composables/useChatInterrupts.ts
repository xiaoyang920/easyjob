import { ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import * as agentApi from '@/services/agent'
import { approvalRecovery } from '@/utils/approvalRecovery'
import { createAgentState, setRunStatus } from '@/utils/agentStream'
import { beginChatOperation, type ChatSession } from '@/utils/chatSessions'
import { draftEditError } from '@/utils/draftEdit'
import type { ChatMessage, SelectedImage } from '@/utils/chatMessage'

type Session = ChatSession<ChatMessage, SelectedImage>

export function isBrowserInterrupt(kind: unknown) {
  return kind === 'browser_takeover' || kind === 'browser_authorization'
}

export function useChatInterrupts(options: {
  currentSession: () => Session
  active: () => boolean
  scrollToBottom: (force: boolean) => void
  reconnectActiveRun: (session: Session) => Promise<void>
  consumeAgentStream: (response: Response, message: ChatMessage, session: Session) => Promise<void>
  finishSession: (session: Session, operation: number) => void
  browserRefreshKey: Ref<number>
}) {
  const { currentSession, active, scrollToBottom, reconnectActiveRun, consumeAgentStream, finishSession, browserRefreshKey } = options
  const browserCardBusy = ref(false)
  const ensureAgent = (msg: ChatMessage) => msg.agent ||= createAgentState()

  type Decisions = Record<string, 'approve' | 'reject'>

  async function handleResume(action: string, msg: ChatMessage, decisions?: Decisions) {
    const session = currentSession()
    if (!session.conversationId || session.resuming || session.loading || session.cancelling) return
    if (!session.messages.includes(msg)) return
    if (action !== 'reject' && msg.editedDraft) {
      const error = draftEditError(msg.editedDraft)
      if (error) { ElMessage.warning(error); return }
    }
    session.resuming = true
    const preview = { content: msg.content, isDraft: msg.isDraft, interrupted: msg.interrupted }
    const approvalConversation = session.conversationId
    const approvalRun = msg.interruptPayload?.runId
    const approvalHash = msg.interruptPayload?.draftHash
    msg.approvalNotice = ''

    // ─── 就地覆盖模式 ───
    // 不新建 assistant 消息，直接在当前这条 interrupt 气泡上更新：
    //   - 隐藏审批按钮
    //   - 撕掉"草稿预览"徽章
    //   - 清空旧 draft 内容，让 resume 流式 content += 时从空串开始拼
    // 这样"同一个气泡状态流转"，切会话回来也能和后端 ai_message 表一一对应
    msg.interrupted = false
    msg.isDraft = false
    msg.content = ''
    if (msg.agent) setRunStatus(msg.agent, 'working')

    const operation = beginChatOperation(session)
    session.liveMessages = [msg]
    if (currentSession() === session) scrollToBottom(true)

    try {
      await streamResume(action, msg, session, decisions)
    } catch (error: any) {
      if (error.name === 'AbortError' || !active()) return
      Object.assign(msg, preview)
      try {
        if (!approvalRun) throw new Error('审批运行缺失')
        const response = await agentApi.getAgentRun(approvalRun)
        if (!active() || session.operation !== operation || session.conversationId !== approvalConversation) return
        const recovered = approvalRecovery(response.data)
        msg.interrupted = recovered.interrupted
        msg.approvalNotice = recovered.notice
        setRunStatus(ensureAgent(msg), recovered.status)
        if (recovered.articleId) msg.draftArticleId = recovered.articleId
        if (recovered.payload) {
          if (recovered.payload.draftHash !== approvalHash && msg.editedDraft) {
            msg.draftBackup = msg.editedDraft
            msg.editedDraft = undefined
            msg.approvalNotice += ' 预览版本已变化，旧的手动修改已单独保留，可复制后合并到新版。'
          }
          msg.interruptPayload = recovered.payload
          msg.citations = recovered.payload.citations || msg.citations || []
          if (recovered.payload.draft) msg.content = recovered.payload.draft
        }
        if (recovered.status === 'working') {
          session.abortController = new AbortController()
          const events = await agentApi.followRunEvents(approvalRun, session.abortController.signal)
          await consumeAgentStream(events, msg, session)
        }
        if (error.name !== 'AbortError' && recovered.status !== 'working') {
          if (recovered.status === 'complete') ElMessage.success(recovered.notice)
          else ElMessage.warning(recovered.notice)
        }
      } catch {
        if (!active() || session.operation !== operation) return
        msg.interrupted = false
        msg.approvalNotice = '暂时无法核对审批状态，预览已保留。请重新加载会话后再操作。'
        if (session.conversationId === approvalConversation) setRunStatus(ensureAgent(msg), 'error')
        if (error.name !== 'AbortError') ElMessage.error(msg.approvalNotice)
      }
    } finally {
      finishSession(session, operation)
    }
  }

  // SSE 流式 resume
  async function streamResume(action: string, msg: ChatMessage, session: Session, decisions?: Decisions) {
    session.abortController = new AbortController()

    const response = await agentApi.resumeChatStream({
      conversationId: session.conversationId,
      action,
      runId: msg.interruptPayload?.runId,
      draftHash: msg.interruptPayload?.draftHash,
      approvalId: msg.interruptPayload?.approvalId,
      decisions,
      editedDraft: action === 'reject' ? undefined : msg.editedDraft,
    }, session.abortController.signal)

    await consumeAgentStream(response, msg, session)
  }

  async function focusPausedBrowser(msg: ChatMessage) {
    const conversationId = currentSession().conversationId
    if (!conversationId || !msg.interruptPayload?.browserSessionId || browserCardBusy.value) return
    browserCardBusy.value = true
    try {
      await agentApi.focusBrowser(conversationId, msg.interruptPayload.browserSessionId)
    } catch (error: any) {
      ElMessage.warning(error.message || '无法打开任务页')
    } finally { browserCardBusy.value = false }
  }

  async function resumePausedBrowser(msg: ChatMessage, decision?: 'allow' | 'deny') {
    const session = currentSession()
    const payload = msg.interruptPayload
    if (!session.conversationId || !payload?.pauseId || session.loading || session.resuming || browserCardBusy.value) return
    session.resuming = true
    const operation = beginChatOperation(session)
    session.abortController = new AbortController()
    session.liveMessages = [msg]
    try {
      const response = await agentApi.resumeBrowserStream({
        conversationId: session.conversationId, runId: payload.runId, pauseId: payload.pauseId, decision,
      }, session.abortController.signal)
      if (!response.ok) {
        const error = await response.json().catch(() => null)
        throw new Error(error?.msg || error?.message || '无法继续浏览器任务')
      }
      if (!active() || session.operation !== operation) return
      msg.interrupted = false
      msg.interruptPayload = undefined
      msg.content = ''
      setRunStatus(ensureAgent(msg), 'working')
      await consumeAgentStream(response, msg, session)
    } catch (error: any) {
      if (error.name === 'AbortError' || !active()) return
      ElMessage.warning(error.message || '无法继续浏览器任务')
      session.abortController = null
      await reconnectActiveRun(session).catch(() => {})
    } finally { browserRefreshKey.value++; finishSession(session, operation) }
  }

  async function endPausedBrowser(msg: ChatMessage) {
    const cid = currentSession().conversationId
    if (!cid || !msg.interruptPayload?.runId || browserCardBusy.value) return
    browserCardBusy.value = true
    try {
      const response = await agentApi.cancelAgentRun(cid, msg.interruptPayload.runId)
      if (['cancelled', 'failed', 'expired'].includes(response.data?.status)) {
        msg.interrupted = false
        msg.interruptPayload = undefined
        msg.content = '浏览器任务已结束。'
        setRunStatus(ensureAgent(msg), 'cancelled')
      }
    } catch (error: any) {
      ElMessage.warning(error.message || '暂时无法结束任务')
    } finally { browserCardBusy.value = false }
  }

  return { browserCardBusy, handleResume, focusPausedBrowser, resumePausedBrowser, endPausedBrowser }
}

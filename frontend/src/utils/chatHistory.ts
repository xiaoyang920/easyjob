import * as agentApi from '@/services/agent'
import { historyPage, mergeHistory } from './historyPaging.ts'
import { restoreAgentState } from './agentStream.ts'
import { parseEditorProposals } from './editorTools.ts'
import { readWritingMessage, writingQuestionPreview } from './writingReferences.ts'
import type { ChatSession } from './chatSessions'
import type { ChatMessage, SelectedImage } from './chatMessage'

type Session = ChatSession<ChatMessage, SelectedImage>

export async function loadQuestionIndex(session: Session, active: () => boolean) {
  if (!session.conversationId) return
  const version = ++session.questionVersion
  let after: string | undefined, snapshot: string | undefined
  const items: Session['questionIndex'] = []
  try {
    do {
      const response = await agentApi.getConversationQuestions(session.conversationId, { limit: 200, after, snapshot })
      if (!active() || version !== session.questionVersion) return
      if (Array.isArray(response.data)) return // Older server compatibility.
      if (response.code !== 200 || !Array.isArray(response.data?.items)) throw new Error('提问导航加载失败')
      items.push(...response.data.items.map((item: Session['questionIndex'][number]) => ({ ...item, question: writingQuestionPreview(item.question) })))
      if (!response.data.hasMore) break
      const next = response.data.nextCursor
      if (!next || next === after) throw new Error('提问导航游标无效')
      after = next; snapshot = response.data.snapshot
    } while (true)
    session.questionIndex = items
    session.questionIndexFailed = false
  } catch {
    if (active() && version === session.questionVersion) session.questionIndexFailed = true
  }
}

// Keep the reactive objects used by the stream reader when replacing a window.
function retainLiveMessages(session: Session, incoming: ChatMessage[], latest: boolean) {
  if (!session.loading || !session.liveMessages.length) return incoming
  const user = session.liveMessages.find(m => m.role === 'user')
  const answer = session.liveMessages.find(m => m.role === 'assistant')
  const turnId = user?.messageId || answer?.turnId
  if (!latest && !incoming.some(m => turnId && m.turnId === turnId)) return incoming
  for (const live of session.liveMessages) {
    const index = incoming.findIndex(m => m.itemId === live.itemId ||
      (live.messageId && m.messageId === live.messageId) ||
      (live.role === 'assistant' && m.role === 'assistant' &&
        ((live.runId && (m.runId === live.runId || m.interruptPayload?.runId === live.runId)) || (turnId && m.turnId === turnId))))
    if (index >= 0) incoming[index] = live
    else incoming.push(live)
  }
  return incoming
}

export async function loadHistoryWindow(session: Session, active: () => boolean, params: Record<string, string> = {}, mode: 'replace' | 'older' | 'newer' = 'replace') {
  if (!session.conversationId) return false
  const version = ++session.historyVersion
  session.historyBusy = true
  try {
    const response = await agentApi.getConversationMessages(session.conversationId, { limit: 20, ...params })
    if (!active() || version !== session.historyVersion) return false
    if (response.code !== 200) throw new Error('加载历史消息失败')
    const page = historyPage(response.data)
    const incoming = page.items.map(toChatMessage)
    if (mode === 'replace') {
      session.messages = retainLiveMessages(session, incoming, !page.hasNewer)
      const { items: _, ...window } = page
      session.historyWindow = window
    } else {
      session.messages = mergeHistory(session.messages, incoming, mode === 'older')
      if (mode === 'older') Object.assign(session.historyWindow, { beforeCursor: page.beforeCursor, hasOlder: page.hasOlder })
      else Object.assign(session.historyWindow, { afterCursor: page.afterCursor, hasNewer: page.hasNewer })
    }
    session.historyLoaded = true
    return true
  } finally {
    if (version === session.historyVersion) session.historyBusy = false
  }
}

export function toChatMessage(msg: any): ChatMessage {
  const content = msg.role === 'user' ? readWritingMessage(msg.content || '') : { content: msg.content || '' }
  return {
    role: msg.role, content: content.content,
    writingReferences: 'references' in content && content.references ? content.references : 'reference' in content && content.reference ? [content.reference] : undefined,
    itemId: msg.itemId || (msg.messageId ? `message:${msg.messageId}` : msg.runId ? `run:${msg.runId}` : crypto.randomUUID()),
    messageId: msg.messageId, turnId: msg.turnId,
    runId: msg.runId, recoverable: !!msg.recoverable, agent: restoreAgentState(msg),
    runGeneration: msg.runGeneration,
    image: msg.imagePaths?.length ? `/uploads/${msg.imagePaths[0]}` : null,
    articles: msg.articleCards || [], citations: msg.citations || [],
    editorEdits: parseEditorProposals(msg.editorEdits),
    interrupted: msg.interrupted || false, interruptPayload: msg.interruptPayload,
    isDraft: msg.isDraft || false, draftArticleId: msg.draftArticleId || undefined,
    draftTitle: msg.draftTitle || '', draftRevision: ''
  }
}

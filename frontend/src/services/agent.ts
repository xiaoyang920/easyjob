import request from '@/utils/request'
import { authenticatedFetch } from '@/utils/authSession'
import { uploadFile } from '@/utils/upload'
import type { ConversationScope } from '@/utils/conversationScope'
import type { EditorSnapshot } from '@/utils/editorTools'
import type { DraftEdit } from '@/utils/draftEdit'

export type ModelProvider = 'deepseek' | 'gemini' | 'gemini-neon'
export type ThinkingLevel = 'low' | 'medium' | 'high' | 'xhigh'
export type ChatModel = {
  provider: ModelProvider
  label: string
  thinkingLevels?: ThinkingLevel[]
  defaultThinkingLevel?: ThinkingLevel | null
}

const conversationUrl = (id: string) => '/agent/conversations/' + encodeURIComponent(id)
const runUrl = (id: string) => '/agent/runs/' + encodeURIComponent(id)

export async function getChatModels(): Promise<{ data: { models: ChatModel[]; defaultProvider: ModelProvider | null; webSearchAvailable?: boolean } }> {
  return request.get('/agent/models')
}

export function getConversation(id: string) { return request.get(conversationUrl(id)) }
export function listConversations(params: { scope: ConversationScope; limit: number; writingArticleId?: string | null; originArticleId?: string }) {
  return request.get('/agent/conversations', { params })
}
export function listConversationLibrary(params: { scope: ConversationScope; keyword: string; page: number; size: number }) {
  return request.get('/agent/library', { params })
}
export function updateConversation(id: string, edit: Record<string, unknown>) { return request.patch(conversationUrl(id), edit) }
export function deleteConversation(id: string) { return request.delete(conversationUrl(id)) }
export function bindWritingContext(id: string, articleId: string | null) {
  return request.put(conversationUrl(id) + '/writing-context', { articleId })
}
export function getConversationMessages(id: string, params: { limit: number; before?: string; after?: string; around?: string }) {
  return request.get(conversationUrl(id) + '/messages', { params })
}
export function getConversationQuestions(id: string, params: { limit: number; after?: string; snapshot?: string }) {
  return request.get(conversationUrl(id) + '/questions', { params })
}
export function getConversationRun(id: string) { return request.get(conversationUrl(id) + '/run') }
export function getAgentRun(id: string) { return request.get(runUrl(id)) }
export function reportDeliveryMetrics(id: string, firstAnswerMs: number) {
  return request.post(runUrl(id) + '/delivery-metrics', { firstAnswerMs })
}
export function cancelAgentRun(conversationId: string, runId?: string) {
  return request.post('/agent/chat/' + encodeURIComponent(conversationId) + '/cancel', null, { params: { runId } })
}
export function focusBrowser(conversationId: string, sessionId: string) {
  return request.post('/agent/browser/focus', { conversationId, sessionId })
}

function openAgentStream(path: string, signal: AbortSignal, method = 'GET', body?: object) {
  return authenticatedFetch('/api' + path, {
    method, signal,
    headers: body ? { 'Content-Type': 'application/json', Accept: 'text/event-stream' } : { Accept: 'text/event-stream' },
    body: body && JSON.stringify(body),
  })
}

export type ChatRequest = {
  requestId: string
  message: string
  conversationId: string | null
  modelProvider?: ModelProvider
  thinkingLevel?: ThinkingLevel
  allowWeb?: boolean
  editorContext?: EditorSnapshot
  browserOnDemand?: boolean
  browserPresenceId?: string
  writingContext?: { article_id: string | null }
  originArticleId?: string
  imagePaths?: string[]
}
export function startChatStream(body: ChatRequest, signal: AbortSignal) {
  return openAgentStream('/agent/chat/stream', signal, 'POST', body)
}

export function followRunEvents(runId: string, signal: AbortSignal, after = '0') {
  return openAgentStream(runUrl(runId) + '/events?' + new URLSearchParams({ after }), signal)
}
export function recoverRun(runId: string, signal: AbortSignal) {
  return openAgentStream(runUrl(runId) + '/recover', signal, 'POST')
}
export function resumeChatStream(body: { conversationId: string | null; action: string; runId?: string; draftHash?: string; approvalId?: string; decisions?: Record<string, 'approve' | 'reject'>; editedDraft?: DraftEdit }, signal: AbortSignal) {
  return openAgentStream('/agent/chat/resume/stream', signal, 'POST', body)
}
export function resumeBrowserStream(body: { conversationId: string; runId?: string; pauseId: string; decision?: 'allow' | 'deny' }, signal: AbortSignal) {
  const path = body.decision ? '/agent/browser/authorization/stream' : '/agent/browser/resume/stream'
  return openAgentStream(path, signal, 'POST', body)
}

export function uploadChatImage(file: File, onProgress: (percent: number) => void) {
  return uploadFile<{ path: string }>({ url: '/file/upload-ai-chat', file, onProgress })
}

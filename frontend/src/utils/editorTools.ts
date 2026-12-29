import { renderEditorMarkdown } from './aiMarkdown.ts'
import { safeHtml } from './safeHtml.ts'
import { draftBodyHtml, type SourceLink } from './citationLinks.ts'

export interface EditorSnapshot {
  document_id: string; snapshot_id: string; title: string; summary: string
  content: string; content_complete: boolean; selection: string; body_replaceable?: boolean
  content_format: 'html' | 'text'
  collaboration?: { version: number; hash: string; code_block: boolean }
}
export interface EditorProposal {
  id: string; documentId: string; snapshotId: string; target: 'title' | 'summary' | 'body' | 'selection'
  before: string; after: string; explanation: string; format: 'markdown' | 'text'
  citations?: SourceLink[]
  batchIds?: string[]
}
export type EditOutcome = { ok: boolean; message: string; retryable?: boolean }
export function editorSnapshotContent(html: string, text: string) {
  const useHtml = html.length <= 32000
  const content = useHtml ? html : text
  return { content: content.slice(0, 32000), content_format: useHtml ? 'html' as const : 'text' as const,
    content_complete: content.length <= 32000 && !/<(?:video|audio|iframe)\b/i.test(html), body_replaceable: useHtml }
}
export function parseEditorProposals(value: unknown): EditorProposal[] {
  if (!Array.isArray(value) || !value.length || value.length > 3) return []
  const proposals = value.filter((p): p is EditorProposal => !!p && ['title', 'summary', 'body', 'selection'].includes(p.target)
    && ['id', 'documentId', 'snapshotId', 'before', 'after', 'explanation'].every(k => typeof p[k] === 'string')
    && /^[a-f0-9]{64}$/.test(p.id) && /^[a-f0-9-]{36}$/i.test(p.snapshotId) && /^[a-f0-9-]{36}$/i.test(p.documentId)
    && p.before.length <= 32000 && p.after.trim().length > 0 && p.after.length <= 16000 && p.explanation.length <= 500
    && (p.target === 'body' ? p.format === 'markdown' : p.format === 'text')
    && (p.target !== 'title' || p.after.trim().length <= 100)
    && (p.target !== 'summary' || p.after.trim().length <= 500))
  const first = proposals[0]
  const targets = new Set(proposals.map(p => p.target))
  const batchIds = proposals.map(p => p.id)
  if (!first || proposals.length !== value.length || targets.size !== proposals.length
      || new Set(batchIds).size !== proposals.length || (targets.has('body') && targets.has('selection'))
      || proposals.some(p => p.snapshotId !== first.snapshotId || p.documentId !== first.documentId)) return []
  return proposals.map(p => ({ ...p, batchIds, citations: Array.isArray(p.citations) ? p.citations.filter(s => s && typeof s.id === 'string' && s.id.length <= 200).slice(0, 32).map(s => ({ id: s.id })) : [] }))
}
export function editorReplacementHtml(markdown: string, citations: SourceLink[] = []) {
  return draftBodyHtml(safeHtml(renderEditorMarkdown(markdown)), citations)
}

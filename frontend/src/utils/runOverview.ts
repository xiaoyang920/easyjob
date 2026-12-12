export type RunStatus = 'running' | 'awaiting_approval' | 'awaiting_browser_resume' | 'succeeded' | 'failed' | 'expired' | 'cancelled'
export type RunScope = 'general' | 'article' | 'writing'
export interface RunSummary { runId: string; conversationId: string; title: string | null; status: RunStatus; updatedAt: string; scope?: RunScope; generation?: number }
export interface RunNotice extends RunSummary { unread: boolean }
export interface RunSnapshot { items: RunNotice[]; syncedAt: string }
export interface RunReadReceipt { runId: string; status?: RunStatus; updatedAt?: string; generation?: number; seenAt: number }
const activeStatuses = ['running', 'awaiting_approval', 'awaiting_browser_resume']
const statuses: RunStatus[] = ['running', 'awaiting_approval', 'awaiting_browser_resume', 'succeeded', 'failed', 'expired', 'cancelled']
export function validRun(value: any): value is RunSummary {
  return value && typeof value.runId === 'string' && typeof value.conversationId === 'string'
    && (typeof value.title === 'string' || value.title === null) && typeof value.updatedAt === 'string' && statuses.includes(value.status)
    && (value.scope === undefined || ['general', 'article', 'writing'].includes(value.scope))
    && (value.generation === undefined || (Number.isInteger(value.generation) && value.generation >= 0))
}
export function mergeRunOverview(previous: RunSnapshot, incoming: RunSummary[], serverTime: string): RunSnapshot {
  const known = new Map(previous.items.map(item => [item.conversationId, item]))
  return { syncedAt: serverTime, items: incoming.filter(validRun).map(item => {
    const old = known.get(item.conversationId)
    const terminal = !activeStatuses.includes(item.status)
    const changed = old?.runId !== item.runId || old?.status !== item.status || old?.updatedAt !== item.updatedAt
      || (old?.generation || 0) !== (item.generation || 0)
    // First-time visits do not flag every old answer as unread. Tracked active
    // runs that finished while the page was closed still create a notification.
    const recent = !!previous.syncedAt && Date.parse(item.updatedAt) > Date.parse(previous.syncedAt)
    return { ...item, unread: terminal && ((changed && (!!old || recent)) || (!changed && !!old?.unread)) }
  }) }
}
export function readReceiptMatches(receipt: RunReadReceipt | undefined, item: RunSummary): boolean {
  return !!receipt && receipt.runId === item.runId && !activeStatuses.includes(item.status)
    && (receipt.generation || 0) === (item.generation || 0)
    && (!receipt.status || receipt.status === item.status) && (!receipt.updatedAt || receipt.updatedAt === item.updatedAt)
}
export function runCategory(item: RunSummary): string {
  return item.scope === 'writing' ? '草稿写作' : item.scope === 'article' ? '文章问答' : '普通聊天'
}
const runStatusLabels: Record<RunStatus, string> = {
  running: '正在生成', awaiting_approval: '等待确认', awaiting_browser_resume: '等待浏览器确认',
  succeeded: '已完成', failed: '生成失败', expired: '已超时', cancelled: '已停止',
}
export function runStatusLabel(item: RunSummary): string {
  return runStatusLabels[item.status]
}
export function runLabel(item?: RunNotice): string {
  if (!item) return ''
  if (activeStatuses.includes(item.status)) return runStatusLabel(item)
  if (!item.unread) return ''
  return item.status === 'succeeded' ? '有新回复' : item.status === 'cancelled' ? '已停止' : '生成中断'
}

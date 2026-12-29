import { traceErrorMessage, traceIdFrom } from './traceId.ts'

export type ActivityStatus = 'pending' | 'active' | 'done' | 'no_match' | 'paused' | 'error'
export type RunStatus = 'working' | 'complete' | 'awaiting' | 'cancelled' | 'error'

export interface AgentActivityItem {
  id: string
  label: string
  status: ActivityStatus
  detail?: string
  target?: string
  actor?: string
  taskId?: string
  startedAt?: number
  finishedAt?: number
}

export interface AgentPlanTask {
  id: string
  label: string
  role: string
  stage: number
  status: ActivityStatus
}

type AgentTimelineEntry =
  | { kind: 'activity'; id: string }
  | { kind: 'plan'; id: string; taskIds: string[] }
  | { kind: 'commentary'; id: string; text: string }
  | { kind: 'result'; id: string; text: string; taskId?: string }

export interface AgentStreamState {
  status: RunStatus
  startedAt?: number
  finishedAt?: number
  richEvents: boolean
  commentary: string[]
  activities: AgentActivityItem[]
  plan: AgentPlanTask[]
  timeline: AgentTimelineEntry[]
  answerRound: number
  answerSequence: number
  answerReceiving: boolean
}

export function createAgentState(): AgentStreamState {
  return { status: 'working', startedAt: Date.now(), richEvents: false, commentary: [],
    activities: [], plan: [], timeline: [], answerRound: 0, answerSequence: 0, answerReceiving: false }
}

export function deliveryReviewWarning(state: AgentStreamState): string | undefined {
  if (state.status !== 'complete') return undefined
  const review = state.activities.filter(item => item.id.endsWith('/grounding')).at(-1)
  if (review?.status !== 'error') return undefined
  if (review.label === '部分引用待确认') return '回答已生成，部分引用待确认'
  return review.label === '依据核验未通过' ? '回答已生成，部分内容未通过核验' : '回答已生成，核验未完成'
}

export function setRunStatus(state: AgentStreamState, status: RunStatus) {
  state.status = status
  if (status !== 'working') {
    state.finishedAt = Date.now()
    state.answerReceiving = false
    for (const item of [...state.activities, ...state.plan]) {
      if (item.status === 'active' || item.status === 'pending') {
        item.status = status === 'complete' ? 'done' : status === 'error' ? 'error' : 'paused'
      }
    }
  } else {
    state.startedAt = Date.now()
    state.finishedAt = undefined
  }
}

export function applyAgentEvent(state: AgentStreamState, event: Record<string, any>) {
  if (event.version !== 1 || event.kind === 'context_usage') return
  if (!state.richEvents) state.activities = [] // Replace legacy progress once rich events arrive.
  state.richEvents = true
  if ((event.kind === 'commentary' || event.kind === 'result') && typeof event.text === 'string') {
    const text = event.text.trim().slice(0, 500)
    if (!text) return
    const last = state.timeline.at(-1)
    const id = typeof event.id === 'string' ? event.id : `note/${state.timeline.length}`
    if (state.timeline.some(entry => entry.kind === event.kind && entry.id === id)
      || (typeof event.id !== 'string' && last && 'text' in last && last.kind === event.kind && last.text === text)) return
    if (event.kind === 'commentary') {
      state.timeline.push({ kind: 'commentary', id, text })
      state.commentary.push(text)
    } else {
      state.timeline.push({ kind: 'result', id, text, taskId: typeof event.taskId === 'string' ? event.taskId : undefined })
      // Older runs recorded a read miss as an error. Only reinterpret that exact result.
      if (text === '在指定范围内没有读到匹配片段。' && event.taskId) {
        const read = state.activities.find(item => item.id === event.taskId + '/task')
        if (read?.status === 'error' && ['回读任务结果', '批量回读任务结果'].includes(read.label)) {
          read.status = 'no_match'
          const task = state.plan.find(item => item.id === event.taskId)
          if (task?.status === 'error') task.status = 'no_match'
        }
      }
    }
  } else if (event.kind === 'plan' && Array.isArray(event.tasks)) {
    const previous = new Map(state.plan.map(task => [task.id, task]))
    // The server task contract allows 4000 Unicode characters. Retain the
    // full plan for expansion and history; presentation owns the preview.
    const next = event.tasks.map((task: any): AgentPlanTask => ({ id: String(task.id), label: Array.from(String(task.label)).slice(0, 4000).join(''),
      role: String(task.role), stage: Number(task.stage), status: previous.get(task.id)?.status || 'pending' }))
    // Incremental plans retain already completed work in the activity panel.
    const ids = new Set(next.map((task: AgentPlanTask) => task.id))
    state.plan = [...state.plan.filter(task => !ids.has(task.id)), ...next]
    const newTasks = next.filter((task: AgentPlanTask) => !previous.has(task.id))
    if (newTasks.length) state.timeline.push({ kind: 'plan', id: newTasks[0].id,
      taskIds: newTasks.map((task: AgentPlanTask) => task.id) })
  } else if (event.kind === 'activity' && typeof event.id === 'string' && typeof event.label === 'string') {
    if (!['active', 'done', 'no_match', 'paused', 'error'].includes(event.status)) return
    const timestamp = typeof event.timestamp === 'string' ? Date.parse(event.timestamp) : NaN
    const now = Number.isFinite(timestamp) ? timestamp : Date.now()
    let item = state.activities.find(item => item.id === event.id)
    if (!item) {
      item = { id: event.id, label: event.label, status: event.status, startedAt: now }
      state.activities.push(item)
      state.timeline.push({ kind: 'activity', id: item.id })
    }
    if (event.status === 'active' && item.status !== 'active') {
      item.startedAt = now
      item.finishedAt = undefined
    }
    Object.assign(item, { label: event.label.slice(0, 120), status: event.status,
      detail: typeof event.detail === 'string' ? event.detail.slice(0, 500) : '', actor: event.actor, taskId: event.taskId })
    if (typeof event.target === 'string') item.target = event.target.slice(0, 240)
    if (event.status !== 'active') item.finishedAt = now
    const task = state.plan.find(task => task.id === event.taskId)
    if (task) {
      if (event.step === 'task' || event.step === 'save_draft' || event.step === 'reject_draft') task.status = event.status
      else if (event.status === 'error') task.status = 'error'
      else if (event.status === 'paused') task.status = 'paused'
      else if (event.status === 'active') task.status = 'active'
    }
  } else if (event.kind === 'status' && ['working', 'complete', 'awaiting', 'cancelled', 'error'].includes(event.status)) {
    setRunStatus(state, event.status)
  }
}

export function restoreAgentState(message: Record<string, any>): AgentStreamState | undefined {
  if (!message.runStatus) return undefined
  const state = createAgentState()
  for (const event of message.agentEvents || []) applyAgentEvent(state, event)
  const status: RunStatus = message.deliveryStatus === 'incomplete' ? 'error' : ({ failed: 'error', expired: 'error', cancelled: 'cancelled',
    succeeded: 'complete', awaiting_approval: 'awaiting', awaiting_browser_resume: 'awaiting' } as Record<string, RunStatus>)[message.runStatus] || 'working'
  setRunStatus(state, status)
  const started = Date.parse(message.runStartedAt || '')
  const finished = Date.parse(message.runFinishedAt || '')
  // Missing historical timing is unknown, not a new run starting at page load.
  state.startedAt = Number.isFinite(started) ? started : undefined
  state.finishedAt = Number.isFinite(finished) ? finished : undefined
  return state
}

export function applyAnswerChunk(state: AgentStreamState, content: string, event: Record<string, any>): string {
  if (event.round !== undefined) {
    if (!Number.isSafeInteger(event.round) || event.round < 1) return content
    if (event.type === 'start') {
      if (event.round <= state.answerRound) return content
      state.answerRound = event.round
    } else if (event.round !== state.answerRound || !state.answerReceiving) {
      return content
    } else if (event.type === 'reset') {
      state.answerReceiving = false
      state.answerSequence = 0
      return ''
    }
  }
  if (event.type === 'start') {
    state.answerSequence = 0
    state.answerReceiving = true
    return ''
  }
  if (event.type === 'delta') {
    if (!state.answerReceiving || !Number.isInteger(event.seq) || typeof event.content !== 'string') throw new Error('答案数据不完整')
    if (event.seq < state.answerSequence) return content
    if (event.seq !== state.answerSequence) throw new Error('答案分段顺序不正确')
    state.answerSequence++
    return content + event.content
  }
  if (event.type === 'end') {
    if (event.chunks !== state.answerSequence) throw new Error('答案数据不完整')
    state.answerReceiving = false
  }
  return content
}

type SseFrame = { data: string; id?: string }

export class SseDecoder {
  private buffer = ''
  push(text: string): string[] {
    return this.pushFrames(text).map(frame => frame.data)
  }
  pushFrames(text: string): SseFrame[] {
    this.buffer += text
    const frames = this.buffer.split(/\r?\n\r?\n/)
    this.buffer = frames.pop() || ''
    return frames.map(frame => this.parse(frame)).filter((frame): frame is SseFrame => frame !== null)
  }
  finish(): string[] {
    const frame = this.parse(this.buffer)
    this.buffer = ''
    // An identified frame without a separator may have been cut off mid-event.
    return frame === null || frame.id !== undefined ? [] : [frame.data]
  }
  private parse(frame: string): SseFrame | null {
    const lines = frame.split(/\r?\n/)
    const data = lines.filter(line => line.startsWith('data:'))
    if (!data.length) return null
    const id = lines.find(line => line.startsWith('id:'))?.slice(3).trim()
    return { data: data.map(line => line.slice(5).replace(/^ /, '')).join('\n'), id }
  }
}

export async function* readSse(response: Response, consumed?: (id: string) => void): AsyncGenerator<string> {
  if (!response.ok) {
    let message = response.status === 409
      ? '草稿版本或运行状态已改变，请重新加载会话后操作'
      : `请求失败：${response.status}`
    try {
      const body = await response.json()
      if (typeof body.message === 'string' && body.message.trim()) message = body.message
      else if (typeof body.detail === 'string' && body.detail.trim()) message = body.detail
    } catch { /* A proxy may return an empty or non-JSON error body. */ }
    const traceId = traceIdFrom(response.headers)
    throw Object.assign(new Error(traceErrorMessage(message, traceId)), { status: response.status, traceId })
  }
  if (!response.body) throw new Error(traceErrorMessage('没有收到响应内容', traceIdFrom(response.headers)))
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  const frames = new SseDecoder()
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      for (const { data, id } of frames.pushFrames(decoder.decode(value, { stream: true }))) {
        yield data
        if (id) consumed?.(id)
      }
    }
    for (const { data, id } of frames.pushFrames(decoder.decode())) {
      yield data
      if (id) consumed?.(id)
    }
    for (const data of frames.finish()) yield data
  } finally {
    reader.releaseLock()
  }
}

import { readSse } from './agentStream.ts'
import { traceIdFrom } from './traceId.ts'

type FollowOptions = {
  signal: AbortSignal
  initialRunId?: string
  active: () => boolean
  reconnect: (runId: string, after: string) => Promise<Response>
  onFailure: (runId: string) => Promise<void>
  onFrame: (data: string, runId: string, traceId: string | undefined) => void | Promise<void>
}

function checkActive({ signal, active }: FollowOptions) {
  if (signal.aborted || !active()) throw new DOMException('已停止接收', 'AbortError')
}

function waitForRetry(delay: number, signal: AbortSignal) {
  return new Promise<void>((resolve, reject) => {
    const abort = () => {
      clearTimeout(timer)
      reject(new DOMException('已停止接收', 'AbortError'))
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', abort)
      resolve()
    }, delay)
    signal.addEventListener('abort', abort, { once: true })
  })
}

/** Replay from the last consumed event without starting a second Agent run. */
export async function followAgentStream(initial: Response, options: FollowOptions) {
  let response: Response | undefined = initial
  let runId = options.initialRunId || ''
  let after = '0'
  for (let attempt = 0; attempt < 4; attempt++) {
    try {
      checkActive(options)
      response ??= await options.reconnect(runId, after)
      const traceId = traceIdFrom(response.headers)
      let finished = false
      for await (const data of readSse(response, id => { after = id })) {
        checkActive(options)
        if (data.startsWith('__EVENT_ID__:')) {
          after = data.substring('__EVENT_ID__:'.length).trim()
          continue
        }
        if (data === '[DONE]') { finished = true; continue }
        if (data.startsWith('__RECOVERED_RUN__:')) {
          runId = JSON.parse(data.substring('__RECOVERED_RUN__:'.length)).runId
        } else if (data.startsWith('__RUN_ID__:')) {
          runId = data.substring('__RUN_ID__:'.length).trim()
        }
        const update = options.onFrame(data, runId, traceId)
        if (update) await update
      }
      if (finished) return
      throw new Error('连接提前结束')
    } catch (error) {
      checkActive(options)
      const failure = error as { name?: string; terminal?: boolean; status?: number }
      if (failure?.name === 'AbortError') throw error
      const rejected = failure?.status !== undefined && failure.status >= 400 && failure.status < 500
      if (failure?.terminal || rejected || !runId || attempt === 3) {
        if (runId) await options.onFailure(runId)
        throw error
      }
      response = undefined
      await waitForRetry(500 * (attempt + 1), options.signal)
    }
  }
}

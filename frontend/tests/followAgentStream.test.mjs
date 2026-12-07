import assert from 'node:assert/strict'
import { test } from 'node:test'
import { followAgentStream } from '../src/utils/followAgentStream.ts'
import { applyAnswerChunk, createAgentState } from '../src/utils/agentStream.ts'

test('replayed run reconnects again from the last applied cursor', async () => {
  const connections = [], frames = []
  await followAgentStream(new Response('id:r:example:12\ndata:partial\n\n'), {
    signal: new AbortController().signal,
    active: () => true,
    initialRunId: 'existing-run',
    reconnect: async (runId, after) => {
      connections.push([runId, after])
      return new Response('id:r:example:13\ndata:final\n\ndata:[DONE]\n\n')
    },
    onFrame: data => { frames.push(data) },
    onFailure: async () => assert.fail('expected the run to finish'),
  })
  assert.deepEqual(connections, [['existing-run', 'r:example:12']])
  assert.deepEqual(frames, ['partial', 'final'])
})

test('aborting a disconnected stream cancels the pending retry', async () => {
  const controller = new AbortController()
  const running = followAgentStream(new Response('data:partial\n\n'), {
    signal: controller.signal,
    active: () => true,
    initialRunId: 'existing-run',
    reconnect: async () => assert.fail('aborted stream should not reconnect'),
    onFrame: () => { setTimeout(() => controller.abort(), 10) },
    onFailure: async () => assert.fail('aborted stream should not fetch status'),
  })
  await assert.rejects(running, { name: 'AbortError' })
})

test('replaying a reset discards only that round’s provisional answer', async () => {
  const frame = (cursor, type, round, extra = {}) =>
    `id:r:example:${cursor}\ndata:${JSON.stringify({ type, round, ...extra })}\n\n`
  const state = createAgentState()
  let text = ''
  const observed = []
  await followAgentStream(new Response(frame(1, 'start', 1) + frame(2, 'delta', 1, { seq: 0, content: '我来查询' })), {
    signal: new AbortController().signal,
    active: () => true,
    initialRunId: 'run',
    reconnect: async (runId, after) => {
      assert.equal(runId, 'run')
      assert.equal(after, 'r:example:2')
      return new Response(
        frame(3, 'reset', 1) + frame(4, 'start', 2) + frame(5, 'delta', 2, { seq: 0, content: '查询结果' }) +
        frame(6, 'reset', 1) + frame(7, 'start', 2) + frame(8, 'end', 2, { chunks: 1 }) +
        'data:[DONE]\n\n',
      )
    },
    onFrame: data => {
      text = applyAnswerChunk(state, text, JSON.parse(data))
      observed.push(text)
    },
    onFailure: async () => assert.fail('expected the run to finish'),
  })
  assert.deepEqual(observed, ['', '我来查询', '', '', '查询结果', '查询结果', '查询结果', '查询结果'])
  assert.equal(state.answerReceiving, false)
})

test('a rejected approval request is not mistaken for an already-open stream', async () => {
  const failures = []
  await assert.rejects(followAgentStream(new Response('{"message":"草稿已变化"}', { status: 409 }), {
    signal: new AbortController().signal,
    active: () => true,
    initialRunId: 'existing-run',
    reconnect: async () => assert.fail('rejected command must be reconciled before replay'),
    onFrame: () => assert.fail('HTTP error must not be consumed as an event'),
    onFailure: async runId => { failures.push(runId) },
  }), { status: 409, message: '草稿已变化' })
  assert.deepEqual(failures, ['existing-run'])
})

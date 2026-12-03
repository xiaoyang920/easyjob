import assert from 'node:assert/strict'
import { test } from 'node:test'
import { followAgentStream } from '../src/utils/followAgentStream.ts'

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

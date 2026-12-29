import test from 'node:test'
import assert from 'node:assert/strict'
import { bindDraftSession } from '../src/collab/session.ts'

function jwt(id, fields = {}) {
  const claims = { sub: '1', sid: 'a'.repeat(64), ver: 3, token_use: 'access', jti: id, ...fields }
  return 'test.' + Buffer.from(JSON.stringify(claims)).toString('base64url') + '.test'
}

function fixture() {
  const state = { userId: '1', token: jwt('first') }
  return { state, current: bindDraftSession({ getItem: (key) => state[key] }) }
}

test('the same login can rotate access tokens repeatedly while a proposal is pending', () => {
  const { state, current } = fixture()
  for (const id of ['second', 'third']) {
    state.token = jwt(id)
    assert.equal(current(), state.token)
  }
})

test('another session, account, auth version or invalid credential stops the original binding', () => {
  for (const update of [
    { userId: '2' },
    { token: jwt('new', { sub: '2' }) },
    { token: jwt('new', { sid: 'b'.repeat(64) }) },
    { token: jwt('new', { ver: 4 }) },
    { token: jwt('new', { token_use: 'gateway' }) },
    { token: 'invalid' },
    { token: null },
  ]) {
    const { state, current } = fixture()
    Object.assign(state, update)
    assert.equal(current(), null)
    Object.assign(state, { userId: '1', token: jwt('first') })
    assert.equal(current(), null)
  }
})

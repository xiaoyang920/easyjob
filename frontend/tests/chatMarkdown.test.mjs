import assert from 'node:assert/strict'
import test from 'node:test'
import { renderChatMarkdown, renderUserChatMarkdown } from '../src/utils/chatMarkdown.ts'

test('AI replies keep tildes in numeric ranges without crossing bold markup', () => {
  const markdown = '最高约 <strong>24~25°C</strong>，最低约 <strong>11~12°C</strong>。'
  assert.equal(renderChatMarkdown(markdown).trim(), `<p>${markdown}</p>`)
})

test('AI replies preserve ranges alongside explicit strikethrough and inline code', () => {
  const markdown = '气温 28~30°C，最低 16~18°C，~~旧预报~~，`a~b`'
  const html = renderChatMarkdown(markdown)
  assert.match(html, /28~30°C，最低 16~18°C/)
  assert.match(html, /<del>旧预报<\/del>/)
  assert.match(html, /<code>a~b<\/code>/)
})

test('user messages retain existing GFM strikethrough', () => {
  assert.match(renderUserChatMarkdown('~旧内容~'), /<del>旧内容<\/del>/)
})

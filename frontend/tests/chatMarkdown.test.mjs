import assert from 'node:assert/strict'
import test from 'node:test'
import { renderChatMarkdown, renderUserChatMarkdown } from '../src/utils/chatMarkdown.ts'
import { renderEditorMarkdown } from '../src/utils/aiMarkdown.ts'

test('AI preview and editing recognize CJK labels without consuming ranges, code or escapes', () => {
  for (const render of [renderChatMarkdown, renderEditorMarkdown]) {
    const html = render('**梅雨季（5~6月）**是雨季，**夏季（7~8月）**高温，**冬季（12~2月）**最冷。**秋季**凉爽。')
    for (const label of ['梅雨季（5~6月）', '夏季（7~8月）', '冬季（12~2月）', '秋季']) {
      assert.ok(html.includes('<strong>' + label + '</strong>'), html)
    }
    assert.doesNotMatch(html, /<del>|\*\*/)
    assert.match(render('`**示例（5月）**保留`'), /<code>\*\*示例（5月）\*\*保留<\/code>/)
    assert.doesNotMatch(render('\\*\\*示例（5月）\\*\\*保留'), /<strong>/)
    assert.doesNotMatch(render('```\n**示例（5月）**保留\n```'), /<strong>/)
  }
})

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

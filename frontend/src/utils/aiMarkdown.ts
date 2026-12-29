import { Marked, type TokenizerObject } from 'marked'

// Keep the same CJK punctuation boundary as the draft renderer in draft_citations.py.
// This rule runs on inline prose, never on the contents of a code span or fence.
const cjkStrong = /^\*\*(?=\S)([^*\x60\\\n]+[）)】》」』”’：:！？。])\*\*(?=[\u3400-\u9fff])/u
export const aiTokenizer: TokenizerObject = {
  emStrong(src) {
    const match = cjkStrong.exec(src)
    if (!match) return false
    const text = match[1]!
    return { type: 'strong', raw: match[0], text, tokens: this.lexer.inlineTokens(text) }
  },
  // Only double tildes strike through text. Preserve ranges such as 5~6月.
  del: src => src.startsWith('~~') ? false : undefined,
}

const editorMarkdown = new Marked({ breaks: true, gfm: true, tokenizer: aiTokenizer })

/** Keep editor HTML free of syntax highlighting. Callers sanitize before use. */
export function renderEditorMarkdown(markdown: string): string {
  return editorMarkdown.parse(markdown, { async: false })
}

/** Display old saved paragraph labels without changing the text offsets used for comments. */
export function formatLegacyArticleLabels(sanitizedHtml: string): string {
  if (!sanitizedHtml.includes('**')) return sanitizedHtml
  const doc = new DOMParser().parseFromString(sanitizedHtml, 'text/html')
  for (const paragraph of doc.querySelectorAll('p')) {
    const node = paragraph.firstChild
    if (node?.nodeType !== 3 || paragraph.closest('pre,code,a')) continue
    const text = node.textContent || ''
    const match = cjkStrong.exec(text)
    if (!match || !/^[\u3400-\u9fff]{1,24}[（(][^()（）]{1,32}[）)]$/u.test(match[1]!)) continue
    const marker = doc.createElement('span')
    marker.hidden = true
    marker.textContent = '**'
    const label = doc.createElement('strong')
    label.textContent = match[1]!
    node.replaceWith(marker, label, marker.cloneNode(true), text.slice(match[0].length))
  }
  return doc.body.innerHTML
}

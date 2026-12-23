import { clipboardTemplate } from '../../utils/clipboardTemplate.ts'
export function signature(html: string, dom: Document = document) {
  const template = clipboardTemplate(html, dom)
  function visit(node: Node): unknown[] {
    if (node.nodeType === 3) {
      const text = node.textContent ?? ''
      if (node.parentElement?.closest('pre')) return [text]
      if (!text.trim() && !node.parentElement?.matches('p,li,th,td,h1,h2,h3,h4,h5,h6')) return []
      return [text.replace(/[ \n\t\r]+/g, ' ')]
    }
    if (node.nodeType !== 1) return []
    const el = node as Element
    const tag = el.localName,
      content = [...node.childNodes].flatMap(visit)
    if (['tbody', 'thead', 'tfoot'].includes(tag)) return content
    if (tag === 'colgroup' && [...el.children].every((col) => !col.attributes.length)) return []
    if (
      tag === 'p' &&
      node.parentElement?.matches('li,td,th,blockquote') &&
      node.parentElement.childElementCount === 1 &&
      !el.attributes.length
    )
      return content
    const attrs = [...el.attributes]
      .filter(
        (a) =>
          !(['td', 'th'].includes(tag) && a.name === 'width' && a.value === 'auto') &&
          !(['rowspan', 'colspan', 'start'].includes(a.name) && a.value === '1'),
      )
      .map((a) => [a.name, a.value])
      .sort()
    return [[tag, attrs, content]]
  }
  return JSON.stringify([...template.content.childNodes].flatMap(visit))
}

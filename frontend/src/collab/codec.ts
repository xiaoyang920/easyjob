import { readHTML, schema, writeHTML } from '../editor/tiptap/schema.ts'
import { signature } from '../editor/tiptap/signature.ts'
import { clipboardTemplate } from '../utils/clipboardTemplate.ts'
import { validateDocument } from './validate.ts'

// Serialize without editor-only DOM, column hints or table layout CSS.
// Jsoup checks the result again on the Java side before the revision is changed.
export function encodeDocument(dom: Document, source: { doc?: unknown; html?: string }) {
  const doc =
    source.html === undefined ? schema.nodeFromJSON(source.doc) : readHTML(source.html, dom)
  validateDocument(doc)
  const root = clipboardTemplate(writeHTML(doc, dom), dom)
  root.content.querySelectorAll('colgroup').forEach((el) => el.remove())
  root.content.querySelectorAll('table').forEach((el) => el.removeAttribute('style'))
  const html = root.innerHTML
  if (html.length > 300000 || !doc.eq(readHTML(html, dom))) throw Error('Lossy export')
  if (
    source.html?.trim() &&
    source.html !== '<p><br></p>' &&
    signature(source.html, dom) !== signature(html, dom)
  )
    throw Error('Unsupported content')
  return { doc: JSON.stringify(doc.toJSON()), html }
}

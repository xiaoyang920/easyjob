import { paragraphStyle } from './paragraphStyle.ts'
import { clipboardTemplate } from '../../utils/clipboardTemplate.ts'
import Code from '@tiptap/extension-code'
import { getSchema, Node as ExtensionNode } from '@tiptap/core'
import { StarterKit } from '@tiptap/starter-kit'
import { TableKit } from '@tiptap/extension-table'
import { DOMParser, DOMSerializer, type Node } from '@tiptap/pm/model'

// Keep the server and browser schema free of window access at import time.
export function articleImage(src: unknown): src is string {
  return (
    typeof src === 'string' &&
    /^\/uploads\/(?:[a-z0-9_-]+\/)*[a-z0-9_-]+\.(?:png|jpe?g|webp|gif)$/i.test(src)
  )
}
const image = ExtensionNode.create({
  name: 'image',
  inline: true,
  group: 'inline',
  atom: true,
  draggable: true,
  addAttributes() {
    return { src: { default: null }, alt: { default: null }, title: { default: null } }
  },
  parseHTML() {
    return [
      { tag: 'img[src]', getAttrs: (el) => (articleImage(el.getAttribute('src')) ? {} : false) },
    ]
  },
  renderHTML({ HTMLAttributes }) {
    if (!articleImage(HTMLAttributes.src)) throw Error('Invalid article image')
    return ['img', HTMLAttributes]
  },
})
export const schemaVersion = 3
export function extensions() {
  return [
    StarterKit.configure({
      trailingNode: false,
      code: false,
      link: { openOnClick: false, autolink: false, HTMLAttributes: { target: null, rel: null } },
    }),
    Code.extend({ excludes: '' }),
    paragraphStyle,
    image,
    TableKit.configure({ table: { cellMinWidth: 96 } }),
  ]
}
export const schema = getSchema(extensions())
export function readHTML(html: string, dom: Document) {
  const template = clipboardTemplate(html, dom)
  // Legacy exporters sometimes serialize newlines inside pre as br.
  for (const br of template.content.querySelectorAll('pre br')) br.replaceWith('\n')
  const doc = DOMParser.fromSchema(schema).parse(template.content)
  doc.check()
  return doc
}
export function writeHTML(doc: Node, dom: Document) {
  doc.check()
  const root = dom.createElement('div')
  root.append(
    DOMSerializer.fromSchema(doc.type.schema).serializeFragment(doc.content, { document: dom }),
  )
  return root.innerHTML
}

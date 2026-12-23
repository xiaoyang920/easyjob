import type { Node } from '@tiptap/pm/model'
import { Step, AttrStep } from '@tiptap/pm/transform'
import { schema, articleImage } from '../editor/tiptap/schema.ts'
import { checkStructure } from '../editor/tiptap/rebaseGuard.ts'
import { articleTextStyle } from '../utils/articleTextStyle.ts'

function requireValid(ok: unknown): asserts ok {
  if (!ok) throw Error('Invalid collaboration data')
}
const styles: Record<string, string> = {
  alignment: 'text-align',
  indent: 'margin-left',
  ink: 'color',
  highlight: 'background-color',
  firstLine: 'text-indent',
  lineHeight: 'line-height',
  size: 'font-size',
}
function attributes(kind: string, attrs: Record<string, unknown>) {
  for (const [key, v] of Object.entries(attrs)) {
    if (v == null) continue
    if (Object.hasOwn(styles, key)) {
      requireValid(
        typeof v === 'string' && !/[;{}]/.test(v) && articleTextStyle('p', styles[key] + ': ' + v),
      )
    } else if (key === 'src') requireValid(kind === 'image' && articleImage(v))
    else if (key === 'href')
      requireValid(
        typeof v === 'string' && /^(https?:\/\/|mailto:|\/(?!\/))[^\s\\\x00-\x1f]*$/i.test(v),
      )
    else if (key === 'alt' || key === 'title')
      requireValid(typeof v === 'string' && v.length <= 512)
    else if (key === 'language')
      requireValid(typeof v === 'string' && /^[a-z0-9_+#.-]{0,32}$/i.test(v))
    else if (key === 'level' || key === 'start' || key === 'colspan' || key === 'rowspan') {
      const max = key === 'level' ? 6 : key === 'start' ? 999999 : key === 'colspan' ? 64 : 256
      requireValid(typeof v === 'number' && Number.isInteger(v) && v >= 1 && v <= max)
    } else requireValid(false)
  }
  if (kind === 'image') requireValid(articleImage(attrs.src))
  if (kind === 'link') requireValid(attrs.href)
}
export function validateDocument(doc: Node) {
  requireValid(doc.type === doc.type.schema.topNodeType && doc.content.size <= 200000)
  let count = 0,
    cells = 0
  function visit(node: Node, depth: number) {
    requireValid(depth <= 24 && ++count <= 20000)
    attributes(node.type.name, node.attrs)
    for (const m of node.marks) attributes(m.type.name, m.attrs)
    if (node.isText)
      requireValid(!node.text!.includes('\0') && !/[\uD800-\uDFFF]/u.test(node.text!))
    if (node.type.spec.tableRole === 'table') {
      requireValid(node.childCount <= 256)
      node.forEach((row) => {
        let width = 0
        row.forEach((cell) => {
          const { rowspan, colspan } = cell.attrs
          requireValid(Number.isInteger(rowspan) && Number.isInteger(colspan))
          width += colspan
          cells += rowspan * colspan
          requireValid(width <= 64 && cells <= 8192)
        })
      })
    }
    node.forEach((child) => visit(child, depth + 1))
  }
  visit(doc, 0)
  checkStructure(doc)
}
export function applyBatch(json: unknown, steps: unknown[]) {
  const doc = schema.nodeFromJSON(json)
  validateDocument(doc)
  requireValid(Array.isArray(steps) && steps.length > 0 && steps.length <= 128)
  let next = doc
  for (const raw of steps) {
    const step = Step.fromJSON(schema, raw)
    if (step instanceof AttrStep) {
      const node = next.nodeAt(step.pos)
      requireValid(node && !node.isText && Object.hasOwn(node.attrs, step.attr))
      requireValid(
        step.value !== undefined &&
          ((['paragraph', 'heading'].includes(node.type.name) &&
            Object.hasOwn(styles, step.attr)) ||
            (node.type.name === 'codeBlock' && step.attr === 'language') ||
            (['tableHeader', 'tableCell'].includes(node.type.name) &&
              ['colspan', 'rowspan'].includes(step.attr) &&
              step.value !== null)),
      )
      attributes(node.type.name, { ...node.attrs, [step.attr]: step.value })
    } else
      requireValid(
        ['replace', 'replaceAround', 'addMark', 'removeMark'].includes(step.toJSON().stepType),
      )
    const result = step.apply(next)
    requireValid(result.doc && result.doc.content.size <= 200000)
    next = result.doc
  }
  validateDocument(next)
  return next.toJSON()
}

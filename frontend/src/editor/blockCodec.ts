import { clipboardTemplate } from '../utils/clipboardTemplate.ts'

// P0 document codec. Reject unrepresentable input before wangEditor normalizes it.
// Only consecutive code lines with the same identity and language share a pre.
type Leaf = { text: string; bold?: true }
type Line = {
  type: string
  children: Leaf[]
  ordered?: boolean
  level?: number
  requestedIndent?: number
  projectedLevel?: number
}
type Pre = {
  type: 'pre'
  blockId: string
  children: [{ type: 'code'; language: string; children: [Leaf] }]
}
type Block = Line | Pre
type Format =
  | { header: number }
  | { list: 'ordered' | 'bullet'; indent: number }
  | { 'code-block': string; blockId: string }
export type Part = { insert: string; attributes?: Format | { bold: true } }
function requireValue(ok: unknown): asserts ok {
  if (!ok) throw new Error('Unsupported or malformed block')
}
function keys(value: object, allowed: string[]) {
  requireValue(Object.keys(value).every((k) => allowed.includes(k)))
}
function blockId(id: string) {
  requireValue(typeof id === 'string' && /^[a-zA-Z0-9_-]{1,96}$/.test(id))
  return id
}
// Allocate once when creating or splitting a block, never while rendering.
export function newCodeBlock(text: string, lang: string, id: string = crypto.randomUUID()): Pre {
  return {
    type: 'pre',
    blockId: blockId(id),
    children: [{ type: 'code', language: language(lang), children: [{ text }] }],
  }
}
function indent(value: unknown): number {
  requireValue(typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 8)
  return value
}
function listRow(children: Leaf[], ordered: boolean, requested: number, level: number): Line {
  return {
    type: 'list-item',
    ordered,
    level,
    children,
    ...(level === requested ? {} : { requestedIndent: requested, projectedLevel: level }),
  }
}
function rawIndent(row: Line) {
  const level = indent(row.level)
  return row.projectedLevel === level ? indent(row.requestedIndent) : level
}
function language(s: string) {
  requireValue(typeof s === 'string' && /^[a-zA-Z0-9_+#.-]*$/.test(s))
  return s
}
function append(leaves: Leaf[], text: string, bold = false) {
  if (!text) return
  requireValue(!/[\r\n]/.test(text))
  const last = leaves.at(-1)
  if (last && Boolean(last.bold) === bold) last.text += text
  else leaves.push(bold ? { text, bold: true } : { text })
}
function elements(el: Element | DocumentFragment) {
  requireValue(
    [...el.childNodes].every(
      (n) => n.nodeType === 1 || (n.nodeType === 3 && !n.textContent?.trim()),
    ),
  )
  return [...el.children]
}
export function parseBlocks(html: string): Block[] {
  const template = clipboardTemplate(html)
  const blocks: Block[] = []
  let codeOrdinal = 0
  function inline(el: Element) {
    let nested = false
    const leaves: Leaf[] = []
    for (const n of el.childNodes) {
      if (n instanceof Element && n.matches('ol,ul') && el.matches('li')) {
        nested = true
        continue
      }
      requireValue(!nested)
      if (n.nodeType === 3) append(leaves, n.textContent!)
      else if (n instanceof Element) {
        requireValue(!n.attributes.length)
        if (n.matches('br') && el.childNodes.length === 1) continue
        requireValue(n.matches('strong,b') && !n.children.length)
        append(leaves, n.textContent!, true)
      } else requireValue(false)
    }
    return leaves.length ? leaves : [{ text: '' }]
  }
  function list(el: Element, level: number) {
    requireValue(!el.attributes.length && el.children.length && level <= 8)
    for (const li of elements(el)) {
      requireValue(
        li.matches('li') &&
          [...li.attributes].every((a) => a.name === 'data-ot-indent' && /^[0-8]$/.test(a.value)),
      )
      const raw = Number(li.getAttribute('data-ot-indent') ?? level)
      requireValue(raw >= level)
      blocks.push(listRow(inline(li), el.matches('ol'), raw, level))
      for (const sub of li.children) if (sub.matches('ol,ul')) list(sub, level + 1)
    }
  }
  for (const el of elements(template.content)) {
    requireValue([...el.attributes].every((a) => el.matches('pre') && a.name === 'data-ot-id'))
    if (el.matches('ul,ol')) {
      requireValue(el.previousElementSibling?.tagName !== el.tagName)
      list(el, 0)
    } else if (el.matches('pre')) {
      const code = el.firstElementChild
      requireValue(el.childNodes.length === 1 && code && code.matches('code'))
      requireValue(
        [...code.attributes].every((a) => a.name === 'class' && a.value.startsWith('language-')),
      )
      const lang = language(code.className.replace(/^language-/, ''))
      const text = [...code.childNodes]
        .map((n) => {
          if (n.nodeType === 3) return n.textContent
          requireValue(n instanceof Element && n.matches('br') && !n.attributes.length)
          return '\n'
        })
        .join('')
      const fallback = 'import-' + ++codeOrdinal
      const pre = newCodeBlock(text, lang, el.getAttribute('data-ot-id') ?? fallback)
      const prev = blocks.at(-1) as Pre | undefined
      requireValue(
        prev?.type !== 'pre' || prev.blockId !== pre.blockId || prev.children[0].language !== lang,
      )
      blocks.push(pre)
    } else {
      requireValue(el.matches('p,h1,h2,h3,h4,h5'))
      blocks.push({
        type: el.matches('p') ? 'paragraph' : 'header' + el.tagName[1],
        children: inline(el),
      })
    }
  }
  requireValue(blocks.length)
  return blocks
}
export function encodeBlocks(blocks: Block[]): Part[] {
  const ops: Part[] = []
  for (const n of blocks) {
    if (n.type === 'pre') {
      keys(n, ['type', 'children', 'blockId'])
      const code = (n as Pre).children[0]
      requireValue(n.children.length === 1 && code.type === 'code' && code.children.length === 1)
      keys(code, ['type', 'language', 'children'])
      keys(code.children[0], ['text'])
      const lines = code.children[0].text.split('\n')
      lines.forEach((line) => {
        if (line) ops.push({ insert: line })
        ops.push({
          insert: '\n',
          attributes: {
            'code-block': language(code.language),
            blockId: blockId((n as Pre).blockId),
          },
        })
      })
      continue
    }
    const row = n as Line
    const isList = row.type === 'list-item'
    keys(
      row,
      isList
        ? ['type', 'children', 'level', 'ordered', 'requestedIndent', 'projectedLevel']
        : ['type', 'children'],
    )
    requireValue(row.children.length)
    for (const leaf of row.children) {
      keys(leaf, ['text', 'bold'])
      requireValue(
        typeof leaf.text === 'string' &&
          !/[\r\n]/.test(leaf.text) &&
          (leaf.bold === undefined || leaf.bold === true),
      )
      if (leaf.text)
        ops.push(
          leaf.bold ? { insert: leaf.text, attributes: { bold: true } } : { insert: leaf.text },
        )
    }
    if (isList) {
      requireValue(typeof row.ordered === 'boolean' && Number.isInteger(row.level))
      ops.push({
        insert: '\n',
        attributes: { list: row.ordered ? 'ordered' : 'bullet', indent: rawIndent(row) },
      })
    } else if (/^header[1-5]$/.test(row.type))
      ops.push({ insert: '\n', attributes: { header: Number(row.type[6]) } })
    else {
      requireValue(row.type === 'paragraph')
      ops.push({ insert: '\n' })
    }
  }
  return ops
}
export function decodeBlocks(ops: Part[]): Block[] {
  const blocks: Block[] = []
  let leaves: Leaf[] = [],
    lines: string[] = [],
    lang = '',
    depth = -1,
    id = ''
  function flush() {
    if (lines.length) blocks.push(newCodeBlock(lines.join('\n'), lang, id))
    lines = []
  }
  for (const op of ops) {
    keys(op, ['insert', 'attributes'])
    const a = op.attributes
    if (op.insert !== '\n') {
      requireValue(op.insert.length && (!a || ('bold' in a && a.bold === true)))
      if (a) keys(a, ['bold'])
      append(leaves, op.insert, !!a)
      continue
    }
    const children = leaves.length ? leaves : [{ text: '' }]
    leaves = []
    if (!a || !('list' in a)) depth = -1
    if (a && 'code-block' in a) {
      keys(a, ['code-block', 'blockId'])
      requireValue(children.every((c) => !c.bold))
      if (id !== a.blockId || lang !== a['code-block']) flush()
      id = blockId(a.blockId)
      lang = language(a['code-block'])
      lines.push(children.map((c) => c.text).join(''))
      continue
    }
    flush()
    if (!a) blocks.push({ type: 'paragraph', children })
    else if ('header' in a) {
      keys(a, ['header'])
      requireValue(Number.isInteger(a.header) && a.header >= 1 && a.header <= 5)
      blocks.push({ type: 'header' + a.header, children })
    } else {
      keys(a, ['list', 'indent'])
      requireValue('list' in a && ['bullet', 'ordered'].includes(a.list))
      depth = Math.min(indent(a.indent), depth + 1)
      blocks.push(listRow(children, a.list === 'ordered', a.indent, depth))
    }
  }
  flush()
  requireValue(blocks.length && !leaves.length)
  return blocks
}
export function renderBlocks(blocks: Block[]) {
  const root = document.createElement('div')
  const lists: HTMLElement[] = []
  let codeOrdinal = 0
  for (const n of blocks) {
    if (n.type !== 'list-item') lists.length = 0
    if (n.type === 'pre') {
      const code = (n as Pre).children[0]
      const el = document.createElement('code')
      if (code.language) el.className = 'language-' + code.language
      el.textContent = code.children[0].text
      const pre = root.appendChild(document.createElement('pre'))
      const id = blockId((n as Pre).blockId)
      if (id !== 'import-' + ++codeOrdinal) pre.setAttribute('data-ot-id', id)
      pre.append(el)
      continue
    }
    const row = n as Line
    let el: HTMLElement
    if (row.type === 'list-item') {
      const raw = rawIndent(row),
        i = Math.min(raw, lists.length),
        tag = row.ordered ? 'ol' : 'ul'
      requireValue(i <= lists.length)
      lists.length = i + 1
      if (lists[i]?.localName !== tag) {
        const parent = i ? lists[i - 1].lastElementChild : root
        requireValue(parent)
        lists[i] = parent.appendChild(document.createElement(tag))
      }
      el = lists[i].appendChild(document.createElement('li'))
      if (raw !== i) el.setAttribute('data-ot-indent', String(raw))
    } else {
      requireValue(row.type === 'paragraph' || /^header[1-5]$/.test(row.type))
      el = root.appendChild(
        document.createElement(row.type === 'paragraph' ? 'p' : 'h' + row.type[6]),
      )
    }
    for (const l of row.children) {
      if (l.bold) el.appendChild(document.createElement('strong')).textContent = l.text
      else el.append(l.text)
    }
  }
  return root.innerHTML
}

// Bind immediately after Slate normalization. Never strip a user-created
// paragraph just because it is empty or follows a code block.
export function trackBlockDocument(source: Block[], mounted: Block[]) {
  const tail = mounted.at(-1)
  const generated =
    source.at(-1)?.type === 'pre' && mounted.length === source.length + 1 ? tail : undefined
  return (current: Block[]) => {
    if (
      generated &&
      current.at(-1) === generated &&
      current.at(-2)?.type === 'pre' &&
      generated.type === 'paragraph' &&
      generated.children.length === 1 &&
      'text' in generated.children[0] &&
      generated.children[0].text === '' &&
      Object.keys(generated.children[0]).length === 1 &&
      Object.keys(generated).length === 2
    )
      return current.slice(0, -1)
    return current
  }
}

import { Fragment, Slice, type Node, type ResolvedPos } from '@tiptap/pm/model'
import { AllSelection, TextSelection, type Transaction } from '@tiptap/pm/state'
import { canSplit } from '@tiptap/pm/transform'
import { closeHistory } from '@tiptap/pm/history'

// Shift+Enter creates an inline hardBreak. A heading or alignment lives on
// the parent block, so only promote the breaks bordering the selected lines.
// Leave the text in place: peer cursors and comment anchors map through both steps.
function boundary(at: ResolvedPos, before: boolean) {
  const parent = at.parent
  if (parent.type.name !== 'paragraph' && parent.type.name !== 'heading') return
  let found: number | undefined
  parent.forEach((child, offset) => {
    if (child.type.name !== 'hardBreak') return
    if (before ? offset < at.parentOffset : offset >= at.parentOffset && found === undefined)
      found = at.start() + offset
  })
  return found
}

export function isolateLines({ tr }: { tr: Transaction }) {
  const sel = tr.selection
  if (!(sel instanceof TextSelection)) return true
  const { $from, $to } = sel
  // Dragging to the start of the next line includes the line break.
  let end = $to
  if (!sel.empty && $to.nodeBefore?.type.name === 'hardBreak') {
    end = tr.doc.resolve(sel.to - 1)
  } else if (!sel.empty && $to.depth && !$to.parentOffset && !$from.sameParent($to)) {
    const previous = TextSelection.findFrom(tr.doc.resolve($to.before()), -1, true)
    if (previous && previous.from >= sel.from && previous.from < sel.to) end = previous.$from
  }
  if (end !== $to) {
    const forward = sel.anchor === sel.from
    tr.setSelection(
      TextSelection.create(tr.doc, forward ? sel.from : end.pos, forward ? end.pos : sel.from),
    )
  }
  const right = boundary(end, false)
  const left = boundary($from, true)
  for (const pos of [right, left]) {
    if (pos === undefined || !canSplit(tr.doc, pos)) continue
    const block = tr.doc.resolve(pos).parent.copy()
    closeHistory(tr)
    tr.replace(pos, pos + 1, new Slice(Fragment.fromArray([block, block]), 1, 1))
  }
  return true
}

function blockPlainText(node: Node, endOffset = node.content.size) {
  if (endOffset <= 0) return ''
  return node.textBetween(0, endOffset, '\n', (leaf) =>
    leaf.type.name === 'hardBreak' ? '\n' : '',
  )
}

// Merge multi-paragraph selections into a single codeBlock (converting hardBreaks
// to newlines) instead of creating one <pre> per line, and split multi-line
// codeBlocks back into separate paragraphs when toggled off.
export function toggleCodeBlockLines({
  tr,
  commands,
}: {
  tr: Transaction
  commands?: { toggleCodeBlock?: () => boolean }
}) {
  const sel = tr.selection
  if (!(sel instanceof TextSelection || sel instanceof AllSelection)) {
    return commands?.toggleCodeBlock?.() ?? false
  }
  const schema = tr.doc.type.schema
  const codeBlockType = schema.nodes.codeBlock
  const paragraphType = schema.nodes.paragraph
  if (!codeBlockType || !paragraphType) return false

  const range = sel.$from.blockRange(sel.$to)
  if (!range) return commands?.toggleCodeBlock?.() ?? false

  const blocks: Node[] = []
  let allTextblocks = true
  let allCodeBlocks = true
  for (let i = range.startIndex; i < range.endIndex; i++) {
    const child = range.parent.child(i)
    blocks.push(child)
    if (!child.isTextblock) allTextblocks = false
    if (child.type !== codeBlockType) allCodeBlocks = false
  }
  const firstBlock = blocks[0]
  const lastBlock = blocks[blocks.length - 1]
  if (!firstBlock || !lastBlock || !allTextblocks) {
    return commands?.toggleCodeBlock?.() ?? false
  }

  const firstContentStart = range.start + 1
  const lastContentStart = range.end - lastBlock.nodeSize + 1
  const rawFromOffset = Math.max(0, Math.min(firstBlock.content.size, sel.from - firstContentStart))
  const rawToOffset = Math.max(0, Math.min(lastBlock.content.size, sel.to - lastContentStart))
  const forward = sel.anchor <= sel.head

  if (allCodeBlocks) {
    if (!range.parent.canReplaceWith(range.startIndex, range.endIndex, paragraphType)) {
      return commands?.toggleCodeBlock?.() ?? false
    }
    const paragraphs: Node[] = []
    let cursorPos = range.start
    let mappedFrom = range.start + 1
    let mappedTo = range.start + 1
    for (let b = 0; b < blocks.length; b++) {
      const text = blocks[b]!.textContent
      const lines = text.split('\n')
      let consumed = 0
      for (const line of lines) {
        const paraStart = cursorPos + 1
        if (b === 0 && rawFromOffset >= consumed && rawFromOffset <= consumed + line.length) {
          mappedFrom = paraStart + (rawFromOffset - consumed)
        }
        if (
          b === blocks.length - 1 &&
          rawToOffset >= consumed &&
          rawToOffset <= consumed + line.length
        ) {
          mappedTo = paraStart + (rawToOffset - consumed)
        }
        const node = paragraphType.create(null, line ? schema.text(line) : null)
        paragraphs.push(node)
        cursorPos += node.nodeSize
        consumed += line.length + 1
      }
    }
    closeHistory(tr)
    tr.replaceWith(range.start, range.end, Fragment.fromArray(paragraphs))
    tr.setSelection(
      TextSelection.create(
        tr.doc,
        forward ? mappedFrom : mappedTo,
        forward ? mappedTo : mappedFrom,
      ),
    )
    return true
  }

  if (!range.parent.canReplaceWith(range.startIndex, range.endIndex, codeBlockType)) {
    return commands?.toggleCodeBlock?.() ?? false
  }

  const parts: string[] = []
  let fromOffset = 0
  let toOffset = 0
  let totalLen = 0
  let language: string | null = null
  for (let b = 0; b < blocks.length; b++) {
    const block = blocks[b]!
    if (
      language === null &&
      block.type === codeBlockType &&
      typeof block.attrs.language === 'string' &&
      block.attrs.language
    ) {
      language = block.attrs.language
    }
    if (b === 0) fromOffset = blockPlainText(block, rawFromOffset).length
    if (b === blocks.length - 1) toOffset = totalLen + blockPlainText(block, rawToOffset).length
    const text = blockPlainText(block)
    parts.push(text)
    totalLen += text.length + 1
  }

  const merged = parts.join('\n')
  const codeNode = codeBlockType.create(
    language ? { language } : null,
    merged ? schema.text(merged) : null,
  )
  closeHistory(tr)
  tr.replaceWith(range.start, range.end, codeNode)
  const codeContentStart = range.start + 1
  const anchor = codeContentStart + (forward ? fromOffset : toOffset)
  const head = codeContentStart + (forward ? toOffset : fromOffset)
  tr.setSelection(TextSelection.create(tr.doc, anchor, head))
  return true
}

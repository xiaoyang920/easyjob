import type { IDomEditor } from '@wangeditor/editor'
type Op = Parameters<IDomEditor['apply']>[0]
type Stack = Op[][]
type History = { undos: Stack; redos: Stack }
type Origin = 'local' | 'ai' | 'slash' | 'remote' | 'init' | 'undo' | 'redo'
const historyOf = (e: IDomEditor) => (e as IDomEditor & { history: History }).history
const active = new WeakMap<IDomEditor, ReturnType<typeof installTransactions>>()

// Explicit batches also work for the existing single-user editor.
export function groupEdits(editor: IDomEditor, origin: 'ai' | 'slash', fn: () => void): Op[] {
  const controller = active.get(editor)
  if (controller) return controller.run(origin, fn)
  const h = historyOf(editor),
    previous = h.undos.map((b) => b.slice()),
    apply = editor.apply
  const batch: Op[] = []
  editor.apply = (op) => {
    if (op.type !== 'set_selection') batch.push(op)
    apply(op)
  }
  try {
    fn()
    if (batch.length) {
      h.undos = [...previous, batch].slice(-100)
      h.redos = []
    }
    return batch
  } finally {
    editor.apply = apply
  }
}

// Rebase the newest safe suffix only. An overlapping edit or a structural
// operation is a barrier until full OT transforms for these operations exist.
function rebase(stack: Stack, remote: Op, redo: boolean) {
  if (remote.type !== 'insert_text' && remote.type !== 'remove_text') {
    stack.length = 0
    return
  }
  let at = remote.offset
  const removed = remote.type === 'remove_text' ? remote.text.length : 0
  const shift = removed ? -removed : remote.text.length
  for (let i = stack.length - 1; i >= 0; i--) {
    const batch = stack[i]
    for (const op of redo ? batch : [...batch].reverse()) {
      if (op.type !== 'insert_text' && op.type !== 'remove_text') {
        stack.splice(0, i + 1)
        return
      }
      if (op.path.join('.') !== remote.path.join('.')) continue
      const insert = (op.type === 'insert_text') === redo
      const end = op.offset + (insert ? 0 : op.text.length)
      if (at + removed <= op.offset) op.offset += shift
      else if (at >= end) at += insert ? op.text.length : -op.text.length
      else {
        stack.splice(0, i + 1)
        return
      }
    }
  }
}

// Opt-in only. The native stack is scratch space during apply. Replay uses
// wangEditor's own inverse implementation so bundled Slate identities match.
export function installTransactions(
  editor: IDomEditor,
  root: HTMLElement,
  onReplay?: (direction: 'undo' | 'redo', operations: Op[]) => void,
) {
  if (active.has(editor)) throw Error('Already installed')
  const e = editor as IDomEditor & { history: History; undo: () => void; redo: () => void }
  const apply = e.apply,
    undo = e.undo,
    redo = e.redo
  const h = e.history
  h.undos = []
  h.redos = []
  let currentOrigin: Origin | undefined
  let current: Op[] | undefined,
    typing: Op[] | undefined,
    composing = false
  let replay = false
  function record(batch: Op[]) {
    if (!batch.length) return
    h.undos.push(batch)
    if (h.undos.length > 100) h.undos.shift()
    h.redos = []
  }
  function run(origin: Origin, fn: () => void): Op[] {
    if (current) {
      if (currentOrigin !== origin)
        throw new Error('Conflicting transaction origins: ' + currentOrigin + ' / ' + origin)
      fn()
      return current
    }
    typing = undefined
    const batch: Op[] = []
    currentOrigin = origin
    current = batch
    try {
      fn()
      if (origin === 'remote') {
        for (const op of batch) {
          rebase(h.undos, op, false)
          rebase(h.redos, op, true)
        }
      } else if (origin === 'init') {
        h.undos = []
        h.redos = []
      } else if (origin !== 'undo' && origin !== 'redo') record(batch)
      return batch
    } catch (err) {
      if (batch.length) {
        h.undos = []
        h.redos = []
      }
      throw err
    } finally {
      currentOrigin = undefined
      current = undefined
    }
  }
  e.apply = (op) => {
    // Stamp local blocks before recording them. A replay must reuse the recorded ID.
    if (!replay && currentOrigin !== 'remote' && currentOrigin !== 'init') {
      // Once the user changes the visual indent, do not resurrect the
      // imported indent if they later return to the same level. The inverse
      // set_node restores both metadata fields on undo.
      if (
        op.type === 'set_node' &&
        op.path.length === 1 &&
        ('level' in op.newProperties || 'type' in op.newProperties)
      ) {
        const node = e.children[op.path[0]]
        if (node && 'requestedIndent' in node && 'projectedLevel' in node) {
          op = {
            ...op,
            properties: Object.assign({}, op.properties, {
              requestedIndent: node.requestedIndent,
              projectedLevel: node.projectedLevel,
            }),
          }
        }
      }
      if (
        op.type === 'insert_node' &&
        'type' in op.node &&
        op.node.type === 'pre' &&
        !('blockId' in op.node)
      )
        op = { ...op, node: Object.assign({}, op.node, { blockId: crypto.randomUUID() }) }
      if (
        op.type === 'split_node' &&
        op.path.length === 1 &&
        'type' in op.properties &&
        op.properties.type === 'pre'
      )
        op = {
          ...op,
          properties: Object.assign({}, op.properties, { blockId: crypto.randomUUID() }),
        }
    }
    const outer = e.history === h
    if (outer && !replay) e.history = { undos: [], redos: [] }
    try {
      if (op.type !== 'set_selection') {
        const copy = structuredClone(op)
        if (current) current.push(copy)
        else if (typing) typing.push(copy)
        else {
          const batch = [copy]
          typing = batch
          record(batch)
          queueMicrotask(() => {
            if (!composing && typing === batch) typing = undefined
          })
        }
      }
      apply(op)
    } finally {
      if (outer) e.history = h
    }
  }
  function step(direction: 'undo' | 'redo') {
    if (current || composing || e.isDisabled()) return
    let operations: Op[]
    replay = true
    try {
      operations = run(direction, () => (direction === 'undo' ? undo : redo).call(e))
    } finally {
      replay = false
    }
    // Emit the actual ordered operations, not the original undo record.
    if (operations.length) onReplay?.(direction, operations)
  }
  e.undo = () => step('undo')
  e.redo = () => step('redo')
  const events = new AbortController()
  const options = { capture: true, signal: events.signal }
  root.addEventListener(
    'compositionstart',
    () => {
      typing = undefined
      composing = true
    },
    options,
  )
  root.addEventListener(
    'compositionend',
    () => {
      composing = false
      typing = undefined
    },
    options,
  )
  function handle(ev: Event, forward: boolean) {
    ev.preventDefault()
    ev.stopImmediatePropagation()
    if (forward) e.redo()
    else e.undo()
  }
  root.addEventListener(
    'keydown',
    (ev) => {
      if (!(ev.metaKey || ev.ctrlKey) || ev.altKey) return
      const key = ev.key.toLowerCase()
      if (key === 'z' || key === 'y') handle(ev, key === 'y' || ev.shiftKey)
    },
    options,
  )
  root.addEventListener(
    'beforeinput',
    (ev) => {
      if (ev.inputType === 'historyUndo' || ev.inputType === 'historyRedo')
        handle(ev, ev.inputType === 'historyRedo')
    },
    options,
  )
  const controller = {
    run,
    dispose() {
      if (active.get(editor) !== controller) return
      events.abort()
      active.delete(editor)
      e.apply = apply
      e.undo = undo
      e.redo = redo
      h.undos = []
      h.redos = []
    },
  }
  active.set(editor, controller)
  return controller
}

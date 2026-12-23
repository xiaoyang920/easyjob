import { Editor, Extension } from '@tiptap/core'
import { collab, getVersion, sendableSteps } from 'prosemirror-collab'
import { extensions, schema, schemaVersion } from '../editor/tiptap/schema'
import { protectPeerHistory } from '../editor/tiptap/rebaseGuard'
import { receiveBatch } from '../editor/tiptap/receiveBatch'
import { openAuthenticatedSocket } from '../utils/authSession'
import { presence, presencePlugin, type Peer } from './presence'
import { batchPrefix } from './batch'
import { validateDocument } from './validate'

async function digest(text: string) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, '0')).join('')
}
type Pending = { client: string; op: string; base: number; steps: unknown[] }
export type Confirmed = { role: string; hash: string; version: number }
export function connectDraft(
  host: HTMLElement,
  session: string,
  report: (text: string) => void,
  onEditor: (e: Editor) => void,
  onConfirmed: (head: Confirmed | null) => void = () => {},
  online: (peers: Peer[]) => void = () => {},
) {
  const client = crypto.randomUUID()
  const token = localStorage.getItem('token')
  let user = '',
    confirmed = '',
    hash = '',
    role = '',
    editor: Editor | undefined
  let socket: WebSocket | undefined, pending: Pending | undefined
  let pausedForExport = false
  let stopped = false,
    busy = false,
    dirty = false,
    ready = false
  let retry = 0,
    alarm = 0,
    heartbeat = 0,
    timeout = 0
  function publishSelection() {
    if (
      !ready ||
      stopped ||
      !editor ||
      socket?.readyState !== WebSocket.OPEN ||
      editor.view.composing
    )
      return
    const state = editor.state
    const { anchor, head } = state.selection
    const visible = editor.isFocused && !sendableSteps(state)
    socket.send(
      JSON.stringify({
        type: 'presence',
        session,
        version: getVersion(state),
        anchor: visible ? anchor : -1,
        head: visible ? head : -1,
      }),
    )
  }
  const presenceTimer = window.setInterval(publishSelection, 1000)
  function lock() {
    onConfirmed(null)
    online([])
    if (editor && !editor.isDestroyed) editor.view.dispatch(editor.state.tr.setMeta(presence, []))
    ready = false
    editor?.setEditable(false, false)
  }
  function preserveReadOnly() {
    busy = false
    window.clearTimeout(timeout)
    pending = undefined
    pausedForExport = true
    lock()
    report('已变更为只读，未同步的修改保留在本页，请先导出再重新打开')
  }
  function stop(message: string) {
    stopped = true
    lock()
    window.clearTimeout(alarm)
    window.clearTimeout(timeout)
    window.clearInterval(heartbeat)
    window.clearInterval(presenceTimer)
    socket?.close()
    report(message)
  }
  function schedule(delay = 40) {
    if (pausedForExport || stopped || busy || socket?.readyState !== WebSocket.OPEN) return
    window.clearTimeout(alarm)
    alarm = window.setTimeout(send, delay)
  }
  function send() {
    const s = socket
    if (pausedForExport || stopped || busy || s?.readyState !== WebSocket.OPEN) return
    if (localStorage.getItem('token') !== token) return stop('登录状态已变化，请重新打开文档')
    if (editor?.view.composing) {
      schedule(100)
      return
    }
    const base = editor ? getVersion(editor.state) : -1
    const local = editor && sendableSteps(editor.state)
    if (!pending && ready && local && !dirty) {
      if (role === 'VIEWER') return preserveReadOnly()
      const steps = batchPrefix(local)
      if (!steps.length) return stop('单次操作过大，已保留本页修改，请导出本地版本')
      pending = {
        client,
        op: crypto.randomUUID(),
        base,
        steps,
      }
    }
    // On reconnect pull from the last confirmed boundary first. If no
    // commit exists at that version, resend the exact in-flight request.
    const packet =
      pending && ready && !dirty ? { type: 'submit', ...pending } : { type: 'pull', base }
    dirty = false
    const encoded = JSON.stringify({ ...packet, session, schema: schemaVersion })
    if (new TextEncoder().encode(encoded).length > 131072)
      return stop('修改过大，已暂停同步，请导出本地版本')
    busy = true
    timeout = window.setTimeout(() => s.close(), 10000)
    s.send(encoded)
  }
  async function receive(s: WebSocket, raw: string) {
    if (stopped || s !== socket) return
    const data = JSON.parse(raw)
    if (data.type === 'readonly') return preserveReadOnly()
    if (data.type === 'presence') {
      if (!editor || !ready || editor.view.composing) return
      online(data.peers)
      if (!busy) editor.view.dispatch(editor.state.tr.setMeta(presence, data.peers))
      return
    }
    if (data.type === 'changed') {
      dirty = true
      schedule(0)
      return
    }
    if (!busy || data.schema !== schemaVersion || (user && data.user !== user)) throw Error()
    user = data.user
    role = data.role
    if (data.type === 'snapshot') {
      if (editor || (await digest(data.doc)) !== data.hash) throw Error()
      if (stopped || socket !== s) return
      confirmed = data.doc
      hash = data.hash
      const doc = JSON.parse(confirmed)
      validateDocument(schema.nodeFromJSON(doc))
      editor = new Editor({
        element: host,
        content: doc,
        editable: false,
        extensions: [
          ...extensions(),
          Extension.create({
            name: 'draftCollab',
            addProseMirrorPlugins: () => [
              collab({ version: data.head, clientID: client }),
              presencePlugin(),
              protectPeerHistory(() => report('撤销会删除对方的修改，已阻止')),
            ],
          }),
        ],
        onTransaction({ editor: e, transaction }) {
          if (transaction.docChanged && sendableSteps(e.state)) {
            onConfirmed(null)
            report('同步中…')
            schedule()
          }
        },
      })
      if (JSON.stringify(editor.getJSON()) !== confirmed) throw Error()
      onEditor(editor)
    } else if (data.type === 'commit' && editor) {
      const json: unknown[] = JSON.parse(data.steps)
      if (
        !json.length ||
        data.base !== getVersion(editor.state) ||
        data.base + json.length !== data.version
      )
        throw Error()
      const own = data.client === client && data.author === user
      if (
        own &&
        (!pending || data.op !== pending.op || data.steps !== JSON.stringify(pending.steps))
      )
        throw Error()
      const base = editor.schema.nodeFromJSON(JSON.parse(confirmed))
      const state = editor.state
      const { doc, tr } = receiveBatch(editor, base, json, own ? client : 'peer')
      validateDocument(doc)
      const next = JSON.stringify(doc.toJSON())
      if ((await digest(next)) !== data.hash) throw Error()
      if (stopped || socket !== s) return
      // Network and IME may change the local state while the hash is pending.
      if (editor.view.composing || editor.state !== state) {
        busy = false
        window.clearTimeout(timeout)
        dirty = true
        schedule(60)
        return
      }
      editor.view.dispatch(tr)
      if (getVersion(editor.state) !== data.version) throw Error()
      confirmed = next
      hash = data.hash
      pending = undefined
    } else if (
      data.type !== 'ready' ||
      !editor ||
      getVersion(editor.state) !== data.head ||
      hash !== data.hash
    )
      throw Error()
    busy = false
    window.clearTimeout(timeout)
    const local = sendableSteps(editor.state)
    if (!local && JSON.stringify(editor.getJSON()) !== confirmed) throw Error()
    if (data.head > getVersion(editor.state)) {
      dirty = true
      schedule(0)
      return
    }
    if (local && role === 'VIEWER') return preserveReadOnly()
    ready = true
    retry = 0
    if (editor.isEditable !== (role !== 'VIEWER')) editor.setEditable(role !== 'VIEWER', false)
    onConfirmed(local ? null : { role, hash, version: data.head })
    report(local ? '同步中…' : (role === 'VIEWER' ? '只读' : '已同步') + ' · 版本 ' + data.head)
    if (dirty || local) schedule(0)
  }
  function connect() {
    if (!token || token !== localStorage.getItem('token')) return stop('请重新登录')
    const s = (socket = openAuthenticatedSocket('/ws/draft', token))
    s.onopen = () => {
      dirty = true
      schedule(0)
    }
    s.onmessage = (ev) =>
      receive(s, ev.data).catch(() => {
        if (socket === s) stop('文档冲突或校验失败，请导出本地版本')
      })
    s.onclose = (ev) => {
      if (stopped || socket !== s) return
      socket = undefined
      busy = false
      window.clearTimeout(timeout)
      if (ev.code === 1008) return stop('没有访问权限、协同已结束或登录已失效')
      if (ev.code === 1007) return stop('提交未通过校验，请导出本地版本')
      if (pausedForExport) return
      if (retry >= 6) return stop('连接失败，已保留当前页面内容')
      lock()
      report('离线只读 · 正在重连')
      alarm = window.setTimeout(connect, Math.min(500 * 2 ** retry++, 8000))
    }
  }
  heartbeat = window.setInterval(() => {
    dirty = true
    schedule(0)
  }, 5000)
  connect()
  return () => {
    stop('已关闭')
    editor?.destroy()
  }
}

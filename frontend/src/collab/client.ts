import type { Node } from '@tiptap/pm/model'
import { Editor, Extension } from '@tiptap/core'
import { collab, getVersion, sendableSteps } from 'prosemirror-collab'
import { extensions, schema, schemaVersion, writeHTML } from '../editor/tiptap/schema'
import { protectPeerHistory } from '../editor/tiptap/rebaseGuard'
import { applySteps, receiveBatch } from '../editor/tiptap/receiveBatch'
import { openAuthenticatedSocket } from '../utils/authSession'
import { bindDraftSession } from './session'
import { eventBus, EVENT_AUTH_CHANGED, EVENT_AUTH_EXPIRED } from '../utils/eventBus'
import { presence, presencePlugin, type Peer } from './presence'
import { batchPrefix, commitGroups, textInsert } from './batch'
import { commentPlugin, commentsKey } from './comments'
import { selectionPlugin } from './assistant'
import { validateDocument } from './validate'
import { backupKey, capture, readBackup, recoveryBlock, replay, type Pending } from './recovery'
type Backup = NonNullable<ReturnType<typeof readBackup>>

async function digest(text: string) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, '0')).join('')
}
export type RecoveryNotice = {
  savedAt: number
  preview: string
  reason: string
  restore: () => void
  discard: () => void
  html: () => string
}
export type Confirmed = { role: string; user: string; hash: string; version: number }
export function connectDraft(
  host: HTMLElement,
  session: string,
  report: (text: string) => void,
  onEditor: (e: Editor) => void,
  onConfirmed: (head: Confirmed | null) => void = () => {},
  online: (peers: Peer[]) => void = () => {},
  onRecovery: (notice: RecoveryNotice | null) => void = () => {},
  onStorageError: (failed: boolean) => void = () => {},
  onDiscussion?: (event: 'changed' | 'locked') => void,
) {
  const client = crypto.randomUUID()
  const sessionToken = bindDraftSession()
  let user = '',
    confirmed = '',
    hash = '',
    role = '',
    editor: Editor | undefined
  let confirmedDoc: Node | undefined
  let socket: WebSocket | undefined, pending: Pending | undefined
  let backup: Backup | null = null
  let restoring = false,
    saveTimer = 0,
    saved = false
  let pausedForExport = false
  let draining = '',
    acknowledged = false,
    releaseTimer = 0
  function resetDrain() {
    window.clearTimeout(releaseTimer)
    draining = ''
    acknowledged = false
  }
  function acknowledge(s: WebSocket, ok: boolean) {
    if (!draining || acknowledged || s.readyState !== WebSocket.OPEN) return
    acknowledged = true
    s.send(
      JSON.stringify({
        type: 'drain_ack',
        session,
        nonce: draining,
        ok,
        version: editor ? getVersion(editor.state) : -1,
        hash,
      }),
    )
  }
  let stopped = false,
    busy = false,
    dirty = false,
    ready = false
  let retry = 0,
    alarm = 0,
    heartbeat = 0,
    timeout = 0
  // When several writers race from the same version, let their retries
  // spread out. A fixed deadline also coalesces changed frames without
  // postponing progress under a continuous stream of notifications.
  let retryAfter = 0
  let lastCursor = '',
    lastSent = 0
  let hasCursor = false
  function publishSelection() {
    if (!ready || stopped || !editor || socket?.readyState !== WebSocket.OPEN) return
    const state = editor.state
    // Keep the last editing position when the user opens a toolbar, a panel or another tab.
    // Presence coordinates always refer to the confirmed document.
    let { anchor, head } = state.selection
    const steps = sendableSteps(state)?.steps
    if (hasCursor && steps) {
      for (let i = steps.length - 1; i >= 0; i--) {
        const inverse = steps[i]!.getMap().invert()
        anchor = inverse.map(anchor)
        head = inverse.map(head)
      }
    }
    const frame = JSON.stringify({
      type: 'presence',
      session,
      version: getVersion(state),
      anchor: hasCursor ? anchor : -1,
      head: hasCursor ? head : -1,
    })
    const now = performance.now()
    if (frame === lastCursor && now - lastSent < 2800) return
    socket.send(frame)
    lastCursor = frame
    lastSent = now
  }
  const presenceTimer = window.setInterval(publishSelection, 1000)
  // Use the server-authenticated identity, never a user ID from the route.
  function clearBackup() {
    try {
      sessionStorage.removeItem(backupKey(session, user))
      saved = false
      onStorageError(false)
    } catch {
      onStorageError(true)
    }
  }
  function checkpoint() {
    window.clearTimeout(saveTimer)
    saveTimer = 0
    if (!editor || editor.isDestroyed || !user || backup) return
    try {
      const record = capture(editor.state, hash, pending)
      if (!record) {
        if (saved) clearBackup()
        return
      }
      sessionStorage.setItem(backupKey(session, user), JSON.stringify(record))
      saved = true
      onStorageError(false)
    } catch {
      onStorageError(true)
    }
  }
  function showBackup(record: Backup, reason: string) {
    onRecovery({
      savedAt: record.savedAt,
      preview: record.preview,
      reason,
      html: () => writeHTML(schema.nodeFromJSON(JSON.parse(record.doc)), document),
      restore() {
        if (reason || backup !== record || !ready || stopped || restoring) return
        // Pull once more before replaying. A peer may have committed while
        // the user was deciding or the owner may have changed our role.
        restoring = dirty = true
        showBackup(record, '正在核对服务器版本')
        schedule(0)
      },
      discard() {
        if (backup !== record) return
        restoring = false
        backup = null
        clearBackup()
        onRecovery(null)
        dirty = true
        schedule(0)
      },
    })
  }
  function resolveBackup(record: Backup, version: number) {
    if (version > record.base && record.doc === confirmed) {
      // A submit succeeded but the tab disappeared before seeing its ACK.
      clearBackup()
    } else {
      const reason = recoveryBlock(record, role, version, hash)
      if (!restoring || reason) {
        restoring = false
        showBackup(record, reason)
        return false
      }
      if (!editor || dirty) return false
      let plan
      try {
        plan = replay(editor.state, record)
      } catch {
        restoring = false
        showBackup(record, '本地修改未通过校验')
        return false
      }
      // A dispatch failure must stop the connection instead of submitting a partial replay.
      for (const tr of plan.transactions) editor.view.dispatch(tr)
      if (JSON.stringify(editor.getJSON()) !== record.doc) throw Error()
      pending = plan.pending
    }
    backup = null
    restoring = false
    onRecovery(null)
    return true
  }
  function lock() {
    resetDrain()
    lastCursor = ''
    checkpoint()
    restoring = false
    if (backup) showBackup(backup, '连接已断开')
    onConfirmed(null)
    online([])
    onDiscussion?.('locked')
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
  function sameLogin() {
    if (stopped) return false
    if (sessionToken()) return true
    stop('登录状态已变化，请重新打开文档')
    return false
  }
  function onStorage(e: StorageEvent) {
    if (e.key === 'token' || e.key === 'userId' || e.key === null) sameLogin()
  }
  function schedule(delay = 40) {
    if (pausedForExport || stopped || busy || socket?.readyState !== WebSocket.OPEN) return
    window.clearTimeout(alarm)
    const wait = draining ? delay : Math.max(delay, retryAfter - performance.now())
    alarm = window.setTimeout(send, wait)
  }
  function send() {
    const s = socket
    if (pausedForExport || stopped || busy || acknowledged || s?.readyState !== WebSocket.OPEN)
      return
    if (!sameLogin()) return
    if (editor?.view.composing) {
      schedule(100)
      return
    }
    if (draining && editor?.isEditable) editor.setEditable(false, false)
    const base = editor ? getVersion(editor.state) : -1
    const local = editor && sendableSteps(editor.state)
    if (!backup && !pending && ready && local && !dirty) {
      if (role === 'VIEWER') return preserveReadOnly()
      const steps = batchPrefix(local)
      if (!steps.length) return stop('单次操作过大，已保留本页修改，请导出本地版本')
      pending = {
        client,
        op: crypto.randomUUID(),
        base,
        steps,
      }
      checkpoint()
    }
    // On reconnect pull from the last confirmed boundary first. If no
    // commit exists at that version, resend the exact in-flight request.
    const packet =
      pending && ready && !dirty
        ? {
            type: 'submit',
            ...pending,
            catchUp: true,
            ordered: pending.steps.length === 1 && textInsert(pending.steps[0]),
          }
        : { type: 'pull', base, catchUp: true, comments: !!onDiscussion }
    dirty = false
    const encoded = JSON.stringify({ ...packet, session, schema: schemaVersion, wideTail: true })
    if (new TextEncoder().encode(encoded).length > 131072)
      return stop('修改过大，已暂停同步，请导出本地版本')
    busy = true
    timeout = window.setTimeout(() => s.close(), 10000)
    s.send(encoded)
  }
  async function receive(s: WebSocket, raw: string) {
    if (s !== socket || !sameLogin()) return
    const data = JSON.parse(raw)
    if (data.type === 'comments') return onDiscussion?.('changed')
    if (data.type === 'closed') return stop('协作已结束，当前页面为只读')
    if (data.type === 'drain') {
      draining = data.nonce
      acknowledged = false
      window.clearTimeout(releaseTimer)
      releaseTimer = window.setTimeout(() => s.close(), 15000)
      onConfirmed(null)
      if (editor?.isEditable && !editor.view.composing) editor.setEditable(false, false)
      report('正在等待所有编辑端同步，编辑已暂停…')
      if (backup || pausedForExport) return acknowledge(s, false)
      dirty = true
      schedule(0)
      return
    }
    if (data.type === 'resume') {
      if (draining !== data.nonce) return
      resetDrain()
      if (pausedForExport) return report('已变更为只读，请导出未同步的本地修改')
      dirty = true
      schedule(0)
      return
    }
    if (data.type === 'readonly') return preserveReadOnly()
    if (data.type === 'presence') {
      if (!editor || !ready || editor.view.composing) return
      online(data.peers)
      if (!busy) editor.view.dispatch(editor.state.tr.setMeta(presence, data.peers))
      return
    }
    if (data.type === 'changed') {
      onConfirmed(null)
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
              selectionPlugin(),
              commentPlugin(),
              protectPeerHistory(() => report('撤销会删除对方的修改，已阻止')),
            ],
          }),
        ],
        onFocus() {
          hasCursor = true
        },
        onTransaction({ editor: e, transaction }) {
          if (!backup && transaction.docChanged && sendableSteps(e.state)) {
            if (!saveTimer) saveTimer = window.setTimeout(checkpoint, 150)
            onConfirmed(null)
            report('同步中…')
            schedule()
          }
        },
      })
      if (JSON.stringify(editor.getJSON()) !== confirmed) throw Error()
      confirmedDoc = editor.state.doc
      onEditor(editor)
      try {
        backup = readBackup(sessionStorage.getItem(backupKey(session, user)))
        saved = !!backup
      } catch {
        onStorageError(true)
      }
    } else if (data.type === 'commit' && editor) {
      const following = data.following ?? []
      if (!Array.isArray(following) || following.length > 63) throw Error()
      // Check each commit independently, including our own lost ACK. If the
      // editor changes during hashing, resume from the last confirmed boundary.
      // ProseMirror nodes are immutable. Reuse the verified base across commits.
      if (!confirmedDoc) throw Error()
      let base: Node = confirmedDoc
      const groups = commitGroups(
        [data, ...following],
        getVersion(editor.state),
        data.head,
        user,
        sendableSteps(editor.state),
      )
      for (const group of groups) {
        const { batch } = group[group.length - 1]!
        const json = group.flatMap((part) => part.steps)
        const own =
          batch.author === user &&
          (batch.client === client ||
            (pending && batch.client === pending.client && batch.op === pending.op))
        if (
          own &&
          (!pending || batch.op !== pending.op || batch.steps !== JSON.stringify(pending.steps))
        )
          throw Error()
        const state = editor.state
        const { doc, tr, steps } = receiveBatch(editor, base, json, own ? client : 'peer')
        if (commentsKey.getState(state))
          tr.setMeta(commentsKey, { maps: steps.map((step) => step.getMap()) })
        validateDocument(doc)
        const next = JSON.stringify(doc.toJSON())
        // Verify intermediate documents even when a single transaction renders
        // the whole sequence. Never expose a partially verified group.
        let intermediate = base
        const checks = group.map((part, i) => {
          if (i === group.length - 1) return digest(next)
          intermediate = applySteps(intermediate, part.steps)
          validateDocument(intermediate)
          return digest(JSON.stringify(intermediate.toJSON()))
        })
        const hashes = await Promise.all(checks)
        if (group.some((part, i) => hashes[i] !== part.batch.hash)) throw Error()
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
        if (getVersion(editor.state) !== batch.version) throw Error()
        base = doc
        confirmedDoc = doc
        confirmed = next
        hash = batch.hash
        // An ordered insert can be acknowledged after several pages of peers.
        // Verify its mapped text against ProseMirror's actual pending prefix.
        const remaining = sendableSteps(editor.state)
        if (
          pending &&
          !own &&
          remaining &&
          batch.version < data.head &&
          pending.steps.length === 1 &&
          textInsert(pending.steps[0])
        ) {
          pending = { ...pending, steps: [remaining.steps[0]!.toJSON()] }
        } else {
          if (pending && !own && remaining) retryAfter = performance.now() + Math.random() * 100
          pending = undefined
        }
        checkpoint()
      }
    } else if (
      data.type !== 'ready' ||
      !editor ||
      getVersion(editor.state) !== data.head ||
      hash !== data.hash
    )
      throw Error()
    busy = false
    window.clearTimeout(timeout)
    if (!sendableSteps(editor.state) && !editor.state.doc.eq(confirmedDoc!)) throw Error()
    if (data.head > getVersion(editor.state)) {
      dirty = true
      schedule(0)
      return
    }
    ready = true
    retry = 0
    if (draining) {
      if (backup || role === 'VIEWER') return acknowledge(s, false)
      if (editor.view.composing || dirty || pending || sendableSteps(editor.state)) {
        schedule(0)
        return
      }
      if (editor.isEditable) editor.setEditable(false, false)
      report('已同步，正在等待其他编辑端确认…')
      acknowledge(s, true)
      return
    }
    if (backup && !resolveBackup(backup, data.head)) {
      report('正在查看服务器版本 · 有本地修改待处理')
      if (dirty) schedule(0)
      return
    }
    const local = sendableSteps(editor.state)
    if (local && role === 'VIEWER') return preserveReadOnly()
    if (editor.isEditable !== (role !== 'VIEWER')) editor.setEditable(role !== 'VIEWER', false)
    onConfirmed(local || dirty ? null : { role, user, hash, version: data.head })
    report(local || dirty ? '同步中…' : role === 'VIEWER' ? '只读' : '已同步')
    if (dirty || local) schedule(0)
  }
  function connect() {
    const token = sessionToken()
    if (!token) return stop('请重新登录')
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
  function onVisibility() {
    if (document.hidden) checkpoint()
  }
  document.addEventListener('visibilitychange', onVisibility)
  window.addEventListener('pagehide', checkpoint)
  window.addEventListener('storage', onStorage)
  eventBus.on(EVENT_AUTH_CHANGED, sameLogin)
  eventBus.on(EVENT_AUTH_EXPIRED, sameLogin)
  return () => {
    eventBus.off(EVENT_AUTH_EXPIRED, sameLogin)
    eventBus.off(EVENT_AUTH_CHANGED, sameLogin)
    window.removeEventListener('storage', onStorage)
    document.removeEventListener('visibilitychange', onVisibility)
    window.removeEventListener('pagehide', checkpoint)
    stop('已关闭')
    editor?.destroy()
  }
}

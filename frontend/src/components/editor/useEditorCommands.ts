import { isolateLines, toggleCodeBlockLines } from '@/editor/tiptap/lineFormat'
import { computed, nextTick, ref, type Ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { Editor } from '@tiptap/core'
import type { EditorProps } from '@tiptap/pm/view'
import type { EditorState, Transaction } from '@tiptap/pm/state'
import { closeHistory } from '@tiptap/pm/history'
import { handleBlockTab } from '@/editor/tiptap/indent'
import { articleImage } from '@/editor/tiptap/schema'
import { activeCell, insertArticleTable } from '@/editor/tiptap/table'
import { safeHtml } from '@/utils/safeHtml'
import { uploadFile } from '@/utils/upload'

export function useEditorCommands(
  editor: Ref<Editor | undefined>,
  tableState: Ref<EditorState | undefined>,
  root: Ref<HTMLElement | undefined>,
  fileInput: Ref<HTMLInputElement | undefined>,
  allowUpload: () => boolean,
) {
  const current = () => editor.value!
  let epoch = 0
  const commands = [
    { key: 'h1', label: '一级标题' },
    { key: 'h2', label: '二级标题' },
    { key: 'h3', label: '三级标题' },
    { key: 'ul', label: '无序列表' },
    { key: 'ol', label: '有序列表' },
    { key: 'quote', label: '引用' },
    { key: 'code', label: '代码块' },
    { key: 'hr', label: '分割线' },
    { key: 'table', label: '表格 · 3 × 3' },
    { key: 'image', label: '插入图片' },
  ]
  const active = ref(0)
  const menu = ref<{
    query: string
    from: number
    to: number
    style: { left: string; top: string }
  }>()
  const filtered = computed(() =>
    commands
      .filter((item) => item.key !== 'table' || tableState.value?.selection.$from.depth === 1)
      .filter((item) => allowUpload() || item.key !== 'image')
      .filter(
        (c) =>
          c.key.startsWith(menu.value?.query || '') || c.label.includes(menu.value?.query || ''),
      ),
  )
  function refreshSlash() {
    const e = editor.value
    if (!e || e.isDestroyed || !e.isEditable || e.view.composing || !e.isFocused) return
    const { empty, $from } = e.state.selection
    const text = $from.parent.textContent
    if (
      !empty ||
      $from.parent.type.name !== 'paragraph' ||
      $from.parentOffset !== text.length ||
      !/^\/[^\s/]{0,12}$/.test(text)
    ) {
      menu.value = undefined
      return
    }
    const box = e.view.coordsAtPos($from.pos)
    if (menu.value?.query !== text.slice(1)) active.value = 0
    menu.value = {
      query: text.slice(1),
      from: $from.start(),
      to: $from.pos,
      style: {
        left: Math.max(8, Math.min(innerWidth - 226, box.left)) + 'px',
        top: Math.max(8, Math.min(innerHeight - 284, box.bottom + 6)) + 'px',
      },
    }
  }
  function execute(key: string) {
    const e = current()
    const range = menu.value
    menu.value = undefined
    if (
      !e.isEditable ||
      e.view.composing ||
      !range ||
      range.to > e.state.doc.content.size ||
      e.state.selection.from !== range.to ||
      !e.state.selection.empty ||
      e.state.doc.textBetween(range.from, range.to) !== '/' + range.query
    )
      return
    if (key === 'table') {
      const { empty, $from } = e.state.selection
      if (empty && $from.depth === 1 && $from.start() === range.from && $from.end() === range.to)
        insertArticleTable(e, 3, 3, true)
      return
    }
    const chain = e
      .chain()
      .focus()
      .command(({ tr }) => {
        closeHistory(tr)
        return true
      })
      .deleteRange({ from: range.from, to: range.to })
    if (['h1', 'h2', 'h3', 'ul', 'ol', 'quote', 'code'].includes(key)) chain.command(isolateLines)
    if (key.startsWith('h') && key !== 'hr')
      chain.setHeading({ level: Number(key[1]) as 1 | 2 | 3 })
    if (key === 'ul') chain.toggleBulletList()
    if (key === 'ol') chain.toggleOrderedList()
    if (key === 'quote') chain.toggleBlockquote()
    if (key === 'code') chain.command(toggleCodeBlockLines)
    if (key === 'hr') chain.setHorizontalRule()
    chain.run()
    e.view.dispatch(closeHistory(e.state.tr))
    if (key === 'image' && allowUpload()) fileInput.value?.click()
  }
  function slashKeys(ev: KeyboardEvent) {
    if (!menu.value || ev.isComposing || ev.keyCode === 229) return false
    const items = filtered.value
    if (ev.key === 'Escape') {
      menu.value = undefined
      ev.stopPropagation()
      return true
    }
    if (!items.length) return false
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      active.value =
        (active.value + (ev.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
      nextTick(() =>
        root.value
          ?.querySelector('.slash [aria-selected=true]')
          ?.scrollIntoView({ block: 'nearest' }),
      )
      return true
    }
    if (ev.key === 'Enter') {
      execute(items[active.value].key)
      return true
    }
    return false
  }
  async function link() {
    const e = current(),
      id = epoch
    const initial = e.state.doc,
      selection = e.state.selection
    try {
      const { value: url } = await ElMessageBox.prompt('输入链接地址，留空可取消链接', '编辑链接', {
        inputValue: e.getAttributes('link').href ?? '',
        inputPattern: /^(?:(?:https?:\/\/|mailto:)[^\s\\\x00-\x1f]+|\/(?!\/)[^\s\\\x00-\x1f]*)?$/i,
        inputErrorMessage: '请使用网站地址、邮件地址或站内路径',
      })
      if (e.isDestroyed || !e.isEditable || id !== epoch || e.view.composing) return
      if (initial !== e.state.doc || !selection.eq(e.state.selection))
        return ElMessage.info('正文或选区已变化，请重新选择链接文字')
      const chain = e.chain().focus().extendMarkRange('link')
      if (url) chain.setLink({ href: url }).run()
      else chain.unsetLink().run()
    } catch {
      /* Cancelled dialog */
    }
  }
  const pending = new Map<symbol, number>()
  async function upload(file: File, pos: number) {
    if (
      !editor.value?.isEditable ||
      editor.value.view.composing ||
      editor.value.isActive('codeBlock')
    )
      return
    if (!allowUpload()) return ElMessage.info('请在登录后的写文章页上传图片')
    if (!/^image\/(png|jpeg|gif|webp)$/i.test(file.type) || file.size > 15 * 1024 * 1024)
      return ElMessage.warning('请选择不超过 15 MB 的 PNG、JPEG、GIF 或 WebP 图片')
    const id = Symbol(),
      e = current()
    pending.set(id, pos)
    try {
      const result = await uploadFile({ file, url: '/file/upload-article-image' })
      const at = pending.get(id)
      if (at === undefined || e.isDestroyed || !e.isEditable || root.value?.closest('[inert]'))
        return
      if (
        e.view.composing ||
        at > e.state.doc.content.size ||
        e.state.doc.resolve(at).parent.type.spec.code
      ) {
        ElMessage.info('插入位置已变化，请重新选择图片')
        return
      }
      const src = result.data?.url
      if (result.code !== 200 || !articleImage(src)) throw Error('图片上传失败或返回地址不受支持')
      if (
        !e.commands.insertContentAt(
          at,
          { type: 'image', attrs: { src, alt: file.name.slice(0, 512) } },
          { updateSelection: false },
        )
      )
        throw Error('无法在这里插入图片')
    } catch (error) {
      if (pending.has(id)) ElMessage.error(error instanceof Error ? error.message : '图片上传失败')
    } finally {
      pending.delete(id)
    }
  }
  function pickFile() {
    const input = fileInput.value!,
      file = input.files?.[0]
    input.value = ''
    if (file) void upload(file, current().state.selection.from)
  }

  function resetCommands() {
    epoch++
    pending.clear()
    menu.value = undefined
  }
  function trackCommands(tr: Transaction) {
    for (const [id, pos] of pending) {
      const mapped = tr.mapping.mapResult(pos)
      if (mapped.deleted) pending.delete(id)
      else pending.set(id, mapped.pos)
    }

    if (tr.docChanged || tr.selectionSet) nextTick(refreshSlash)
  }
  let releaseTab = false
  const editorProps: EditorProps = {
    decorations: activeCell,
    handleKeyDown: (view, ev) => slashKeys(ev) || handleBlockTab(view, ev),
    transformPastedHTML: (html) => safeHtml(html),
    handlePaste: (view, ev) => {
      const f = ev.clipboardData?.files[0]
      if (!f) return false
      void upload(f, view.state.selection.from)
      return true
    },
    handleDrop: (view, ev, _slice, moved) => {
      const file = ev.dataTransfer?.files[0]
      if (!file || moved) return false
      void upload(
        file,
        view.posAtCoords({ left: ev.clientX, top: ev.clientY })?.pos ?? view.state.selection.from,
      )
      return true
    },
    handleDOMEvents: {
      // Escape then Tab leaves the editor using the native focus order.
      // DOM handlers can skip the keymaps without preventing the default.
      keydown: (view, ev) => {
        const release = releaseTab && ev.key === 'Tab'
        releaseTab = ev.key === 'Escape' && !menu.value && !view.composing && !ev.isComposing
        return release
      },
      blur: () => {
        releaseTab = false
        return false
      },
      compositionstart: () => {
        menu.value = undefined
        return false
      },
      compositionend: () => {
        requestAnimationFrame(refreshSlash)
        return false
      },
    },
  }
  return {
    menu,
    filtered,
    active,
    execute,
    link,
    pickFile,
    editorProps,
    trackCommands,
    resetCommands,
  }
}

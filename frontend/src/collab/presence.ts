import { Plugin, PluginKey } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { getVersion, sendableSteps } from 'prosemirror-collab'
export type Peer = { user: string; name: string; version: number; anchor: number; head: number }
export const presence = new PluginKey<DecorationSet>('presence')
export function peerColor(id: string) {
  const n = Array.from(id).reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 0)
  return 'hsl(' + ((n * 137) % 360) + ' 64% 42%)'
}
export function presencePlugin() {
  return new Plugin<DecorationSet>({
    key: presence,
    state: {
      init: () => DecorationSet.empty,
      apply(tr, old, prev) {
        const peers = tr.getMeta(presence) as Peer[] | undefined
        if (!peers) return tr.docChanged ? DecorationSet.empty : old
        if (sendableSteps(prev)) return DecorationSet.empty
        const widgets: Decoration[] = []
        for (const peer of peers) {
          const { head, anchor, user } = peer
          if (
            peer.version !== getVersion(prev) ||
            !Number.isInteger(head) ||
            !Number.isInteger(anchor) ||
            Math.min(head, anchor) < 0 ||
            Math.max(head, anchor) > tr.doc.content.size
          )
            continue
          const color = peerColor(user)
          if (head !== anchor)
            widgets.push(
              Decoration.inline(Math.min(head, anchor), Math.max(head, anchor), {
                style: 'background:color-mix(in srgb,' + color + ' 18%,transparent)',
              }),
            )
          widgets.push(
            Decoration.widget(
              head,
              () => {
                const caret = document.createElement('span')
                caret.className = 'peer-caret'
                caret.setAttribute('aria-hidden', 'true')
                caret.style.setProperty('--peer', color)
                caret.dataset.name = peer.name || user
                return caret
              },
              { key: user + ':' + peer.name, side: -1 },
            ),
          )
        }
        return DecorationSet.create(tr.doc, widgets)
      },
    },
    props: { decorations: (state) => presence.getState(state) },
  })
}

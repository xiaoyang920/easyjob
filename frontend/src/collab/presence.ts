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
        // Keep remote carets attached through typing, composition and rebase.
        if (!peers) return tr.docChanged ? old.map(tr.mapping, tr.doc) : old
        const pending = sendableSteps(prev)?.steps.map((step) => step.getMap())
        const version = getVersion(prev)
        const widgets: Decoration[] = []
        for (const peer of peers) {
          const { user } = peer
          let { head, anchor } = peer
          if (peer.version !== version) {
            // The next heartbeat will supply fresh coordinates. Never apply offsets
            // from a different base or retain a peer absent from this full roster.
            widgets.push(...old.find(undefined, undefined, (spec) => spec.user === user))
            continue
          }
          if (head < 0 || anchor < 0) continue
          for (const map of pending ?? []) {
            head = map.map(head)
            anchor = map.map(anchor)
          }
          if (
            !Number.isInteger(head) ||
            !Number.isInteger(anchor) ||
            Math.min(head, anchor) < 0 ||
            Math.max(head, anchor) > tr.doc.content.size
          )
            continue
          const color = peerColor(user)
          if (head !== anchor)
            widgets.push(
              Decoration.inline(
                Math.min(head, anchor),
                Math.max(head, anchor),
                {
                  style: 'background:color-mix(in srgb,' + color + ' 18%,transparent)',
                },
                { user },
              ),
            )
          widgets.push(
            Decoration.widget(
              head,
              () => {
                const caret = document.createElement('span')
                caret.className = 'peer-caret'
                caret.setAttribute('aria-hidden', 'true')
                caret.style.setProperty('--peer', color)
                caret.dataset.user = user
                caret.dataset.name = peer.name || user
                return caret
              },
              { user, key: user + ':' + peer.name, side: -1 },
            ),
          )
        }
        return DecorationSet.create(tr.doc, widgets)
      },
    },
    props: { decorations: (state) => presence.getState(state) },
  })
}

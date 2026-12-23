import { signature } from './signature'
import { readHTML, writeHTML } from './schema'
import { safeHtml } from '@/utils/safeHtml'

// A conservative check before letting an experimental editor autosave old HTML.
// Verify source semantics independently of the parser that might discard them.
export function importDraft(html: string) {
  const parsed = readHTML(safeHtml(html), document)
  if (!html.trim() || html === '<p><br></p>') return readHTML('<p></p>', document)
  return signature(html) === signature(safeHtml(writeHTML(parsed, document))) ? parsed : null
}

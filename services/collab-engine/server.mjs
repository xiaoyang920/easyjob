// Loopback only. Run with Node 22 and the same locked frontend dependencies.
import { createServer } from 'node:http'
import { createHash } from 'node:crypto'
import { applyBatch } from '../../frontend/src/collab/validate.ts'
import { schemaVersion } from '../../frontend/src/editor/tiptap/schema.ts'

import { createRequire } from 'node:module'
import { encodeDocument } from '../../frontend/src/collab/codec.ts'
const { JSDOM } = createRequire(
  new URL('../../frontend/package.json', import.meta.url),
)('jsdom')
const dom = new JSDOM('').window.document
const secret = process.env.COLLAB_ENGINE_SECRET
if (!secret || secret.length < 32) throw Error('Set COLLAB_ENGINE_SECRET')
const hash = (s) => createHash('sha256').update(s).digest('hex')
const server = createServer(async (req, res) => {
  if (
    req.method !== 'POST' ||
    !['/internal/doc/apply-steps', '/internal/doc/codec'].includes(req.url) ||
    req.headers.authorization !== 'Bearer ' + secret
  ) {
    res.writeHead(403).end()
    return
  }
  try {
    const chunks = []
    let bytes = 0
    for await (const chunk of req) {
      bytes += chunk.length
      if (bytes > 1500000) throw Error()
      chunks.push(chunk)
    }
    const { version, doc, steps, html } = JSON.parse(
      Buffer.concat(chunks).toString('utf8'),
    )
    if (version !== schemaVersion) throw Error()
    if (req.url === '/internal/doc/codec') {
      const converted = encodeDocument(dom, { doc, html })
      if (Buffer.byteLength(converted.doc) > 1000000) throw Error()
      res
        .writeHead(200, { 'Content-Type': 'application/json' })
        .end(JSON.stringify(converted))
      return
    }
    const result = applyBatch(doc, steps)
    const encoded = JSON.stringify(result)
    if (Buffer.byteLength(encoded) > 1000000) throw Error()
    res
      .writeHead(200, { 'Content-Type': 'application/json' })
      .end(JSON.stringify({ doc: encoded, hash: hash(encoded) }))
  } catch {
    res.writeHead(422).end()
  }
})
server.requestTimeout = 5000
server.listen(Number(process.env.COLLAB_ENGINE_PORT || 3197), '127.0.0.1')

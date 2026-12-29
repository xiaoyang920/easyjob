// Loopback only. Run with Node 22 and the same locked frontend dependencies.
import { createServer } from 'node:http'
import { createHash } from 'node:crypto'
import { projectComments, selectedText } from '../../frontend/src/collab/commentRange.ts'
import { orderBatches } from './order.mjs'
import { applyBatch } from '../../frontend/src/collab/validate.ts'
import { schema, schemaVersion } from '../../frontend/src/editor/tiptap/schema.ts'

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
    !['/internal/doc/comments', '/internal/doc/order', '/internal/doc/apply-steps', '/internal/doc/codec', '/internal/doc/replay', '/internal/doc/restore'].includes(req.url) ||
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
      if (bytes > (['/internal/doc/comments','/internal/doc/replay','/internal/doc/restore'].includes(req.url) ? 2500000 : 1500000)) throw Error()
      chunks.push(chunk)
    }
    const { version, doc, steps, html, batches, target, anchors, base } = JSON.parse(
      Buffer.concat(chunks).toString('utf8'),
    )
    if (version !== schemaVersion) throw Error()
    if (req.url === '/internal/doc/comments') {
      const result = doc
        ? { quote: selectedText(schema.nodeFromJSON(doc), target) }
        : { anchors: projectComments(anchors, base, steps) }
      res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(result))
      return
    }
    if (req.url === '/internal/doc/order') {
      const ordered = orderBatches(doc, batches)
      res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(ordered))
      return
    }
    if (req.url === '/internal/doc/codec') {
      const converted = encodeDocument(dom, { doc, html })
      if (Buffer.byteLength(converted.doc) > 1000000) throw Error()
      res
        .writeHead(200, { 'Content-Type': 'application/json' })
        .end(JSON.stringify(converted))
      return
    }
    let result = doc
    let replacement
    if (req.url === '/internal/doc/replay') {
      if (!Array.isArray(batches) || !batches.length || batches.length > 100) throw Error()
      for (const batch of batches) {
        result = applyBatch(result, batch.steps)
        if (hash(JSON.stringify(result)) !== batch.hash) throw Error('Corrupt log')
      }
    } else if (req.url === '/internal/doc/restore') {
      replacement = [{
        stepType: 'replace', from: 0, to: schema.nodeFromJSON(doc).content.size,
        slice: { content: target.content },
      }]
      result = applyBatch(doc, replacement)
    } else {
      result = applyBatch(doc, steps)
    }
    const encoded = JSON.stringify(result)
    if (Buffer.byteLength(encoded) > 1000000) throw Error()
    res
      .writeHead(200, { 'Content-Type': 'application/json' })
      .end(JSON.stringify({ doc: encoded, hash: hash(encoded), steps: replacement }))
  } catch {
    res.writeHead(422).end()
  }
})
server.requestTimeout = 5000
server.listen(Number(process.env.COLLAB_ENGINE_PORT || 3197), '127.0.0.1')

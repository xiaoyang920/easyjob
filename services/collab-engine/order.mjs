import { createHash } from 'node:crypto'
import { applyBatch } from '../../frontend/src/collab/validate.ts'

// All inputs share exactly one confirmed base. Only a single unmarked text
// insertion can pass another writer here. Everything else needs a client rebase.
export function orderBatches(doc, batches) {
  if (!Array.isArray(batches) || !batches.length || batches.length > 64) throw Error()
  const accepted = []
  const inserts = []
  let encoded
  for (const { steps, allowMap } of batches) {
    const step = steps[0]
    const slice = step?.slice
    const text = slice?.content?.[0]
    const plain =
      allowMap &&
      steps.length === 1 &&
      step?.stepType === 'replace' &&
      Number.isSafeInteger(step.from) &&
      step.from === step.to &&
      !slice?.openStart &&
      !slice?.openEnd &&
      slice?.content?.length === 1 &&
      text?.type === 'text' &&
      typeof text.text === 'string' &&
      !text.marks &&
      !step.structure
    if (accepted.length && !plain) break
    try {
      let mapped = steps
      if (accepted.length) {
        // Equivalent to mapping an insertion with assoc=+1 through the
        // preceding insertions. Positions and lengths use UTF-16 code units.
        let pos = step.from
        for (const previous of inserts) if (previous.pos <= pos) pos += previous.size
        mapped = [{ ...step, from: pos, to: pos }]
      }
      const next = JSON.stringify(applyBatch(doc, mapped))
      if (Buffer.byteLength(next) > 1000000) throw Error()
      encoded = next
      accepted.push({
        steps: mapped,
        hash: createHash('sha256').update(next).digest('hex'),
      })
      if (!plain) break
      inserts.push({ pos: mapped[0].from, size: text.text.length })
      doc = JSON.parse(next)
    } catch (error) {
      // Never reject a valid prefix because a later submit was malformed.
      if (!accepted.length) throw error
      break
    }
  }
  return { doc: encoded, accepted }
}

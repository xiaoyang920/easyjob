import type { sendableSteps } from 'prosemirror-collab'

// Keep a transaction intact: a multi-step table change may only be valid
// after the last row is updated. All supported envelopes fit in 512 bytes.
export function batchPrefix(local: NonNullable<ReturnType<typeof sendableSteps>>, offset = 0) {
  const origins = local.origins
  const steps: unknown[] = []
  const encoder = new TextEncoder()
  let size = 512
  for (let i = offset; i < local.steps.length;) {
    const start = i
    while (i < origins.length && origins[i] === origins[start]) i++
    if (i - offset > 128) break
    const group = local.steps.slice(start, i).map((step) => step.toJSON())
    size += encoder.encode(JSON.stringify(group)).length
    if (size > 131072) break
    steps.push(...group)
  }
  return steps
}

type Incoming = { base: number; version: number; steps: string; hash: string; author: string }

// Only combine plain inserts, where moving pending text across the entire
// sequence is equivalent to rebasing once per commit. Keep own ACKs separate.
export function textInsert(step: any) {
  const slice = step?.slice
  return (
    step?.stepType === 'replace' &&
    step.from === step.to &&
    !slice?.openStart &&
    !slice?.openEnd &&
    slice?.content?.length === 1 &&
    slice.content[0]?.type === 'text' &&
    !slice.content[0].marks
  )
}

export function commitGroups<T extends Incoming>(
  batches: T[],
  version: number,
  head: number,
  user: string,
  local: ReturnType<typeof sendableSteps>,
) {
  const parts = batches.map((batch) => {
    const steps: unknown[] = JSON.parse(batch.steps)
    if (
      !Array.isArray(steps) ||
      !steps.length ||
      steps.length > 128 ||
      batch.base !== version ||
      batch.version !== version + steps.length ||
      batch.version > head
    )
      throw Error('Invalid commit boundary')
    version = batch.version
    return { batch, steps }
  })
  if (
    parts.length > 1 &&
    parts.every((p) => p.steps.every(textInsert)) &&
    (!local || local.steps.every((step) => textInsert(step.toJSON())))
  ) {
    // Bound concurrent hash work and leave each own ACK at its exact boundary.
    const groups: (typeof parts)[] = []
    for (const part of parts) {
      const tail = groups[groups.length - 1]
      if (
        !tail ||
        tail.length >= 16 ||
        part.batch.author === user ||
        tail[0]!.batch.author === user
      )
        groups.push([part])
      else tail.push(part)
    }
    return groups
  }
  return parts.map((part) => [part])
}

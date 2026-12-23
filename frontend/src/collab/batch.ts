import type { sendableSteps } from 'prosemirror-collab'

// Keep a transaction intact: a multi-step table change may only be valid
// after the last row is updated. All supported envelopes fit in 512 bytes.
export function batchPrefix(local: NonNullable<ReturnType<typeof sendableSteps>>) {
  const origins = local.origins
  const steps: unknown[] = []
  const encoder = new TextEncoder()
  let size = 512
  for (let i = 0; i < local.steps.length;) {
    const start = i
    while (i < origins.length && origins[i] === origins[start]) i++
    if (i > 128) break
    const group = local.steps.slice(start, i).map((step) => step.toJSON())
    size += encoder.encode(JSON.stringify(group)).length
    if (size > 131072) break
    steps.push(...group)
  }
  return steps
}

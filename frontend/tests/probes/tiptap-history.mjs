// Local-only probe. Read JSON string[] on stdin. Never print draft text.
import { readFileSync, mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { spawnSync } from 'node:child_process'
import { JSDOM } from 'jsdom'
import { readHTML, writeHTML, schema } from '../../src/editor/tiptap/schema.ts'

const dom = new JSDOM('').window.document
const samples = JSON.parse(readFileSync(0, 'utf8'))
if (
  !Array.isArray(samples) ||
  !samples.length ||
  samples.some((s) => typeof s !== 'string' || !s.trim())
)
  throw Error('Expected nonempty HTML samples')
const dir = mkdtempSync(join(tmpdir(), 'easyjob-html-'))
const jar =
  process.env.JSOUP_JAR ||
  join(process.env.HOME, '.m2/repository/org/jsoup/jsoup/1.18.3/jsoup-1.18.3.jar')
function run(cmd, args, input) {
  const r = spawnSync(cmd, args, { input, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024 })
  if (r.status !== 0)
    throw Error(cmd + ' failed. Check JDK and JSOUP_JAR. ' + (r.stderr || '').slice(0, 200))
  return r.stdout
}
function clean(html) {
  return Buffer.from(
    run('java', ['-cp', dir + ':' + jar, 'CleanDraft'], Buffer.from(html).toString('base64')),
    'base64',
  ).toString()
}
// Compare independently of PM. Normalize parser-inserted row groups, column
// wrappers and mandatory single-paragraph containers. Preserve code exactly.
function signature(html) {
  const template = dom.createElement('template')
  template.innerHTML = html
  function visit(n) {
    if (n.nodeType === 3) {
      if (n.parentElement?.closest('pre')) return [n.data]
      const text = n.data.replace(/[ \n\t\r]+/g, ' ')
      return text.trim() || n.parentElement?.matches('p,li,h1,h2,h3,h4,h5,h6,td,th') ? [text] : []
    }
    if (n.nodeType !== 1) return []
    const tag = n.localName
    const content = [...n.childNodes].flatMap(visit)
    if (['tbody', 'thead', 'tfoot'].includes(tag)) return content
    if (tag === 'colgroup' && [...n.children].every((col) => col.attributes.length === 0)) return []
    if (
      tag === 'p' &&
      n.parentElement?.matches('li,th,td,blockquote') &&
      n.parentElement.childElementCount === 1 &&
      !n.attributes.length
    )
      return content
    const attrs = [...n.attributes]
      .filter(
        (a) =>
          !(['td', 'th'].includes(tag) && a.name === 'width' && a.value === 'auto') &&
          !(['rowspan', 'colspan', 'start'].includes(a.name) && a.value === '1'),
      )
      .map((a) => [a.name, a.value])
      .sort()
    return [[tag, attrs, content]]
  }
  return JSON.stringify([...template.content.childNodes].flatMap(visit))
}
let passed = 0
try {
  const utils = resolve('../services/blog-service/src/main/java/com/easyjob/utils')
  run('javac', [
    '-cp',
    jar,
    '-d',
    dir,
    join(utils, 'ArticleTextStyle.java'),
    join(utils, 'HtmlContentSanitizer.java'),
    'tests/probes/CleanDraft.java',
  ])
  for (const [i, html] of samples.entries()) {
    const doc = readHTML(html, dom)
    const saved = clean(
      writeHTML(schema.nodeFromJSON(JSON.parse(JSON.stringify(doc.toJSON()))), dom),
    )
    const stable = doc.eq(readHTML(saved, dom))
    const original = signature(html),
      round = signature(saved)
    const same = original === round
    const result = { sample: i + 1, stable, same }
    if (!same) {
      let j = 0
      while (original[j] === round[j]) j++
      result.offset = j
    }
    console.log(result)
    if (same && stable) passed++
  }
} finally {
  rmSync(dir, { recursive: true, force: true })
}
console.log('Passed', passed, '/', samples.length)
if (passed !== samples.length) process.exitCode = 1

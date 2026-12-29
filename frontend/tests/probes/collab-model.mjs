import { execFile } from 'node:child_process'

// Pass only the synthetic question/selection across the process boundary.
// Never forward browser headers, cookies, fixture credentials or the full document.
export function liveSuggestion({ message, editorContext }) {
  if (process.env.EASYJOB_COLLAB_LIVE !== '1') throw Error('Live model probe disabled')
  return new Promise((resolve, reject) => {
    const child = execFile(
      process.env.COLLAB_PYTHON || 'python3',
      ['-m', 'evaluation.collab_editor_live'],
      {
        cwd: new URL('../../../services/python-agent/', import.meta.url),
        timeout: 85000,
        env: {
          PATH: process.env.PATH,
          HOME: process.env.HOME,
          EASYJOB_COLLAB_LIVE: '1',
          DEEPSEEK_API_KEY: process.env.DEEPSEEK_API_KEY,
          DEEPSEEK_MODEL: process.env.DEEPSEEK_MODEL,
          LANGFUSE_TRACING_ENABLED: 'false',
          LANGSMITH_TRACING: 'false',
          LANGCHAIN_TRACING_V2: 'false',
          SERVICE_DISCOVERY_ENABLED: 'false',
        },
      },
      (error, stdout, stderr) => {
        if (error)
          return reject(new Error('Agent probe failed: ' + stderr.trim().split('\n').at(-1)))
        try {
          resolve(JSON.parse(stdout.trim().split('\n').at(-1)))
        } catch {
          reject(new Error('Missing agent result'))
        }
      },
    )
    child.stdin.on('error', reject)
    child.stdin.end(JSON.stringify({ message, editorContext }))
  })
}

(() => {
  let mode = 'system'
  try {
    const stored = localStorage.getItem('easyjob-display-mode')
    if (stored === 'light' || stored === 'dark') mode = stored
  } catch {}
  const root = document.documentElement
  root.dataset.displayMode = mode
  const dark = mode === 'dark' ||
    (mode === 'system' && matchMedia('(prefers-color-scheme: dark)').matches)
  root.classList.toggle('dark', dark)
  root.style.colorScheme = dark ? 'dark' : 'light'
})()

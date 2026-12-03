const identityKeys = ['token', 'userId', 'email', 'nickName', 'avatar', 'private-draft']
const preferenceKeys = [
  'easyjob:chat-model',
  'easyjob:chat-thinking-level',
  'easyjob:article-reading:v1',
  'easyjob:article-question-width',
  'easyjob:writing-assistant-width',
]

export function accountPreferenceKey(key: string, storage: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'> = localStorage) {
  const userId = storage.getItem('token') && storage.getItem('userId')
  const scoped = userId ? `${key}:user:${userId}` : `${key}:guest`
  const previous = storage.getItem(key)
  if (previous !== null) {
    if (userId && storage.getItem(scoped) === null) storage.setItem(scoped, previous)
    storage.removeItem(key)
  }
  return scoped
}

export function clearAccountStorage(storage: Storage = localStorage) {
  // Migrate only while the old identity is still available.
  for (const key of preferenceKeys) {
    try { accountPreferenceKey(key, storage) } catch { storage.removeItem(key) }
  }
  for (const key of identityKeys) storage.removeItem(key)
}

import { useEffect, useState } from 'react'

const prefix = 'booking-draft:'
const lifetime = 86400000
type Draft<T> = { revision: string; expires: number; value: T }
function read<T>(key: string): Draft<T> | null {
  const raw = localStorage.getItem(key)
  if (!raw) return null
  try {
    const draft = JSON.parse(raw)
    if (draft.expires > Date.now() && draft.expires <= Date.now() + lifetime) return draft
  } catch {
    // A partial browser record cannot be restored.
  }
  localStorage.removeItem(key)
  return null
}
export function cleanDrafts(logout = false) {
  for (let i = localStorage.length - 1; i >= 0; i--) {
    const key = localStorage.key(i)
    if (key?.startsWith(prefix)) {
      if (logout) localStorage.removeItem(key)
      else read(key)
    }
  }
}
export function useDraft<T>(
  scope: string,
  resourceId: string,
  operation: string,
  revision: string,
  initial: T,
) {
  const key = prefix + JSON.stringify([scope, resourceId, operation])
  const [state, set] = useState(() => ({ key, draft: read<T>(key), restored: true }))
  if (state.key !== key) set({ key, draft: read<T>(key), restored: true })
  const { draft } = state
  function clear() {
    localStorage.removeItem(key)
    set({ key, draft: null, restored: false })
  }
  function setValue(value: T) {
    const next = { revision, value, expires: draft?.expires ?? Date.now() + lifetime }
    localStorage.setItem(key, JSON.stringify(next))
    set({ key, draft: next, restored: false })
  }
  useEffect(() => {
    function sync(event: StorageEvent) {
      if (event.key === null || event.key === key) set({ key, draft: read<T>(key), restored: true })
    }
    window.addEventListener('storage', sync)
    const timer =
      draft &&
      window.setTimeout(() => {
        localStorage.removeItem(key)
        set({ key, draft: null, restored: false })
      }, draft.expires - Date.now())
    return () => {
      window.removeEventListener('storage', sync)
      if (timer) window.clearTimeout(timer)
    }
  }, [key, draft])
  const stale = draft !== null && draft.revision !== revision
  return {
    value: draft && !stale ? draft.value : initial,
    setValue,
    restored: state.restored && draft !== null,
    stale,
    clear,
  }
}

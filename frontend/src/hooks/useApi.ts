import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../services/api'
import { useAuth } from './useAuth'

/** Fetch `path` (re-fetches when the selected tenant changes). */
export function useApi<T>(path: string | null) {
  const { tenantId } = useAuth()
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  // Only the latest request may set state: after switching business (or page), a slower reply for the previous one
  // must not overwrite the new data.
  const latest = useRef(0)

  const reload = useCallback(async () => {
    if (!path) return
    const id = ++latest.current
    setLoading(true)
    setError(null)
    try {
      const result = await api<T>(path)
      if (id === latest.current) setData(result)
    } catch (e) {
      if (id === latest.current) setError((e as Error).message)
    } finally {
      if (id === latest.current) setLoading(false)
    }
  }, [path])

  useEffect(() => { reload() }, [reload, tenantId])
  return { data, error, loading, reload, setData }
}

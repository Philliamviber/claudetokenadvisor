import { useCallback, useEffect, useState } from 'react'
import { importAll } from './api'

// Standard load / refresh-import / error lifecycle for a view.
// `loader` is an async function returning the view's data object.
export function useView(loader) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [importing, setImporting] = useState(false)
  const [importError, setImportError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const d = await loader()
      setData(d)
    } catch (err) {
      setError(err)
    } finally {
      setLoading(false)
    }
  }, [loader])

  useEffect(() => {
    load()
  }, [load])

  const refresh = useCallback(async () => {
    setImporting(true)
    setImportError(null)
    try {
      await importAll()
      await load()
    } catch (err) {
      setImportError(err)
    } finally {
      setImporting(false)
    }
  }, [load])

  return { data, loading, error, importing, importError, load, refresh }
}

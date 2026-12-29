import { useCallback, useEffect, useRef, useState } from 'react'
import client, { errorMessage } from './client'
import { useAuthOpcional } from '../auth/AuthContext'

interface ApiState<T> {
  data: T | null
  error: string
  loading: boolean
  reload: () => void
  refresh: () => void
}

/**
 * Hook de carga con cancelación y descarte de respuestas obsoletas.
 *
 * Cada cambio de `url` o de `version` aborta la petición anterior; de este
 * modo una respuesta tardía (típica de un DataWorker) no puede sobrescribir
 * los datos de la consulta vigente ni disparar un error espurio al desmontar.
 */
export function useApi<T>(url: string | null): ApiState<T> {
  const sinConexion = useAuthOpcional()?.bdConectada === false
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(Boolean(url))
  const [version, setVersion] = useState(0)
  const ultimaLectura = useRef<string | null>(null)

  const reload = useCallback(() => setVersion((value) => value + 1), [])
  const refresh = useCallback(() => {
    setData(null)
    setLoading(true)
    reload()
  }, [reload])

  useEffect(() => {
    if (!url) {
      ultimaLectura.current = null
      setLoading(false)
      setData(null)
      setError('')
      return
    }

    // Sólo se reanudan lecturas. Un pago o un movimiento jamás se reenvía.
    if (sinConexion) {
      if (ultimaLectura.current !== url) {
        setData(null)
        setLoading(true)
      }
      return
    }
    const controlador = new AbortController()
    let vigente = true
    if (ultimaLectura.current !== url) setLoading(true)
    setError('')

    client
      .get<T>(url, { signal: controlador.signal })
      .then((respuesta) => {
        if (vigente) {
          ultimaLectura.current = url
          setData(respuesta.data)
        }
      })
      .catch((err: unknown) => {
        // AbortError / CanceledError es el desenlace normal de una petición
        // reemplazada por otra: no debe convertirse en error visible.
        if (!vigente || controlador.signal.aborted) return
        setError(errorMessage(err))
      })
      .finally(() => {
        if (vigente) setLoading(false)
      })

    return () => {
      vigente = false
      controlador.abort()
    }
  }, [url, version, sinConexion])

  return { data, error, loading, reload, refresh }
}

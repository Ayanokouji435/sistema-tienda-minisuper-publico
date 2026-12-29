import { useEffect, useState } from 'react'
import client from './client'

/** Una sola comprobación en curso, incluso si Docker tarda en volver. */
export function useConexion() {
  const [conectada, setConectada] = useState<boolean | null>(null)

  useEffect(() => {
    if (conectada !== false) return
    const id = client.interceptors.request.use((request) => {
      if (request.method !== 'get' && request.url !== '/api/auth/logout') {
        throw new Error('Espera a que se restablezca la conexión con la base de datos.')
      }
      return request
    })
    return () => client.interceptors.request.eject(id)
  }, [conectada])

  useEffect(() => {
    let temporizador: number
    const controlador = new AbortController()
    const comprobar = async () => {
      let disponible = false
      try {
        const respuesta = await client.get<{ status: string }>('/api/health/db', {
          signal: controlador.signal,
          timeout: 4000,
        })
        disponible = respuesta.data.status === 'ok'
      } catch {
        // Docker puede estar reiniciándose. Se conserva la sesión y la pantalla actual.
      }
      if (controlador.signal.aborted) return
      setConectada(disponible)
      temporizador = window.setTimeout(comprobar, disponible ? 5000 : 2000)
    }
    const interrumpida = () => setConectada(false)
    window.addEventListener('bd-no-disponible', interrumpida)
    void comprobar()
    return () => {
      controlador.abort()
      window.clearTimeout(temporizador)
      window.removeEventListener('bd-no-disponible', interrumpida)
    }
  }, [])

  return conectada
}

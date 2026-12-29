import { useState } from 'react'
import { errorDescarga } from './descargas'

/** Estado de una operación que puede devolver datos o archivos. */
export function useAccion() {
  const [ocupado, guardar] = useState(false)
  const [error, fallar] = useState('')
  const [mensaje, avisar] = useState('')

  async function ejecutar(accion: () => Promise<void>, avisoError = '') {
    if (ocupado) return
    guardar(true)
    fallar('')
    avisar('')
    try {
      await accion()
    } catch (e) {
      fallar((await errorDescarga(e)) + avisoError)
    } finally {
      guardar(false)
    }
  }

  return { ocupado, error, mensaje, avisar, fallar, ejecutar }
}

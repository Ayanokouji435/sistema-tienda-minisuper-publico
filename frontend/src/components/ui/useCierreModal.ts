import { useEffect, useRef, type MouseEvent } from 'react'

interface Opciones {
  abierto?: boolean
  guardando?: boolean
  bloquearFondo?: boolean
  superior?: boolean
}

/** Conserva el cierre más reciente sin reinstalar los eventos al escribir. */
export function useCierreModal(onCerrar: () => void, {
  abierto = true, guardando = false, bloquearFondo = false, superior = false,
}: Opciones = {}) {
  const estado = useRef({ onCerrar, guardando })
  estado.current = { onCerrar, guardando }

  useEffect(() => {
    if (!abierto) return
    const anterior = document.body.style.overflow
    if (bloquearFondo) document.body.style.overflow = 'hidden'
    const alTeclear = (evento: KeyboardEvent) => {
      if (evento.key !== 'Escape') return
      // Un diálogo sobre la venta recibe Escape antes que la ventana de abajo.
      if (superior) evento.stopImmediatePropagation()
      if (!estado.current.guardando) estado.current.onCerrar()
    }
    window.addEventListener('keydown', alTeclear, superior)
    return () => {
      window.removeEventListener('keydown', alTeclear, superior)
      if (bloquearFondo) document.body.style.overflow = anterior
    }
  }, [abierto, bloquearFondo, superior])

  return (evento: MouseEvent<HTMLElement>) => {
    if (evento.target === evento.currentTarget && !guardando) onCerrar()
  }
}

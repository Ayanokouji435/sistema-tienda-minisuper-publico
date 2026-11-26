import { useEffect, useId, useRef } from 'react'
import { LogOut } from 'lucide-react'

interface ConfirmDialogProps {
  abierto: boolean
  titulo: string
  mensaje: string
  textoConfirmar?: string
  onConfirmar: () => void
  onCancelar: () => void
}

/** Confirmación con animación de entrada, en lugar del diálogo nativo del navegador. */
export function ConfirmDialog({
  abierto,
  titulo,
  mensaje,
  textoConfirmar = 'Confirmar',
  onConfirmar,
  onCancelar,
}: ConfirmDialogProps) {
  const tituloId = useId()
  const mensajeId = useId()
  const cancelarRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!abierto) return
    cancelarRef.current?.focus()
    const alPresionar = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape') onCancelar()
    }
    document.addEventListener('keydown', alPresionar)
    return () => document.removeEventListener('keydown', alPresionar)
  }, [abierto, onCancelar])

  if (!abierto) return null

  return (
    <div
      className="confirma-fondo fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/55 p-4 backdrop-blur-sm"
      onMouseDown={(evento) => {
        if (evento.target === evento.currentTarget) onCancelar()
      }}
    >
      <div
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={tituloId}
        aria-describedby={mensajeId}
        onMouseDown={(evento) => evento.stopPropagation()}
        className="confirma-panel card w-full max-w-sm p-6 shadow-2xl"
      >
        <div className="mb-4 grid h-11 w-11 shrink-0 place-items-center rounded-2xl bg-brand-500/15 text-brand-600 dark:text-brand-200">
          <LogOut className="h-5 w-5" aria-hidden="true" />
        </div>
        <h2 id={tituloId} className="text-lg font-bold text-ink-900 dark:text-white">
          {titulo}
        </h2>
        <p id={mensajeId} className="mt-1.5 text-sm text-slate-500 dark:text-slate-400">
          {mensaje}
        </p>
        <div className="mt-6 flex flex-wrap justify-end gap-2">
          <button
            ref={cancelarRef}
            type="button"
            className="btn btn-ghost"
            onClick={onCancelar}
          >
            Cancelar
          </button>
          <button type="button" className="btn btn-primary" onClick={onConfirmar}>
            <LogOut className="h-4 w-4" aria-hidden="true" />
            {textoConfirmar}
          </button>
        </div>
      </div>
    </div>
  )
}

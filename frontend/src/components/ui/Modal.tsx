import { useCierreModal } from './useCierreModal'
import { useId, type ReactNode } from 'react'
import { X } from 'lucide-react'

interface ModalProps {
  titulo: ReactNode
  onCerrar: () => void
  children: ReactNode
  ancho?: string
  desenfocar?: boolean
}

export function Modal({ titulo, onCerrar, children, ancho = 'max-w-3xl', desenfocar }: ModalProps) {
  const tituloId = useId()
  const cerrarFondo = useCierreModal(onCerrar)

  return (
    <div
      className={`fixed inset-0 z-50 grid place-items-center bg-ink-900/50 p-4 ${desenfocar ? 'backdrop-blur-sm' : ''}`}
      onClick={cerrarFondo}
    >
      <div
        className={`card flex max-h-[90vh] w-full ${ancho} flex-col overflow-hidden`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={tituloId}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <h2 id={tituloId} className="flex items-center gap-2 text-sm font-bold text-ink-900">{titulo}</h2>
          <button
            type="button"
            className="rounded-lg p-1.5 hover:bg-slate-100"
            onClick={onCerrar}
            aria-label="Cerrar"
          >
            <X className="h-5 w-5 text-slate-500" />
          </button>
        </header>
        <div className="scroll-thin min-h-0 overflow-y-auto">{children}</div>
      </div>
    </div>
  )
}

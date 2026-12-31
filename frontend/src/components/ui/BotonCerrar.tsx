import { X } from 'lucide-react'

export function BotonCerrar({ onCerrar, guardando = false }: { onCerrar: () => void; guardando?: boolean }) {
  return (
    <button type="button" className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
      aria-label="Cerrar" onClick={onCerrar} disabled={guardando}>
      <X className="h-5 w-5" />
    </button>
  )
}

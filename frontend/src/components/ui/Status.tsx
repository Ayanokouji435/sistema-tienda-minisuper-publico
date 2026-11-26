import { AlertCircle, Inbox, Loader2, RefreshCw } from 'lucide-react'

export function LoadingState({ mensaje = 'Cargando…' }: { mensaje?: string }) {
  return (
    <div
      className="space-y-5"
      role="status"
      aria-live="polite"
      aria-busy="true"
      aria-label={mensaje}
    >
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((indice) => (
          <div key={indice} className="card h-28 skeleton" aria-hidden="true" />
        ))}
      </div>
      <div className="card h-80 skeleton" aria-hidden="true" />
      <p className="flex items-center justify-center gap-2 text-sm text-slate-500">
        <Loader2 className="h-4 w-4 animate-spin text-brand-500" aria-hidden="true" />
        {mensaje}
      </p>
      <span className="sr-only">{mensaje}</span>
    </div>
  )
}

export function ErrorState({ mensaje, onRetry }: { mensaje: string; onRetry?: () => void }) {
  return (
    <div
      className="card flex flex-col items-center justify-center gap-3 py-16 text-center"
      role="alert"
      aria-live="assertive"
    >
      <div className="rounded-2xl bg-rose-50 p-3" aria-hidden="true">
        <AlertCircle className="h-7 w-7 text-rose-500" />
      </div>
      <p className="max-w-md text-sm text-rose-700">
        <span className="sr-only">Error: </span>
        {mensaje}
      </p>
      {onRetry && (
        <button type="button" className="btn btn-ghost" onClick={onRetry}>
          <RefreshCw className="h-4 w-4" /> Reintentar
        </button>
      )}
    </div>
  )
}

interface EmptyStateProps {
  mensaje?: string
  onRetry?: () => void
  /** Versión compacta para insertar dentro de una celda de tabla. */
  compacto?: boolean
}

export function EmptyState({
  mensaje = 'No hay registros para mostrar.',
  onRetry,
  compacto = false,
}: EmptyStateProps) {
  return (
    <div
      className={`flex flex-col items-center justify-center gap-2 text-center ${
        compacto ? 'py-1' : 'card py-16'
      }`}
      role="status"
      aria-live="polite"
    >
      <div className={`rounded-2xl bg-slate-100 ${compacto ? 'p-2' : 'p-3'}`} aria-hidden="true">
        <Inbox className={compacto ? 'h-6 w-6 text-slate-300' : 'h-7 w-7 text-slate-400'} />
      </div>
      <p className="max-w-md text-sm text-slate-500">{mensaje}</p>
      {onRetry && (
        <button type="button" className="btn btn-ghost mt-1" onClick={onRetry}>
          <RefreshCw className="h-4 w-4" /> Reintentar
        </button>
      )}
    </div>
  )
}

import { TrendingDown, TrendingUp } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'

type Tono = 'brand' | 'emerald' | 'amber' | 'rose' | 'sky'

const TONOS: Record<Tono, { icono: string; fondo: string }> = {
  brand: { icono: 'bg-brand-50 text-brand-600', fondo: 'text-brand-600' },
  emerald: { icono: 'bg-emerald-50 text-emerald-600', fondo: 'text-emerald-600' },
  amber: { icono: 'bg-amber-50 text-amber-600', fondo: 'text-amber-600' },
  rose: { icono: 'bg-rose-50 text-rose-600', fondo: 'text-rose-600' },
  sky: { icono: 'bg-sky-50 text-sky-600', fondo: 'text-sky-600' },
}

interface KpiCardProps {
  titulo: string
  valor: string | number
  icono: LucideIcon
  tono?: Tono
  cambio?: number
  pie?: string
}

export function KpiCard({ titulo, valor, icono: Icono, tono = 'brand', cambio, pie }: KpiCardProps) {
  const estilo = TONOS[tono]
  return (
    <div
      className="card p-5 transition-transform duration-200 hover:-translate-y-0.5"
      role="group"
      aria-label={`${titulo}: ${valor}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-400">{titulo}</p>
          <p className={`mt-2 text-2xl font-bold tabular-nums ${estilo.fondo}`}>{valor}</p>
        </div>
        <div className={`rounded-xl p-2.5 ${estilo.icono}`} aria-hidden="true">
          <Icono className="h-5 w-5" />
        </div>
      </div>
      {(cambio !== undefined || pie) && (
        <div className="mt-3 flex items-center gap-2 text-xs">
          {cambio !== undefined && (
            <span
              className={`pill ${
                cambio >= 0 ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
              }`}
            >
              <span aria-hidden="true">
                {cambio >= 0 ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
              </span>
              <span className="sr-only">{cambio >= 0 ? 'Aumento' : 'Descenso'} de </span>
              {Math.abs(cambio).toFixed(1)}%
            </span>
          )}
          {pie && <span className="text-slate-400">{pie}</span>}
        </div>
      )}
    </div>
  )
}

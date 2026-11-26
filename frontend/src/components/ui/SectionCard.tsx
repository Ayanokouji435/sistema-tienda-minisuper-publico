import { useId, type ReactNode } from 'react'

interface SectionCardProps {
  titulo: string
  subtitulo?: string
  acciones?: ReactNode
  children: ReactNode
  className?: string
}

export function SectionCard({ titulo, subtitulo, acciones, children, className = '' }: SectionCardProps) {
  const tituloId = useId()
  return (
    <section className={`card overflow-hidden ${className}`} aria-labelledby={tituloId}>
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
        <div>
          <h2 id={tituloId} className="text-sm font-bold text-ink-900">{titulo}</h2>
          {subtitulo && <p className="mt-0.5 text-xs text-slate-500">{subtitulo}</p>}
        </div>
        {acciones}
      </header>
      {children}
    </section>
  )
}

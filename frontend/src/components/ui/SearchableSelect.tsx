import { useEffect, useId, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { ChevronDown, Search, X } from 'lucide-react'

export interface SearchableOption {
  value: string
  label: string
}

interface Props {
  value: string
  onChange: (value: string) => void
  options: SearchableOption[]
  placeholder?: string
  id?: string
  disabled?: boolean
  invalid?: boolean
  describedBy?: string
}

/**
 * El botón muestra la opción actual y abre un diálogo con búsqueda por subcadena.
 */
export function SearchableSelect({
  value,
  onChange,
  options,
  placeholder = 'Seleccione…',
  id,
  disabled = false,
  invalid = false,
  describedBy,
}: Props) {
  const [abierto, setAbierto] = useState(false)
  const [busqueda, setBusqueda] = useState('')
  const [activo, setActivo] = useState(0)
  const tituloId = useId()
  const listaId = useId()
  const botonRef = useRef<HTMLButtonElement>(null)
  const buscadorRef = useRef<HTMLInputElement>(null)
  const dialogoRef = useRef<HTMLDivElement>(null)

  const filtradas = useMemo(() => {
    const aguja = busqueda.trim().toLowerCase()
    return aguja
      ? options.filter((opcion) => opcion.label.toLowerCase().includes(aguja))
      : options
  }, [options, busqueda])

  const seleccionada = options.find((opcion) => opcion.value === value)

  const abrir = () => {
    const indice = options.findIndex((opcion) => opcion.value === value)
    setBusqueda('')
    setActivo(indice >= 0 ? indice : 0)
    setAbierto(true)
  }

  const cerrar = () => {
    setAbierto(false)
    botonRef.current?.focus()
  }

  const elegir = (opcion: SearchableOption) => {
    onChange(opcion.value)
    cerrar()
  }

  useEffect(() => {
    if (!abierto) return
    buscadorRef.current?.focus()
    buscadorRef.current?.select()
    const overflowAnterior = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = overflowAnterior
    }
  }, [abierto])

  useEffect(() => {
    setActivo((actual) => (filtradas.length === 0 ? 0 : Math.min(actual, filtradas.length - 1)))
  }, [filtradas])

  const alBuscar = (texto: string) => {
    setBusqueda(texto)
    setActivo(0)
  }

  const alTeclear = (evento: KeyboardEvent<HTMLDivElement>) => {
    // Evita que un modal padre (p. ej. FormModal) cierre al pulsar Esc aquí dentro.
    evento.stopPropagation()
    if (evento.key === 'Escape') {
      evento.preventDefault()
      cerrar()
      return
    }
    if (evento.key === 'ArrowDown') {
      evento.preventDefault()
      setActivo((actual) => Math.min(actual + 1, Math.max(0, filtradas.length - 1)))
      return
    }
    if (evento.key === 'ArrowUp') {
      evento.preventDefault()
      setActivo((actual) => Math.max(0, actual - 1))
      return
    }
    if (evento.key === 'Enter') {
      const enBoton = evento.target instanceof HTMLElement && evento.target.closest('button')
      if (!enBoton && filtradas[activo]) {
        evento.preventDefault()
        elegir(filtradas[activo])
      }
      return
    }
    if (evento.key === 'Tab') {
      const focables = Array.from(
        dialogoRef.current?.querySelectorAll<HTMLElement>('button:not([disabled]), input:not([disabled])') ?? [],
      )
      if (focables.length === 0) return
      const primero = focables[0]
      const ultimo = focables[focables.length - 1]
      if (evento.shiftKey && document.activeElement === primero) {
        evento.preventDefault()
        ultimo.focus()
      } else if (!evento.shiftKey && document.activeElement === ultimo) {
        evento.preventDefault()
        primero.focus()
      }
    }
  }

  return (
    <>
      <button
        ref={botonRef}
        id={id}
        type="button"
        disabled={disabled}
        aria-haspopup="dialog"
        aria-expanded={abierto}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        onClick={abrir}
        className={`input flex items-center justify-between gap-2 text-left ${
          invalid ? 'border-rose-400' : ''
        } ${disabled ? 'cursor-not-allowed bg-slate-50 text-slate-500' : ''}`}
      >
        <span className={`truncate ${seleccionada ? '' : 'text-slate-400'}`}>
          {seleccionada?.label ?? placeholder}
        </span>
        <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" aria-hidden="true" />
      </button>

      {abierto && (
        <div
          className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm"
          onMouseDown={(evento) => {
            if (evento.target === evento.currentTarget) cerrar()
          }}
        >
          <div
            ref={dialogoRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby={tituloId}
            onKeyDown={alTeclear}
            className="card flex max-h-[80vh] w-full max-w-lg flex-col overflow-hidden"
          >
            <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
              <h2 id={tituloId} className="text-base font-bold text-ink-900">Seleccionar opción</h2>
              <button
                type="button"
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                aria-label="Cerrar"
                onClick={cerrar}
              >
                <X className="h-5 w-5" />
              </button>
            </header>

            <div className="border-b border-slate-100 px-5 py-3">
              <div className="relative">
                <Search
                  className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
                  aria-hidden="true"
                />
                <input
                  ref={buscadorRef}
                  type="search"
                  className="input input--icono pl-9"
                  placeholder="Escribe para filtrar"
                  value={busqueda}
                  aria-controls={listaId}
                  aria-activedescendant={filtradas.length > 0 ? `${listaId}-opcion-${activo}` : undefined}
                  onChange={(evento) => alBuscar(evento.target.value)}
                />
              </div>
            </div>

            <div
              id={listaId}
              role="listbox"
              aria-label="Opciones"
              className="scroll-thin min-h-0 flex-1 overflow-auto p-2"
            >
              {filtradas.length === 0 ? (
                <p role="status" className="py-10 text-center text-sm text-slate-500">Sin resultados</p>
              ) : (
                filtradas.map((opcion, indice) => (
                  <div
                    key={`${opcion.value}-${indice}`}
                    id={`${listaId}-opcion-${indice}`}
                    role="option"
                    aria-selected={opcion.value === value}
                    title={opcion.label}
                    className={`cursor-pointer rounded-lg px-3 py-2 text-sm ${
                      indice === activo ? 'bg-brand-50 text-brand-700' : 'text-slate-700 hover:bg-slate-50'
                    }`}
                    onMouseEnter={() => setActivo(indice)}
                    onClick={() => elegir(opcion)}
                    onDoubleClick={() => elegir(opcion)}
                  >
                    {opcion.label}
                  </div>
                ))
              )}
            </div>

            <footer className="flex items-center justify-end gap-2 border-t border-slate-100 px-5 py-4">
              <button type="button" className="btn btn-ghost" onClick={cerrar}>Cancelar</button>
            </footer>
          </div>
        </div>
      )}
    </>
  )
}

export default SearchableSelect

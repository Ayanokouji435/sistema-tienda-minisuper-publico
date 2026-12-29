import { useEffect, useId, useRef, useState, type FormEvent } from 'react'
import { AlertCircle, Search, Trash2, X } from 'lucide-react'
import { errorMessage } from '../../api/client'
import type { CellValue } from '../../types'
import { SearchableSelect } from './SearchableSelect'

export type ValorCampo = string | number | boolean
export type ValoresForm = Record<string, ValorCampo>

export interface OpcionCampo {
  valor: string | number
  texto: string
}

export interface CampoForm {
  nombre: string
  etiqueta: string
  tipo: 'texto' | 'numero' | 'fecha' | 'select' | 'checkbox' | 'password'
  requerido?: boolean
  opciones?: OpcionCampo[]
  placeholder?: string
  paso?: string
  anchoCompleto?: boolean
  /** Campos de solo lectura al editar (nombre). */
  readOnly?: boolean
}

function textoValor(valor: ValorCampo | undefined): string {
  if (valor === undefined || valor === null) return ''
  return String(valor)
}

const FECHA_LEGACY = /^(\d{2})\/(\d{2})\/(\d{4})$/

/** ISO (yyyy-MM-dd) -> dd/MM/yyyy. */
export function isoAFechaLegacy(valor: ValorCampo | undefined): string {
  const texto = textoValor(valor).trim()
  const coincidencia = /^(\d{4})-(\d{2})-(\d{2})/.exec(texto)
  return coincidencia
    ? `${coincidencia[3]}/${coincidencia[2]}/${coincidencia[1]}`
    : texto
}

/** Valida dd/MM/yyyy (fecha real) y devuelve yyyy-MM-dd, o null si es inválida. */
export function fechaLegacyAIso(texto: string): string | null {
  const coincidencia = FECHA_LEGACY.exec(texto.trim())
  if (!coincidencia) return null
  const dia = Number(coincidencia[1])
  const mes = Number(coincidencia[2])
  const anio = Number(coincidencia[3])
  if (mes < 1 || mes > 12 || dia < 1 || dia > 31) return null
  const fecha = new Date(Date.UTC(anio, mes - 1, dia))
  if (
    fecha.getUTCFullYear() !== anio ||
    fecha.getUTCMonth() !== mes - 1 ||
    fecha.getUTCDate() !== dia
  ) {
    return null
  }
  return `${coincidencia[3]}-${coincidencia[2]}-${coincidencia[1]}`
}

interface FormModalProps {
  titulo: string
  descripcion?: string
  campos: CampoForm[]
  valoresIniciales: ValoresForm
  textoGuardar?: string
  onGuardar: (valores: ValoresForm) => Promise<void>
  onCerrar: () => void
}

/** Modal reutilizable para altas y ediciones. Valida, muestra errores del servidor y se cierra al guardar. */
export function FormModal({
  titulo,
  descripcion,
  campos,
  valoresIniciales,
  textoGuardar = 'Guardar',
  onGuardar,
  onCerrar,
}: FormModalProps) {
  const [valores, setValores] = useState<ValoresForm>(() => {
    const normalizados: ValoresForm = { ...valoresIniciales }
    for (const campo of campos) {
      if (campo.tipo === 'fecha' && normalizados[campo.nombre] !== undefined) {
        normalizados[campo.nombre] = isoAFechaLegacy(normalizados[campo.nombre])
      }
    }
    return normalizados
  })
  const [errores, setErrores] = useState<Record<string, string>>({})
  const [errorServidor, setErrorServidor] = useState('')
  const [guardando, setGuardando] = useState(false)
  const tituloId = useId()
  const panelRef = useRef<HTMLDivElement>(null)
  const estadoRef = useRef({ onCerrar, guardando })
  estadoRef.current = { onCerrar, guardando }

  useEffect(() => {
    const alTeclear = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape' && !estadoRef.current.guardando) estadoRef.current.onCerrar()
    }
    document.addEventListener('keydown', alTeclear)
    const overflowAnterior = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    panelRef.current
      ?.querySelector<HTMLElement>('input:not([type="checkbox"]), button[aria-haspopup="dialog"]')
      ?.focus()
    return () => {
      document.removeEventListener('keydown', alTeclear)
      document.body.style.overflow = overflowAnterior
    }
  }, [])

  const cambiar = (nombre: string, valor: ValorCampo) => {
    setValores((actuales) => ({ ...actuales, [nombre]: valor }))
    setErrores((actuales) => {
      if (!actuales[nombre]) return actuales
      const copia = { ...actuales }
      delete copia[nombre]
      return copia
    })
    setErrorServidor('')
  }

  const validar = (): Record<string, string> => {
    const encontrados: Record<string, string> = {}
    for (const campo of campos) {
      if (campo.tipo === 'checkbox' || campo.readOnly) continue
      const valor = valores[campo.nombre]
      const texto = campo.tipo === 'password' ? textoValor(valor) : textoValor(valor).trim()
      if (campo.requerido) {
        if (!texto) {
          encontrados[campo.nombre] = campo.tipo === 'select' ? 'Selecciona una opción.' : 'Este campo es obligatorio.'
          continue
        }
      }
      if (!texto) continue
      if (campo.tipo === 'fecha') {
        if (!fechaLegacyAIso(texto)) {
          encontrados[campo.nombre] = 'Usa el formato dd/MM/yyyy (ej. 31/12/2026).'
        }
        continue
      }
      if (campo.tipo === 'numero' && Number.isNaN(Number(texto))) {
        encontrados[campo.nombre] = 'Debe ser un número válido.'
      }
    }
    return encontrados
  }

  const construirPayload = (): ValoresForm => {
    const payload: ValoresForm = {}
    for (const campo of campos) {
      if (campo.readOnly) continue
      const valor = valores[campo.nombre]
      if (campo.tipo === 'checkbox') {
        payload[campo.nombre] = Boolean(valor)
        continue
      }
      const texto = campo.tipo === 'password' ? textoValor(valor) : textoValor(valor).trim()
      if (!texto) {
        if (campo.requerido) payload[campo.nombre] = ''
        continue
      }
      if (campo.tipo === 'fecha') {
        payload[campo.nombre] = fechaLegacyAIso(texto) ?? texto
        continue
      }
      const selectNumerico = campo.tipo === 'select' && campo.opciones?.some((opcion) => typeof opcion.valor === 'number')
      payload[campo.nombre] = campo.tipo === 'numero' || selectNumerico ? Number(texto) : texto
    }
    return payload
  }

  const manejarEnvio = async (evento: FormEvent<HTMLFormElement>) => {
    evento.preventDefault()
    setErrorServidor('')
    const encontrados = validar()
    setErrores(encontrados)
    if (Object.keys(encontrados).length > 0) return
    setGuardando(true)
    try {
      await onGuardar(construirPayload())
      onCerrar()
    } catch (error: unknown) {
      setErrorServidor(errorMessage(error))
    } finally {
      setGuardando(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm"
      onMouseDown={(evento) => {
        if (evento.target === evento.currentTarget && !guardando) onCerrar()
      }}
    >
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={tituloId}
        className="card flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden"
      >
        <header className="flex items-start justify-between gap-4 border-b border-slate-100 px-5 py-4">
          <div>
            <h2 id={tituloId} className="text-base font-bold text-ink-900">{titulo}</h2>
            {descripcion && <p className="mt-0.5 text-xs text-slate-500">{descripcion}</p>}
          </div>
          <button
            type="button"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="Cerrar"
            onClick={onCerrar}
            disabled={guardando}
          >
            <X className="h-5 w-5" />
          </button>
        </header>

        <form onSubmit={manejarEnvio} className="flex min-h-0 flex-1 flex-col" noValidate>
          <div className="scroll-thin grid gap-4 overflow-y-auto px-5 py-5 sm:grid-cols-2">
            {errorServidor && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-700 sm:col-span-2"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{errorServidor}</span>
              </div>
            )}

            {campos.map((campo) => {
              const id = `${tituloId}-${campo.nombre}`
              const error = errores[campo.nombre]
              const valor = textoValor(valores[campo.nombre])

              if (campo.tipo === 'checkbox') {
                return (
                  <div key={campo.nombre} className={campo.anchoCompleto ? 'sm:col-span-2' : ''}>
                    <label
                      htmlFor={id}
                      className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 px-3 py-2.5 text-sm text-slate-700 hover:bg-slate-50"
                    >
                      <input
                        id={id}
                        type="checkbox"
                        className="h-4 w-4 accent-indigo-600"
                        checked={Boolean(valores[campo.nombre])}
                        onChange={(evento) => cambiar(campo.nombre, evento.target.checked)}
                      />
                      {campo.etiqueta}
                    </label>
                  </div>
                )
              }

              return (
                <div key={campo.nombre} className={campo.anchoCompleto ? 'sm:col-span-2' : ''}>
                  <label className="label" htmlFor={id}>
                    {campo.etiqueta}
                    {campo.requerido && <span className="ml-0.5 text-rose-500">*</span>}
                  </label>
                  {campo.tipo === 'select' ? (
                    <SearchableSelect
                      id={id}
                      value={valor}
                      onChange={(nuevoValor) => cambiar(campo.nombre, nuevoValor)}
                      options={(campo.opciones ?? []).map((opcion) => ({
                        value: String(opcion.valor),
                        label: opcion.texto,
                      }))}
                      placeholder="Seleccione…"
                      invalid={Boolean(error)}
                      describedBy={error ? `${id}-error` : undefined}
                    />
                  ) : (
                    <input
                      id={id}
                      className={`input ${error ? 'border-rose-400' : ''} ${campo.readOnly ? 'cursor-not-allowed bg-slate-50 text-slate-500' : ''}`}
                      type={campo.tipo === 'password' ? 'password' : campo.tipo === 'numero' ? 'number' : 'text'}
                      inputMode={campo.tipo === 'fecha' ? 'numeric' : undefined}
                      step={campo.paso}
                      placeholder={campo.placeholder ?? (campo.tipo === 'fecha' ? 'dd/MM/yyyy' : undefined)}
                      value={valor}
                      readOnly={campo.readOnly}
                      aria-readonly={campo.readOnly || undefined}
                      aria-invalid={Boolean(error)}
                      aria-describedby={error ? `${id}-error` : undefined}
                      title={campo.readOnly ? 'Este campo no se puede modificar' : undefined}
                      onChange={(evento) => cambiar(campo.nombre, evento.target.value)}
                    />
                  )}
                  {error && <p id={`${id}-error`} className="mt-1 text-xs text-rose-600">{error}</p>}
                </div>
              )
            })}
          </div>

          <footer className="flex items-center justify-end gap-2 border-t border-slate-100 px-5 py-4">
            <button type="button" className="btn btn-ghost" onClick={onCerrar} disabled={guardando}>
              Cancelar
            </button>
            <button type="submit" className="btn btn-primary" disabled={guardando}>
              {guardando ? 'Guardando…' : textoGuardar}
            </button>
          </footer>
        </form>
      </div>
    </div>
  )
}

interface ConfirmModalProps {
  titulo: string
  mensaje: string
  textoConfirmar?: string
  onConfirmar: () => Promise<void>
  onCerrar: () => void
}

/** Confirmación para operaciones destructivas. Muestra errores del servidor y se cierra al confirmar. */
export function ConfirmModal({
  titulo,
  mensaje,
  textoConfirmar = 'Eliminar',
  onConfirmar,
  onCerrar,
}: ConfirmModalProps) {
  const [errorServidor, setErrorServidor] = useState('')
  const [guardando, setGuardando] = useState(false)
  const tituloId = useId()
  const estadoRef = useRef({ onCerrar, guardando })
  estadoRef.current = { onCerrar, guardando }

  useEffect(() => {
    const alTeclear = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape' && !estadoRef.current.guardando) estadoRef.current.onCerrar()
    }
    document.addEventListener('keydown', alTeclear)
    const overflowAnterior = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', alTeclear)
      document.body.style.overflow = overflowAnterior
    }
  }, [])

  const confirmar = async () => {
    setErrorServidor('')
    setGuardando(true)
    try {
      await onConfirmar()
      onCerrar()
    } catch (error: unknown) {
      setErrorServidor(errorMessage(error))
    } finally {
      setGuardando(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm"
      onMouseDown={(evento) => {
        if (evento.target === evento.currentTarget && !guardando) onCerrar()
      }}
    >
      <div role="alertdialog" aria-modal="true" aria-labelledby={tituloId} className="card w-full max-w-md overflow-hidden">
        <div className="px-5 py-5">
          <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-2xl bg-rose-50">
            <Trash2 className="h-5 w-5 text-rose-600" />
          </div>
          <h2 id={tituloId} className="text-base font-bold text-ink-900">{titulo}</h2>
          <p className="mt-1.5 text-sm text-slate-600">{mensaje}</p>
          {errorServidor && (
            <div role="alert" className="mt-3 flex items-start gap-2 rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-700">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{errorServidor}</span>
            </div>
          )}
        </div>
        <footer className="flex items-center justify-end gap-2 border-t border-slate-100 px-5 py-4">
          <button type="button" className="btn btn-ghost" onClick={onCerrar} disabled={guardando}>
            Cancelar
          </button>
          <button
            type="button"
            className="btn bg-rose-600 text-white shadow-sm hover:bg-rose-700"
            onClick={confirmar}
            disabled={guardando}
          >
            {guardando ? 'Eliminando…' : textoConfirmar}
          </button>
        </footer>
      </div>
    </div>
  )
}

interface RecordPickerModalProps {
  titulo: string
  columnas: string[]
  filas: CellValue[][]
  onSeleccionar: (fila: CellValue[]) => void
  onCerrar: () => void
}

/**
 * Busca en todas las columnas visibles, selecciona una fila y confirma con
 * "Seleccionar" (también con doble clic). Las columnas que empiezan con "_"
 * se ocultan.
 */
export function RecordPickerModal({
  titulo,
  columnas,
  filas,
  onSeleccionar,
  onCerrar,
}: RecordPickerModalProps) {
  const [busqueda, setBusqueda] = useState('')
  const [seleccion, setSeleccion] = useState<number | null>(null)
  const [aviso, setAviso] = useState('')
  const tituloId = useId()
  const estadoRef = useRef({ onCerrar })
  estadoRef.current = { onCerrar }

  useEffect(() => {
    const alTeclear = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape') estadoRef.current.onCerrar()
    }
    document.addEventListener('keydown', alTeclear)
    const overflowAnterior = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', alTeclear)
      document.body.style.overflow = overflowAnterior
    }
  }, [])

  const visibles = columnas
    .map((columna, indice) => ({ columna, indice }))
    .filter(({ columna }) => !columna.startsWith('_'))
  const aguja = busqueda.trim().toLowerCase()
  const filtradas = filas
    .map((fila, indiceOriginal) => ({ fila, indiceOriginal }))
    .filter(({ fila }) =>
      !aguja || visibles.some(({ indice }) =>
        String(fila[indice] ?? '').toLowerCase().includes(aguja),
      ),
    )

  const aceptar = (fila: CellValue[]) => {
    onSeleccionar(fila)
  }

  const confirmar = () => {
    if (seleccion === null || seleccion >= filas.length) {
      setAviso('Selecciona una fila de la tabla.')
      return
    }
    aceptar(filas[seleccion])
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm"
      onMouseDown={(evento) => {
        if (evento.target === evento.currentTarget) onCerrar()
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={tituloId}
        className="card flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden"
      >
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <h2 id={tituloId} className="text-base font-bold text-ink-900">{titulo}</h2>
          <button type="button" className="rounded-lg p-1 text-slate-400 hover:bg-slate-100" aria-label="Cerrar" onClick={onCerrar}>
            <X className="h-5 w-5" />
          </button>
        </header>
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-5 py-3">
          <label className="text-sm font-medium text-slate-600" htmlFor={`${tituloId}-buscar`}>Buscar:</label>
          <div className="relative w-full max-w-xs">
            <Search className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              id={`${tituloId}-buscar`}
              type="search"
              className="input input--icono pl-9"
              placeholder="Escribe para filtrar"
              value={busqueda}
              onChange={(evento) => setBusqueda(evento.target.value)}
            />
          </div>
          <span className="text-xs text-slate-500">{filtradas.length} registro(s)</span>
        </div>
        <div className="scroll-thin min-h-0 flex-1 overflow-auto">
          <table className="data-table">
            <thead>
              <tr>
                {visibles.map(({ columna, indice }) => (
                  <th key={`${columna}-${indice}`} scope="col">
                    {columna.replace(/_/g, ' ').replace(/^./, (letra) => letra.toUpperCase())}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtradas.length === 0 ? (
                <tr>
                  <td colSpan={Math.max(visibles.length, 1)} className="py-10 text-center text-sm text-slate-500">
                    No hay registros para mostrar.
                  </td>
                </tr>
              ) : (
                filtradas.map(({ fila, indiceOriginal }) => (
                  <tr
                    key={indiceOriginal}
                    className={`cursor-pointer ${seleccion === indiceOriginal ? 'seleccionada' : ''}`}
                    onClick={() => { setSeleccion(indiceOriginal); setAviso('') }}
                    onDoubleClick={() => { setSeleccion(indiceOriginal); aceptar(fila) }}
                  >
                    {visibles.map(({ columna, indice }) => (
                      <td key={`${columna}-${indice}`}>
                        {fila[indice] === null || fila[indice] === undefined || fila[indice] === ''
                          ? '—'
                          : String(fila[indice])}
                      </td>
                    ))}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {aviso && <p role="alert" className="mx-5 mt-2 text-sm text-amber-600">{aviso}</p>}
        <footer className="flex items-center justify-end gap-2 border-t border-slate-100 px-5 py-4">
          <button type="button" className="btn btn-ghost" onClick={onCerrar}>Cancelar</button>
          <button type="button" className="btn btn-primary" onClick={confirmar}>Seleccionar</button>
        </footer>
      </div>
    </div>
  )
}

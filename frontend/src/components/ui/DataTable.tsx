import { useMemo, useState, type KeyboardEvent } from 'react'
import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type FilterFn,
  type SortingState,
} from '@tanstack/react-table'
import {
  AlertCircle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Search,
} from 'lucide-react'
import type { CellValue, TableData } from '../../types'
import { stockBajo } from '../../utils/cantidades'
import {
  camposVisibles,
  contextoFila,
  esColumnaNumerica,
  formatearCelda,
  prettyColumnName,
} from '../../utils/csv'
import { EmptyState } from './Status'

/** Busca tanto en el valor crudo como en su presentación (fechas MX, etc.). */
const filtroGlobal: FilterFn<CellValue[]> = (row, _columnId, filterValue) => {
  const aguja = String(filterValue).trim().toLowerCase()
  if (!aguja) return true
  const celdas = row.getVisibleCells()
  const contexto: Record<string, unknown> = {}
  celdas.forEach((celda) => {
    const columna = (celda.column.columnDef.meta as { columna?: string } | undefined)?.columna
    if (columna) contexto[columna] = celda.getValue()
  })
  return celdas.some((celda) => {
    const columna = (celda.column.columnDef.meta as { columna?: string } | undefined)?.columna ?? ''
    const valor = celda.getValue()
    const texto = `${String(valor ?? '')} ${formatearCelda(columna, valor, contexto)}`
    return texto.toLowerCase().includes(aguja)
  })
}

interface CeldaProps {
  valor: CellValue
  texto: string
  numerica: boolean
}

function Celda({ valor, texto, numerica }: CeldaProps) {
  if (valor === null || valor === undefined || valor === '') {
    return <span>—</span>
  }
  if (typeof valor === 'boolean') {
    if (texto === '✅' || texto === '❌') return <span>{texto}</span>
    const positivo = texto === 'Sí' || texto === 'Activo'
    return (
      <span
        className={`pill ${
          positivo ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'
        }`}
      >
        {texto}
      </span>
    )
  }
  if (numerica) return <span className="tabular-nums">{texto}</span>
  return <span>{texto}</span>
}

/** Agotado en rojo y stock bajo en amarillo. */
type AlertaStock = 'agotado' | 'bajo' | null

function alertaStock(fila: readonly CellValue[], columnas: readonly string[]): AlertaStock {
  const indiceStock = columnas.findIndex((columna) => columna.toLowerCase() === 'stock')
  if (indiceStock >= 0) {
    const valor = fila[indiceStock]
    const numero = Number(String(valor ?? '').replace(/,/g, ''))
    if (valor !== '' && valor !== null && valor !== undefined && Number.isFinite(numero)) {
      if (numero <= 0) return 'agotado'
      if (stockBajo(numero, fila[columnas.indexOf('stock_minimo')])) return 'bajo'
    }
  }
  const indiceEstado = columnas.findIndex((columna) =>
    ['estado', 'estatus'].includes(columna.toLowerCase()),
  )
  if (indiceEstado >= 0) {
    const estado = String(fila[indiceEstado] ?? '').toUpperCase()
    if (estado.includes('AGOTADO')) return 'agotado'
    if (estado.includes('BAJO')) return 'bajo'
  }
  return null
}

interface DataTableProps {
  data: TableData
  pageSize?: number
  onRowClick?: (row: CellValue[]) => void
  emptyMessage?: string
  /** Etiquetas amigables. Por defecto se activan si hay columnas técnicas. */
  prettyHeaders?: boolean
  loading?: boolean
  error?: string | null
  onRetry?: () => void
}

export function DataTable({
  data,
  pageSize = 10,
  onRowClick,
  emptyMessage,
  prettyHeaders,
  loading = false,
  error,
  onRetry,
}: DataTableProps) {
  const [sorting, setSorting] = useState<SortingState>([])
  const [globalFilter, setGlobalFilter] = useState('')
  const [seleccionada, setSeleccionada] = useState<string | null>(null)

  const usarEncabezadosAmigables =
    prettyHeaders ?? data.columns.some((columna) => columna.includes('_'))

  const contextoPorFila = useMemo(
    () => data.rows.map((fila) => contextoFila(data.columns, fila)),
    [data.columns, data.rows],
  )

  const columns = useMemo<ColumnDef<CellValue[]>[]>(
    () =>
      camposVisibles(data).map(({ nombre, i: index }) => ({
        id: `col-${index}`,
        header: usarEncabezadosAmigables ? prettyColumnName(nombre) : nombre,
        accessorFn: (fila) => fila[index] ?? '',
        meta: { columna: nombre },
        cell: ({ getValue, row }) => {
          const valor = getValue() as CellValue
          return (
            <Celda
              valor={valor}
              texto={formatearCelda(nombre, valor, contextoPorFila[row.index], {
                monedaConSimbolo: true,
              })}
              numerica={esColumnaNumerica(nombre)}
            />
          )
        },
      })),
    [data, usarEncabezadosAmigables, contextoPorFila],
  )

  const table = useReactTable({
    data: data.rows,
    columns,
    state: { sorting, globalFilter },
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    globalFilterFn: filtroGlobal,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    initialState: { pagination: { pageSize } },
  })

  const filas = table.getRowModel().rows
  const sinResultados = !loading && !error && filas.length === 0

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-5">
        <div className="relative w-full max-w-xs">
          <Search className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            className="input input--icono pl-9"
            placeholder="Buscar en la tabla…"
            aria-label="Buscar en la tabla"
            value={globalFilter}
            onChange={(event) => setGlobalFilter(event.target.value)}
          />
        </div>
        <span className="text-xs font-medium text-slate-500">
          {table.getFilteredRowModel().rows.length.toLocaleString('es-MX')} de{' '}
          {data.total.toLocaleString('es-MX')} registros
        </span>
      </div>

      <div className="table-wrap scroll-thin">
        <table className="data-table">
          <caption className="sr-only">Tabla de {columns.length} columnas y {data.total} registros</caption>
          <thead>
            {table.getHeaderGroups().map((grupo) => (
              <tr key={grupo.id}>
                {grupo.headers.map((header) => {
                  const orden = header.column.getIsSorted()
                  return (
                    <th
                      key={header.id}
                      scope="col"
                      aria-sort={
                        orden === 'asc' ? 'ascending' : orden === 'desc' ? 'descending' : 'none'
                      }
                    >
                      <button
                        type="button"
                        className="flex items-center gap-1.5 hover:text-brand-600"
                        onClick={header.column.getToggleSortingHandler()}
                      >
                        {flexRender(header.column.columnDef.header, header.getContext())}
                        {orden === 'asc' ? (
                          <ArrowUp className="h-3 w-3" />
                        ) : orden === 'desc' ? (
                          <ArrowDown className="h-3 w-3" />
                        ) : (
                          <ArrowUpDown className="h-3 w-3 opacity-40" />
                        )}
                      </button>
                    </th>
                  )
                })}
              </tr>
            ))}
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={columns.length} className="py-12 text-center">
                  <Loader2 className="mx-auto mb-2 h-7 w-7 animate-spin text-brand-500" aria-hidden="true" />
                  <p className="text-sm text-slate-500" role="status" aria-live="polite">
                    Cargando datos…
                  </p>
                </td>
              </tr>
            ) : error ? (
              <tr>
                <td colSpan={columns.length} className="py-12 text-center" role="alert">
                  <AlertCircle className="mx-auto mb-2 h-7 w-7 text-rose-500" aria-hidden="true" />
                  <p className="text-sm text-rose-700">{error}</p>
                  {onRetry && (
                    <button type="button" className="btn btn-ghost mt-3" onClick={onRetry}>
                      Reintentar
                    </button>
                  )}
                </td>
              </tr>
            ) : sinResultados ? (
              <tr>
                <td colSpan={columns.length} className="py-12 text-center">
                  <EmptyState mensaje={emptyMessage ?? 'No hay registros para mostrar.'} compacto />
                </td>
              </tr>
            ) : (
              filas.map((fila) => {
                const alerta = alertaStock(fila.original, data.columns)
                return (
                  <tr
                    key={fila.id}
                    {...(onRowClick
                      ? {
                          role: 'button' as const,
                          tabIndex: 0,
                          onKeyDown: (evento: KeyboardEvent<HTMLTableRowElement>) => {
                            if (evento.key === 'Enter' || evento.key === ' ') {
                              evento.preventDefault()
                              setSeleccionada(fila.id)
                              onRowClick?.(fila.original)
                            }
                          },
                        }
                      : {})}
                    onClick={() => {
                      setSeleccionada(fila.id)
                      onRowClick?.(fila.original)
                    }}
                    className={[
                      onRowClick ? 'cursor-pointer' : '',
                      seleccionada === fila.id ? 'seleccionada' : '',
                      alerta === 'agotado' ? 'fila-agotada' : '',
                      alerta === 'bajo' ? 'fila-stock-bajo' : '',
                    ]
                      .filter(Boolean)
                      .join(' ')}
                    title={
                      alerta === 'agotado'
                        ? 'Producto agotado'
                        : alerta === 'bajo'
                            ? 'Stock bajo: se alcanzó el mínimo de reposición'
                          : undefined
                    }
                  >
                    {fila.getVisibleCells().map((celda) => (
                      <td
                        key={celda.id}
                        className={
                          esColumnaNumerica(
                            (celda.column.columnDef.meta as { columna?: string } | undefined)
                              ?.columna ?? '',
                          )
                            ? 'celda-numerica'
                            : ''
                        }
                      >
                        {flexRender(celda.column.columnDef.cell, celda.getContext())}
                      </td>
                    ))}
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between gap-3 px-4 py-3 sm:px-5">
        <span className="text-xs text-slate-500">
          Página {table.getState().pagination.pageIndex + 1} de {Math.max(table.getPageCount(), 1)}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            className="btn btn-ghost !px-3 !py-1.5"
            onClick={() => table.previousPage()}
            disabled={!table.getCanPreviousPage() || loading || Boolean(error)}
            aria-label="Página anterior"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <button
            type="button"
            className="btn btn-ghost !px-3 !py-1.5"
            onClick={() => table.nextPage()}
            disabled={!table.getCanNextPage() || loading || Boolean(error)}
            aria-label="Página siguiente"
          >
            <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      </div>
    </div>
  )
}

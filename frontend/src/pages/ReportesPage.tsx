import { Opciones } from '../components/ui/Opciones'
import { ExportarReporte } from '../components/ui/ExportarReporte'
import { useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { Download, FileSpreadsheet, FileText, Printer, RefreshCw, X } from 'lucide-react'
import { useApi } from '../api/useApi'
import { DataTable } from '../components/ui/DataTable'
import { TicketHistorial } from '../components/ReceiptPrint'
import { haceDias, hoy } from '../utils/fechas'
import { KpiCard } from '../components/ui/KpiCard'
import { Analisis } from '../components/Analisis'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { CellValue, TableData } from '../types'
import { dinero, numero } from '../utils/csv'

type ClavePeriodo = 'HOY' | 'SEMANA' | 'QUINCENA' | 'MES' | 'MES_ANTERIOR' | 'CUSTOM'

const PERIODOS: { valor: ClavePeriodo; texto: string }[] = [
  { valor: 'HOY', texto: 'Hoy' },
  { valor: 'SEMANA', texto: 'Esta semana' },
  { valor: 'QUINCENA', texto: 'Quincena actual' },
  { valor: 'MES', texto: 'Este mes' },
  { valor: 'MES_ANTERIOR', texto: 'Mes anterior' },
  { valor: 'CUSTOM', texto: 'Rango personalizado' },
]

interface PeriodoData {
  tipo: string
  desde: string
  hasta: string
  desde_mx: string
  hasta_mx: string
  etiqueta: string
}

interface Comparativo {
  desde: string
  hasta: string
  desde_mx: string
  hasta_mx: string
  etiqueta: string
  ventas: {
    bruto: number
    devoluciones: number
    total: number
    transacciones: number
    ticket_promedio: number
    metodo_pago: string
    utilidad: number
    top_cols: string[]
    top_rows: CellValue[][]
  }
  compras: {
    total: number
    ordenes: number
    prov_cols: string[]
    prov_rows: CellValue[][]
  }
  inventario: {
    valor_total: number
    low_cols: string[]
    low_rows: CellValue[][]
    no_move_cols: string[]
    no_move_rows: CellValue[][]
  }
  utilidad: number
  corte_actual: { cols: string[]; rows: CellValue[][]; total: number }
  corte_anterior: { cols: string[]; rows: CellValue[][]; total: number }
  variacion_pct: number | null
  resumen?: string
}

function aTabla(columnas: string[], filas: CellValue[][]): TableData {
  return { columns: columnas, rows: filas, total: filas.length }
}

/** Variación con signo y dos decimales. */
const porcentaje = (valor: number) => `${valor >= 0 ? '+' : ''}${valor.toFixed(2)}%`

export function ReportesPage() {
  const [periodo, setPeriodo] = useState<ClavePeriodo>('MES')
  const [desde, setDesde] = useState(haceDias(30))
  const [hasta, setHasta] = useState(hoy())
  const [detalle, setDetalle] = useState<number | null>(null)
  const [aviso, setAviso] = useState('')

  const filtros = new URLSearchParams({ tipo: periodo, desde, hasta })
  const rango = useApi<PeriodoData>(`/api/periodos?${filtros}`)
  const comparativo = useApi<Comparativo>(
    rango.data
      ? `/api/reportes/comparativo?desde=${rango.data.desde}&hasta=${rango.data.hasta}`
      : null,
  )
  const historial = useApi<TableData>(
    rango.data
      ? `/api/reportes/ventas?desde=${rango.data.desde}&hasta=${rango.data.hasta}`
      : null,
  )
  const detalleData = useApi<TableData>(detalle === null ? null : `/api/reportes/ventas/${detalle}/detalle`)

  if (rango.loading || comparativo.loading) return <LoadingState mensaje="Generando reporte…" />
  if (rango.error || comparativo.error) {
    return <ErrorState mensaje={rango.error || comparativo.error} onRetry={() => { rango.reload(); comparativo.reload() }} />
  }
  const datos = comparativo.data
  if (!datos) return null

  const grafica = [
    { nombre: 'Ventas', valor: datos.ventas.total, color: '#1a73e8' },
    { nombre: 'Compras', valor: datos.compras.total, color: '#ea4335' },
    // La utilidad se pinta en verde si es positiva y en rojo si no.
    { nombre: 'Utilidad bruta', valor: datos.utilidad, color: datos.utilidad >= 0 ? '#34a853' : '#ea4335' },
  ]
  const sinDatos = grafica.every(d => d.valor === 0) && !datos.ventas.transacciones && !datos.compras.ordenes

  return (
    <>
      <SectionCard
        titulo="Reportes por periodo"
        subtitulo={`${datos.etiqueta} · ${datos.desde_mx} a ${datos.hasta_mx}`}
        acciones={
          <div className="flex flex-wrap items-center gap-2.5">
            <button type="button" className="btn btn-ghost min-w-0 !px-3 !py-1.5 !text-xs" onClick={() => { rango.reload(); comparativo.reload(); historial.reload() }}>
              <RefreshCw className="h-4 w-4 shrink-0" /> <span className="truncate">Generar</span>
            </button>
            <ExportarReporte tipo="reporte" desde={datos.desde} hasta={datos.hasta} avisar={setAviso} />
          </div>
        }
      >
        <div className="grid gap-4 p-5 sm:grid-cols-3">
          <div>
            <label className="label" htmlFor="periodo-reporte">Periodo</label>
            <select
              id="periodo-reporte"
              className="input"
              value={periodo}
              onChange={(event) => setPeriodo(event.target.value as ClavePeriodo)}
            >
              <Opciones lista={PERIODOS} />
            </select>
          </div>
          <div>
            <label className="label" htmlFor="desde-reporte">Desde</label>
            <input
              id="desde-reporte"
              type="date"
              className="input"
              value={desde}
              disabled={periodo !== 'CUSTOM'}
              onChange={(event) => setDesde(event.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="hasta-reporte">Hasta</label>
            <input
              id="hasta-reporte"
              type="date"
              className="input"
              value={hasta}
              disabled={periodo !== 'CUSTOM'}
              onChange={(event) => setHasta(event.target.value)}
            />
          </div>
        </div>
        {aviso && <p className="px-5 pb-4 text-sm text-amber-700">{aviso}</p>}
      </SectionCard>

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          titulo="Ventas netas"
          valor={dinero(datos.ventas.total)}
          icono={FileText}
          tono="brand"
          pie={`${numero(datos.ventas.transacciones)} transacciones · ticket ${dinero(datos.ventas.ticket_promedio)}`}
        />
        <KpiCard
          titulo="Total comprado"
          valor={dinero(datos.compras.total)}
          icono={Download}
          tono="rose"
          pie={`${numero(datos.compras.ordenes)} órdenes registradas`}
        />
        <KpiCard
          titulo="Utilidad bruta estimada"
          valor={dinero(datos.utilidad)}
          icono={FileSpreadsheet}
          tono="emerald"
          pie={`Pago más usado: ${datos.ventas.metodo_pago}`}
        />
        <KpiCard
          titulo="Cobros netos sin crédito"
          valor={dinero(datos.corte_actual.total)}
          icono={Printer}
          tono="sky"
          pie={`Anterior ${dinero(datos.corte_anterior.total)} · ${datos.variacion_pct == null ? 'Sin base de comparación' : porcentaje(datos.variacion_pct)}`}
        />
      </div>

      <Analisis desde={datos.desde} hasta={datos.hasta} />
      <SectionCard titulo="Ventas vs Compras" subtitulo={`Utilidad bruta: ventas netas menos costo de ventas · ${datos.etiqueta}`}>
        {sinDatos ? (
          <p className="px-5 py-16 text-center text-sm text-slate-400">
            Sin datos para el periodo seleccionado
          </p>
        ) : (
          <div className="h-72 p-5">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={grafica} layout="vertical" margin={{ top: 8, right: 32, left: 8, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#eef1f6" />
                <XAxis type="number" tick={{ fontSize: 11, fill: '#94a3b8' }} />
                <YAxis type="category" dataKey="nombre" width={90} tick={{ fontSize: 12, fill: '#64748b' }} />
                <Tooltip
                  cursor={{ fill: '#f1f3ff' }}
                  formatter={(valor: number) => dinero(valor)}
                  contentStyle={{ borderRadius: 12, border: '1px solid #e8ecf3' }}
                />
                <Bar dataKey="valor" radius={[0, 8, 8, 0]} maxBarSize={28}>
                  {grafica.map((entrada) => <Cell key={entrada.nombre} fill={entrada.color} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </SectionCard>

      <div className="grid gap-5 xl:grid-cols-2">
        <SectionCard titulo="Top ventas del periodo" subtitulo="10 productos con mayor importe vendido">
          <DataTable data={aTabla(datos.ventas.top_cols, datos.ventas.top_rows)} pageSize={6} />
        </SectionCard>
        <SectionCard titulo="Stock bajo y agotado" subtitulo="Existencias actuales">
          <DataTable data={aTabla(datos.inventario.low_cols, datos.inventario.low_rows)} pageSize={6} />
        </SectionCard>
      </div>

      <SectionCard titulo="Proveedores por monto comprado" subtitulo="Top del periodo">
        <DataTable data={aTabla(datos.compras.prov_cols, datos.compras.prov_rows)} pageSize={6} />
      </SectionCard>

      {historial.data && (
        <SectionCard titulo="Historial de ventas" subtitulo={`Originales ${dinero(datos.ventas.bruto)} · Devoluciones y cancelaciones del periodo ${dinero(datos.ventas.devoluciones)} · Neto ${dinero(datos.ventas.total)}`}>
          <DataTable
            data={historial.data}
            onRowClick={(fila) => {
              const indice = historial.data?.columns.indexOf('_id_venta_real') ?? -1
              const id = Number(indice >= 0 ? fila[indice] : fila[0])
              if (id) setDetalle(id)
            }}
          />
        </SectionCard>
      )}

      {detalle !== null && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-ink-900/50 p-4" onClick={() => setDetalle(null)}>
          <div className="card max-h-[90vh] w-full max-w-3xl overflow-y-auto" role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
            <header className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
              <h2 className="text-sm font-bold text-ink-900">Detalle de venta #{detalle}</h2>
              <button type="button" className="rounded-lg p-1.5 hover:bg-slate-100" onClick={() => setDetalle(null)} aria-label="Cerrar detalle">
                <X className="h-5 w-5 text-slate-500" />
              </button>
            </header>
            {detalleData.loading ? <LoadingState /> : detalleData.error ? <ErrorState mensaje={detalleData.error} /> : detalleData.data ? (
              <>
                <DataTable data={detalleData.data} pageSize={8} />
                <TicketHistorial key={detalle} idVenta={detalle} />
              </>
            ) : null}
          </div>
        </div>
      )}

    </>
  )
}

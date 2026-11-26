import { useState, type FormEvent } from 'react'
import {
  CircleDollarSign,
  Clock,
  Coins,
  CreditCard,
  Download,
  FileSpreadsheet,
  FileText,
  ReceiptText,
  RefreshCw,
  Scale,
  Save,
  type LucideIcon,
} from 'lucide-react'
import axios from 'axios'
import client, { errorMessage } from '../api/client'
import { useApi } from '../api/useApi'
import { DataTable } from '../components/ui/DataTable'
import { KpiCard } from '../components/ui/KpiCard'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { CellValue, TableData } from '../types'
import { dinero } from '../utils/csv'

interface CorteResumen {
  cols: string[]
  rows: CellValue[][]
  total: number
  breakdown: Record<string, number>
  ventas: number
  primera_venta: string | null
  ultima_venta: string | null
}

const ICONOS: LucideIcon[] = [CircleDollarSign, CreditCard, Coins, ReceiptText, Scale]
const METODOS_CANONICOS = ['EFECTIVO', 'TARJETA', 'TRANSFERENCIA']

/** Fecha local ISO (evita el desfase UTC de toISOString en horas nocturnas MX). */
function isoLocal(fecha: Date): string {
  const anio = fecha.getFullYear()
  const mes = String(fecha.getMonth() + 1).padStart(2, '0')
  const dia = String(fecha.getDate()).padStart(2, '0')
  return `${anio}-${mes}-${dia}`
}

function hoy(): string {
  return isoLocal(new Date())
}

function haceDias(dias: number): string {
  const fecha = new Date()
  fecha.setDate(fecha.getDate() - dias)
  return isoLocal(fecha)
}

/** ISO de la BD -> dd/MM/yyyy [HH:mm]. */
function fechaMx(valor: string | null): string {
  if (!valor) return 'N/D'
  const partes = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?/.exec(valor)
  if (!partes) return valor
  const [, anio, mes, dia, hora, minuto] = partes
  return hora && minuto ? `${dia}/${mes}/${anio} ${hora}:${minuto}` : `${dia}/${mes}/${anio}`
}

/** Fecha local en dd-mm-yyyy para el nombre del archivo descargado. */
function fechaArchivo(): string {
  return hoy().split('-').reverse().join('-')
}

function descargarBlob(blob: Blob, nombre: string): void {
  const url = URL.createObjectURL(blob)
  const enlace = document.createElement('a')
  enlace.href = url
  enlace.download = nombre
  enlace.click()
  URL.revokeObjectURL(url)
}

/** Con responseType='blob' el detail de FastAPI llega como blob: se decodifica. */
async function mensajeError(err: unknown): Promise<string> {
  if (axios.isAxiosError(err) && err.response?.data instanceof Blob) {
    const texto = await err.response.data.text()
    try {
      const cuerpo = JSON.parse(texto) as { detail?: unknown }
      if (typeof cuerpo.detail === 'string') return cuerpo.detail
    } catch { /* no era JSON: se usa el texto plano */ }
    return texto || errorMessage(err)
  }
  return errorMessage(err)
}

export function CortePage() {
  const [desde, setDesde] = useState(haceDias(30))
  const [hasta, setHasta] = useState(hoy())
  // El resumen corresponde siempre al turno de hoy, no a todo el historial.
  const hoyIso = hoy()
  const resumen = useApi<CorteResumen>(`/api/corte/resumen?desde=${hoyIso}&hasta=${hoyIso}`)
  const historial = useApi<TableData>(`/api/corte/historial?desde=${desde}&hasta=${hasta}`)
  const [totalFisico, setTotalFisico] = useState('')
  const [nota, setNota] = useState('')
  const [mensaje, setMensaje] = useState('')
  const [error, setError] = useState('')
  const [guardando, setGuardando] = useState(false)
  const [exportando, setExportando] = useState<'xlsx' | 'pdf' | null>(null)

  const guardar = async (event: FormEvent) => {
    event.preventDefault()
    setError('')
    setMensaje('')
    setGuardando(true)
    try {
      const respuesta = await client.post('/api/corte', {
        total_fisico: Number(totalFisico),
        nota: nota.trim() || null,
      })
      setMensaje(
        `Corte guardado. Diferencia: ${dinero(respuesta.data.diferencia)}`,
      )
      setTotalFisico('')
      setNota('')
      resumen.reload()
      historial.reload()
    } catch (err: unknown) {
      setError(errorMessage(err))
    } finally {
      setGuardando(false)
    }
  }

  const exportar = async (formato: 'xlsx' | 'pdf') => {
    setError('')
    setExportando(formato)
    try {
      const respuesta = await client.get<Blob>(
        `/api/exportes/corte?desde=${desde}&hasta=${hasta}&formato=${formato}`,
        { responseType: 'blob' },
      )
      descargarBlob(
        new Blob([respuesta.data], { type: respuesta.headers['content-type'] as string || 'application/octet-stream' }),
        `corte_caja_${fechaArchivo()}.${formato}`,
      )
    } catch (err: unknown) {
      setError(`No se pudo exportar el corte: ${await mensajeError(err)}`)
    } finally {
      setExportando(null)
    }
  }

  if (resumen.loading || historial.loading) return <LoadingState mensaje="Cargando cortes…" />
  if (resumen.error || historial.error) return <ErrorState mensaje={resumen.error || historial.error} />

  const datos = resumen.data
  const cols = historial.data?.columns ?? []
  // El endpoint actual ignora desde/hasta: se filtra también en cliente para que
  // los filtros funcionen hoy mismo sin depender de otro módulo del backend.
  const indiceFecha = cols.findIndex((col) => col.toLowerCase() === 'fecha')
  const filas = (historial.data?.rows ?? []).filter((fila) => {
    if (indiceFecha < 0) return true
    const valor = String(fila[indiceFecha] ?? '').slice(0, 10)
    return !valor || (valor >= desde && valor <= hasta)
  })
  const historialFiltrado: TableData = { columns: cols, rows: filas, total: filas.length }
  const ultimo = filas[0]
  const diferenciaIndex = cols.indexOf('diferencia')
  const breakdown = datos?.breakdown ?? {}
  // Se muestran siempre Efectivo / Tarjeta / Transferencia, aunque sean 0.
  const nombresMetodo = [
    ...METODOS_CANONICOS,
    ...Object.keys(breakdown).filter((metodo) => !METODOS_CANONICOS.includes(metodo)),
  ]
  const metodos: [string, number][] = nombresMetodo.map((metodo) => [
    metodo.charAt(0) + metodo.slice(1).toLowerCase(),
    Number(breakdown[metodo]) || 0,
  ])

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {metodos.length > 0
          ? metodos.map(([metodo, total], indice) => {
              const Icono = ICONOS[indice % ICONOS.length]
              return (
                <KpiCard
                  key={metodo}
                  titulo={metodo}
                  valor={dinero(total)}
                  icono={Icono}
                  tono={(['brand', 'sky', 'emerald', 'amber'] as const)[indice % 4]}
                  pie="del turno de hoy"
                />
              )
            })
          : <KpiCard titulo="Sin ventas hoy" valor={dinero(0)} icono={Coins} tono="brand" />}
        <KpiCard titulo="Ventas registradas" valor={String(datos?.ventas ?? 0)} icono={ReceiptText} tono="sky" pie="turno de hoy" />
      </div>

      <SectionCard titulo="Resumen del turno" subtitulo=" Primer y último movimiento del día">
        <div className="flex flex-wrap gap-x-8 gap-y-2 px-5 py-4 text-sm text-slate-600">
          <span className="flex items-center gap-2"><Clock className="h-4 w-4 text-slate-400" /> Primera venta: <strong>{fechaMx(datos?.primera_venta ?? null)}</strong></span>
          <span className="flex items-center gap-2"><Clock className="h-4 w-4 text-slate-400" /> Última venta: <strong>{fechaMx(datos?.ultima_venta ?? null)}</strong></span>
          <span className="flex items-center gap-2"><CircleDollarSign className="h-4 w-4 text-slate-400" /> Total en caja: <strong>{dinero(datos?.total)}</strong></span>
        </div>
      </SectionCard>

      <div className="grid gap-5 xl:grid-cols-[360px_1fr]">
        <SectionCard titulo="Realizar corte" subtitulo="Registra el efectivo contado">
          <form onSubmit={guardar} className="space-y-4 p-5">
            <div>
              <label className="label" htmlFor="total-fisico">Total físico contado</label>
              <input
                id="total-fisico"
                type="number"
                step="0.01"
                min="0"
                required
                className="input"
                placeholder="0.00"
                value={totalFisico}
                onChange={(event) => setTotalFisico(event.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="nota-corte">Nota (opcional)</label>
              <input
                id="nota-corte"
                className="input"
                placeholder="Observaciones del corte"
                value={nota}
                onChange={(event) => setNota(event.target.value)}
              />
            </div>
            <button type="submit" className="btn btn-primary min-w-0 w-full" disabled={guardando}>
              <Save className="h-4 w-4 shrink-0" /> <span className="truncate">{guardando ? 'Guardando…' : 'Realizar corte'}</span>
            </button>
            {mensaje && <p className="rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{mensaje}</p>}
            {error && <p className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}
          </form>
        </SectionCard>

        <SectionCard
          titulo="Historial de cortes"
          subtitulo="Últimos registros"
          acciones={
            <div className="flex flex-wrap items-end gap-2.5">
              <div className="min-w-0">
                <label className="label" htmlFor="desde-corte">Desde</label>
                <input id="desde-corte" type="date" className="input !py-1.5 !text-xs" value={desde} onChange={(event) => setDesde(event.target.value)} />
              </div>
              <div className="min-w-0">
                <label className="label" htmlFor="hasta-corte">Hasta</label>
                <input id="hasta-corte" type="date" className="input !py-1.5 !text-xs" value={hasta} onChange={(event) => setHasta(event.target.value)} />
              </div>
              <button type="button" className="btn btn-ghost min-w-0 !px-3 !py-1.5 !text-xs" onClick={historial.reload}>
                <RefreshCw className="h-4 w-4 shrink-0" /> <span className="truncate">Actualizar historial</span>
              </button>
              <button type="button" className="btn btn-ghost min-w-0 !px-3 !py-1.5 !text-xs" disabled={exportando !== null} onClick={() => void exportar('xlsx')}>
                <FileSpreadsheet className="h-4 w-4 shrink-0" /> <span className="truncate">{exportando === 'xlsx' ? 'Exportando…' : 'Exportar Excel'}</span>
              </button>
              <button type="button" className="btn btn-ghost min-w-0 !px-3 !py-1.5 !text-xs" disabled={exportando !== null} onClick={() => void exportar('pdf')}>
                <FileText className="h-4 w-4 shrink-0" /> <span className="truncate">{exportando === 'pdf' ? 'Exportando…' : 'Exportar PDF'}</span>
              </button>
            </div>
          }
        >
          <div className="grid gap-3 px-5 py-4 sm:grid-cols-3">
            <KpiCard titulo="Total del sistema" valor={dinero(datos?.total)} icono={CircleDollarSign} tono="brand" />
            <KpiCard titulo="Último corte" valor={dinero(ultimo?.[cols.indexOf('total_fisico')])} icono={Coins} tono="emerald" />
            <KpiCard
              titulo="Última diferencia"
              valor={dinero(ultimo && diferenciaIndex >= 0 ? ultimo[diferenciaIndex] : 0)}
              icono={Scale}
              tono="amber"
            />
          </div>
          {historial.data ? <DataTable data={historialFiltrado} pageSize={8} /> : null}
        </SectionCard>
      </div>

      <p className="flex items-center gap-2 px-1 text-xs text-slate-400">
        <Download className="h-3 w-3" /> Excel y PDF incluyen resumen, detalle de cortes y formatos en pesos mexicanos.
      </p>
    </>
  )
}

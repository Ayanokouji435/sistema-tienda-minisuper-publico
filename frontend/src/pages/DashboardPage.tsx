import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Label,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { Ban, Boxes, CircleDollarSign, ReceiptText, RefreshCw, TrendingUp } from 'lucide-react'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { DataTable } from '../components/ui/DataTable'
import { KpiCard } from '../components/ui/KpiCard'
import { Asistente } from '../components/Asistente'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { TableData } from '../types'
import { dinero, formatearCantidad, numero } from '../utils/csv'
import { rutaLogo, tituloMarca, useIdentidad } from '../Identidad'

interface DashboardData {
  avisos?: { vencidos: number; proximos: number; cobros: number; turnos: number; sucursales: number }
  acceso_financiero?: boolean
  total_hoy?: number
  comparativa_pct?: number | null
  fecha_operativa?: string
  ventas_hoy?: number
  ticket_promedio?: number
  stock_bajo?: number
  agotados?: number
  ult_cols?: string[]
  ult_rows?: (string | number | boolean | null)[][]
  top_cols?: string[]
  top_rows?: (string | number | boolean | null)[][]
  pay_cols?: string[]
  pay_rows?: (string | number | boolean | null)[][]
  chart_week?: (string | number)[][]
}

const COLORES = ['#4f46e5', '#10b981', '#f59e0b', '#f43f5e', '#0ea5e9', '#8b5cf6']

export function DashboardPage() {
  const { user } = useAuth()
  const { marca } = useIdentidad()
  const { data, error, loading, reload } = useApi<DashboardData>('/api/dashboard')

  // Auto-refresh cada 5 minutos, con limpieza al desmontar.
  useEffect(() => {
    const temporizador = window.setInterval(() => reload(), 5 * 60 * 1000)
    return () => window.clearInterval(temporizador)
  }, [reload])

  if (loading) return <LoadingState mensaje="Cargando indicadores…" />
  if (error) return <ErrorState mensaje={error} onRetry={reload} />
  if (!data) return null

  const ahora = new Date()
  const hora = ahora.getHours()
  const saludo = hora < 12 ? 'Buenos días' : hora < 19 ? 'Buenas tardes' : 'Buenas noches'
  const fecha = ahora.toLocaleDateString('es-MX', { timeZone: 'America/Mexico_City', day: 'numeric', month: 'long', year: 'numeric' })
  const hoyISO = data.fecha_operativa
  const esDueno = String(user?.rol ?? '').toUpperCase() === 'DUENO'
  const puedeVerVentas = esDueno || Boolean(user?.puede_ver_ventas)
  const accesoFinanciero = data.acceso_financiero ?? esDueno
  const totalHoy = Number(data.total_hoy) || 0
  const ventasHoy = Number(data.ventas_hoy) || 0
  const comparativa = data.comparativa_pct
  const ticketPromedio = data.ticket_promedio ?? 0

  const semana = (data.chart_week ?? []).map((fila) => ({ dia: String(fila[0]), ventas: Number(fila[1]) || 0 }))
  const pagos = (data.pay_rows ?? []).map((fila) => ({ metodo: String(fila[0]), total: Number(fila[1]) || 0 }))
  const top = (data.top_rows ?? []).map((fila) => ({
    producto: String(fila[0]).slice(0, 26),
    cantidad: formatearCantidad(fila[1], fila[3]),
    unidad: String(fila[3] ?? ''),
    // Se muestra nombre / cantidad / monto en "Productos más vendidos hoy".
    monto: Number(fila[2]) || 0,
  }))
  const ultimas: TableData = { columns: data.ult_cols ?? [], rows: data.ult_rows ?? [], total: (data.ult_rows ?? []).length }

  return (
    <>
      <section className="hero p-6 text-white sm:p-8">
        <div className="relative z-10 flex flex-wrap items-center justify-between gap-7">
          <div className="max-w-xl">
            <span className="pill bg-white/15 text-white ring-1 ring-white/20">{saludo}</span>
            <div className="mt-4 flex items-center gap-2.5">
              {marca.logo_principal && <img src={rutaLogo(marca.logo_principal)} alt="" className="h-11 w-11 shrink-0 object-contain" />}
              <p className="text-xs font-semibold uppercase tracking-widest text-white/60">
                {tituloMarca(marca)}
              </p>
            </div>
            <h2 className="mt-1 text-3xl font-bold tracking-tight sm:text-4xl">{user?.nombre}</h2>
            <p className="mt-2 text-sm leading-relaxed text-white/70">
              {accesoFinanciero
                ? `Este es el resumen de tu negocio al ${fecha}. Mantén el pulso de tus ventas e inventario desde aquí.`
                : `Este es el resumen de inventario al ${fecha}. Tu rol no tiene acceso a las métricas financieras.`}
            </p>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              {puedeVerVentas && (
                <Link to="/ventas" className="btn min-w-0 bg-white text-brand-700 shadow-lg shadow-indigo-950/20 hover:bg-brand-50">
                  <CircleDollarSign className="h-4 w-4 shrink-0" /> Ir a ventas
                </Link>
              )}
              {data.stock_bajo !== undefined && (
                <Link to="/inventario" className="btn min-w-0 border border-white/30 text-white hover:bg-white/10">
                  <Boxes className="h-4 w-4 shrink-0" /> Ver inventario
                </Link>
              )}
              {esDueno && (
                <Link to="/reportes" className="btn min-w-0 border border-white/30 text-white hover:bg-white/10">
                  <TrendingUp className="h-4 w-4 shrink-0" /> Reportes
                </Link>
              )}
              <button
                type="button"
                className="btn min-w-0 border border-white/30 text-white hover:bg-white/10 disabled:opacity-60"
                onClick={reload}
                disabled={loading}
              >
                <RefreshCw className="h-4 w-4 shrink-0" /> Actualizar
              </button>
            </div>
          </div>
          {accesoFinanciero && (
            <div className="min-w-[200px] rounded-2xl border border-white/15 bg-white/10 p-5 backdrop-blur-md">
              <p className="text-xs font-semibold uppercase tracking-wider text-white/60">Ventas netas de hoy</p>
              <p className="mt-2 text-3xl font-bold tabular-nums">{dinero(totalHoy)}</p>
              <p className="mt-2 text-xs text-white/70">
                {comparativa == null ? 'Sin base de comparación ayer'
                  : `${comparativa > 0 ? '+' : ''}${comparativa.toFixed(2)}% vs. ayer`}
              </p>
            </div>
          )}
        </div>
      </section>

      {esDueno && <Asistente />}
      {esDueno && data.avisos && Object.values(data.avisos).some(n => n > 0) && (
        <section className="card p-4 text-sm" aria-labelledby="avisos-tienda">
          <h2 id="avisos-tienda" className="mb-2 font-semibold">Pendientes de la tienda</h2>
          <div className="flex flex-wrap gap-2" aria-live="polite">
            {[
              [data.avisos.vencidos, 'Lotes vencidos en Matriz', '/abasto'],
              [data.avisos.proximos, 'Lotes por vencer en 30 días', '/abasto'],
              [data.avisos.sucursales, 'Lotes vencidos o próximos en sucursales', '/sucursales'],
              [data.avisos.cobros, 'Cobros por verificar', '/ventas'],
              [data.avisos.turnos, 'Turnos abiertos de días anteriores', '/turnos'],
            ].map(([n, etiqueta, ruta]) => Number(n) > 0 && (
              <Link key={ruta + String(etiqueta)} to={String(ruta)} className="btn btn-ghost whitespace-normal text-left">
                <strong className="text-amber-800 dark:text-amber-200">{n}</strong> {etiqueta}
              </Link>
            ))}
          </div>
        </section>
      )}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {accesoFinanciero && (
          <>
            <Link to={`/ventas?desde=${hoyISO}&hasta=${hoyISO}`} className="block" aria-label="Ver ventas de hoy">
              <KpiCard titulo="Transacciones" valor={numero(ventasHoy)} icono={ReceiptText} tono="sky" pie="ventas registradas hoy" />
            </Link>
            <Link to={`/ventas?desde=${hoyISO}&hasta=${hoyISO}`} className="block" aria-label="Ver detalle de ventas">
              <KpiCard titulo="Ticket promedio" valor={dinero(ticketPromedio)} icono={CircleDollarSign} tono="brand" pie="por transacción" />
            </Link>
          </>
        )}
        {data.stock_bajo !== undefined && data.agotados !== undefined && (
          <>
            <Link to="/inventario?tab=productos&stock=LOW" className="block" aria-label="Ver inventario con stock bajo">
              <KpiCard titulo="Stock bajo" valor={numero(data.stock_bajo)} icono={Boxes} tono="amber" pie="productos por reponer" />
            </Link>
            <Link to="/inventario?tab=productos&stock=OUT" className="block" aria-label="Ver productos agotados">
              <KpiCard titulo="Agotados" valor={numero(data.agotados)} icono={Ban} tono="rose" pie="sin existencias" />
            </Link>
          </>
        )}
      </div>

      {accesoFinanciero && (
      <>
      <div className="grid gap-5 xl:grid-cols-[1.6fr_1fr]">
        <SectionCard titulo="Ventas de la semana" subtitulo="Tendencia de los últimos 7 días">
          <div className="h-72 p-4">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={semana} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
                <defs>
                  <linearGradient id="ventasSemana" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#818cf8" stopOpacity={0.45} />
                    <stop offset="95%" stopColor="#818cf8" stopOpacity={0.02} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#eef1f6" />
                <XAxis dataKey="dia" tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: '#94a3b8' }} />
                <YAxis tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: '#94a3b8' }} />
                <Tooltip
                  cursor={{ stroke: '#c7d2fe', strokeWidth: 2 }}
                  formatter={(valor: number) => [dinero(valor), 'Ventas']}
                  contentStyle={{ borderRadius: 12, border: '1px solid #e8ecf3', boxShadow: '0 10px 30px rgba(15,23,42,.08)' }}
                />
                <Area type="monotone" dataKey="ventas" stroke="#4f46e5" strokeWidth={2.5} fill="url(#ventasSemana)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard titulo="Cobros netos de hoy" subtitulo="Por método de pago, después de devoluciones y sin crédito">
          <div className="h-72 p-4">
            {pagos.every(p => p.total === 0) ? (
              <p className="py-16 text-center text-sm">Sin cobros netos hoy</p>
            ) : pagos.some(p => p.total < 0) ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={pagos} layout="vertical">
                  <XAxis type="number" />
                  <YAxis type="category" dataKey="metodo" width={128} />
                  <Tooltip formatter={(valor: number) => dinero(valor)} />
                  <Bar dataKey="total" name="Cobro neto" maxBarSize={28}>
                    {pagos.map(p => <Cell key={p.metodo} fill={p.total < 0 ? '#e11d48' : '#10b981'} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            ) : <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={pagos} dataKey="total" nameKey="metodo" innerRadius={58} outerRadius={90} paddingAngle={3} stroke="none">
                  {pagos.map((entrada, index) => (
                    <Cell key={entrada.metodo} fill={COLORES[index % COLORES.length]} />
                  ))}
                  <Label value="PAGOS" position="center" fill="#94a3b8" fontSize={11} fontWeight={700} />
                </Pie>
                <Tooltip formatter={(valor: number) => dinero(valor)} contentStyle={{ borderRadius: 12, border: '1px solid #e8ecf3' }} />
                <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>}
          </div>
        </SectionCard>
      </div>

      <div className="grid gap-5 xl:grid-cols-[1fr_1.6fr]">
        <SectionCard titulo="Productos con mayores ventas" subtitulo="Por importe vendido en pesos">
          <div className="h-72 p-4">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={top} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#eef1f6" />
                <XAxis type="number" tick={{ fontSize: 11, fill: '#94a3b8' }} />
                <YAxis type="category" dataKey="producto" width={140} tick={{ fontSize: 11, fill: '#64748b' }} />
                <Tooltip
                  cursor={{ fill: '#f1f3ff' }}
                  formatter={(
                    valor: unknown,
                    nombre: unknown,
                    entrada: { payload?: { cantidad?: string; unidad?: string } },
                  ) => [
                    `${dinero(valor)} · ${entrada.payload?.cantidad} ${entrada.payload?.unidad === 'granel' ? '' : entrada.payload?.unidad}`,
                    String(nombre),
                  ]}
                  contentStyle={{ borderRadius: 12, border: '1px solid #e8ecf3' }}
                />
                <Bar dataKey="monto" name="Ventas" fill="#10b981" radius={[0, 8, 8, 0]} maxBarSize={20} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard titulo="Últimas ventas" subtitulo="Importes originales antes de devoluciones">
          <DataTable data={ultimas} pageSize={5} emptyMessage="Aún no hay ventas registradas." />
        </SectionCard>
      </div>
      </>
      )}
    </>
  )
}

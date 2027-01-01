import { useState } from 'react'
import { fechaHoraLocal } from '../utils/fechas'
import { PinPersonal, PerfilesAcceso } from '../components/Acceso'
import { Link } from 'react-router-dom'
import client from '../api/client'
import { useAccion } from '../api/useAccion'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { TablaExportable } from '../components/ui/TablaExportable'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'

type Fila = Record<string, unknown>
type Asistencia = { actual: { id_asistencia: number; entrada: string } | null; filas: Fila[] }
type Avisos = { resumen: Record<string, number>; alertas: Fila[]; ultimo: string | null }
const destinos: Record<string, [string, string]> = {
  vencidos: ['Lotes vencidos', '/abasto'],
  proximos: ['Lotes por vencer en 30 días', '/abasto'],
  cobros: ['Cobros por confirmar', '/ventas'],
  turnos: ['Turnos abiertos desde días anteriores', '/turnos'],
  sucursales: ['Lotes en sucursales vencidos o próximos a vencer', '/sucursales'],
  stock_bajo: ['Productos con existencia baja', '/inventario'],
  agotados: ['Productos agotados', '/inventario'],
  respaldo: ['Sin respaldo registrado en los últimos 7 días', '/respaldos'],
}

function Supervision() {
  const [antes, pagina] = useState<number | null>(null)
  const eventos = useApi<{ filas: Fila[]; antes: number | null }>('/api/control/bitacora' + (antes ? '?antes=' + antes : ''))
  const avisos = useApi<Avisos>('/api/control/avisos')
  const pendientes = Object.entries(avisos.data?.resumen ?? {}).filter(([clave, n]) => destinos[clave] && n > 0)
  return <>
    <SectionCard titulo="Centro de avisos" acciones={<button className="btn btn-ghost" onClick={avisos.reload}>Actualizar avisos</button>}>
      {avisos.error ? <ErrorState mensaje={avisos.error} onRetry={avisos.reload} /> :
        avisos.loading ? <LoadingState mensaje="Revisando tienda…" /> :
        <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3">
          {pendientes.length === 0 && <p className="text-sm">Sin avisos pendientes.</p>}
          {pendientes.map(([clave, n]) => <Link key={clave} to={destinos[clave][1]}
            className="flex items-center justify-between gap-3 rounded-xl bg-brand-50 p-4 text-sm font-semibold hover:underline">
            {destinos[clave][0]} <strong className="text-lg">{clave === 'respaldo' ? '→' : n}</strong>
          </Link>)}
        </div>}
    </SectionCard>
    {avisos.data && <SectionCard titulo="Operaciones para revisar · últimos 7 días"
      subtitulo="Por empleado, desde tres cancelaciones o devoluciones de tres ventas distintas, descuentos autorizados del 20 % o más y cierres con diferencias.">
      <TablaExportable filas={avisos.data.alertas} nombre="alertas" />
    </SectionCard>}
    <SectionCard titulo="Bitácora de accesos y operaciones" subtitulo="Hasta 200 eventos por consulta · hora de Ciudad de México"
      acciones={<div className="flex gap-2">
        <button className="btn btn-ghost" onClick={() => antes ? pagina(null) : eventos.reload()}>Más recientes</button>
        <button className="btn btn-ghost" disabled={!eventos.data?.antes || eventos.loading}
          onClick={() => pagina(eventos.data!.antes)}>Anteriores</button>
      </div>}>
      {eventos.error ? <ErrorState mensaje={eventos.error} onRetry={eventos.reload} /> :
        eventos.loading ? <LoadingState mensaje="Consultando bitácora…" /> :
          <TablaExportable key={antes} filas={eventos.data?.filas ?? []} nombre="bitacora" />}
    </SectionCard>
  </>
}

export function ControlPage() {
  const { user, bdConectada } = useAuth()
  const asistencia = useApi<Asistencia>('/api/control/asistencia')
  const { ocupado, ejecutar, error, avisar, mensaje } = useAccion()
  const actual = asistencia.data?.actual
  const dueno = user?.rol === 'DUENO'
  function marcar() {
    void ejecutar(async () => {
      try {
        await client.post('/api/control/asistencia', { jornada: actual?.id_asistencia ?? null })
        avisar(actual ? 'Salida registrada.' : 'Entrada registrada.')
      } finally {
        asistencia.refresh()
      }
    })
  }
  return <div className="space-y-4">
    <SectionCard titulo="Mi jornada" subtitulo="El registro de asistencia es independiente del turno de caja.">
      <div className="flex flex-wrap items-center gap-3 p-4 text-sm">
        {asistencia.error ? <ErrorState mensaje={asistencia.error} onRetry={asistencia.reload} /> :
          asistencia.loading ? <LoadingState mensaje="Consultando asistencia…" /> : <>
            <button className="btn btn-primary" disabled={ocupado || bdConectada === false || !asistencia.data} onClick={marcar}>
              {actual ? 'Registrar salida' : 'Registrar entrada'}
            </button>
            {actual && <span>Entrada · {fechaHoraLocal(actual.entrada)}</span>}
          </>}
        {error && <span role="alert" className="text-rose-700">{error}</span>}
        {mensaje && <span role="status">{mensaje}</span>}
      </div>
    </SectionCard>
    <SectionCard titulo={dueno ? 'Asistencia del personal' : 'Mis registros'}
      subtitulo="Últimos 30 días y jornadas abiertas · duración en minutos al consultar"
      acciones={<button className="btn btn-ghost" onClick={asistencia.reload}>Actualizar</button>}>
      {asistencia.data && <TablaExportable filas={asistencia.data.filas} nombre="asistencia" />}
    </SectionCard>
    <PinPersonal />
    {dueno && <><Supervision /><PerfilesAcceso /></>}
  </div>
}

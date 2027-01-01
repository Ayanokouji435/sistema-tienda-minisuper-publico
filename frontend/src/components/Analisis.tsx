import { useState } from 'react'
import client from '../api/client'
import { descargarArchivo } from '../api/descargas'
import { useAccion } from '../api/useAccion'
import { useApi } from '../api/useApi'
import { dinero } from '../utils/csv'
import { SectionCard } from './ui/SectionCard'
import { TablaExportable } from './ui/TablaExportable'
import { ErrorState, LoadingState } from './ui/Status'

type Fila = Record<string, unknown>
type Datos = {
  meta: number
  vendido: number
  mes: string
  programas: { frecuencia: string; activo: boolean; inicio: string | null; fin: string | null }[]
  margenes: (Fila & { grupo: string })[]
  horas: Fila[]
  pares: Fila[]
  periodos: Fila[]
  proyeccion: Fila[]
  proyeccion_30: Fila[]
}
const vistas = {
  productos: 'Utilidad bruta por producto', categorias: 'Utilidad por categoría',
  proveedores: 'Utilidad por proveedor principal', horas: 'Días y horas de mayor actividad',
  pares: 'Productos comprados juntos', meses: 'Comparativo mensual', anios: 'Comparativo anual',
  proyeccion: 'Pronóstico de siete días', proyeccion_30: 'Pronóstico de 30 días',
}

export function Analisis({ desde, hasta }: { desde: string; hasta: string }) {
  const [vista, elegir] = useState<keyof typeof vistas>('productos')
  const { data, error, loading, reload } = useApi<Datos>('/api/analisis?desde=' + desde + '&hasta=' + hasta)
  const accion = useAccion()
  if (error) return <ErrorState mensaje={error} onRetry={reload} />
  if (!data || loading) return <LoadingState mensaje="Calculando indicadores…" />
  const filas = vista === 'anios' || vista === 'meses' ?
    data.periodos.filter(f => (vista === 'anios') === (f.mes === null))
      .map(f => ({ periodo: f.mes ? f.anio + '-' + String(f.mes).padStart(2, '0') : f.anio, ventas: f.ventas, tickets: f.tickets })) :
    vista === 'horas' || vista === 'pares' || vista === 'proyeccion' || vista === 'proyeccion_30' ? data[vista] :
      data.margenes.filter(f => f.grupo === vista).map(({ grupo, ...resto }) => resto)
  const porcentaje = data.meta ? Math.round(data.vendido * 1000 / data.meta) / 10 : 0
  const ayuda = vista === 'proyeccion' || vista === 'proyeccion_30' ? 'Desde hoy. Promedio por día de la semana en las cuatro semanas completas previas. Los días sin ventas cuentan como cero.' :
    vista === 'horas' ? 'Ordenado por número de tickets. Las devoluciones reducen las ventas netas en la hora en que se registran.' :
    vista === 'pares' ? 'Hasta 100 combinaciones por número de tickets. Se excluyen las partidas devueltas en su totalidad.' :
    vista === 'anios' || vista === 'meses' ? 'Solo se incluyen días del periodo seleccionado con movimientos. Amplía las fechas para comparar varios años.' :
    'La utilidad bruta descuenta el costo de venta. La última columna resta también las mermas del periodo. Las devoluciones recuperan el costo solo si se repone el producto. Categorías y proveedores actuales.'
  function guardar(ruta: string, datos: object) {
    void accion.ejecutar(async () => {
      try {
        await client.post('/api/analisis/' + ruta, datos, { timeout: 120000 })
        accion.avisar('Configuración guardada.')
      } finally {
        reload()
      }
    })
  }
  return <>
    <SectionCard titulo={vistas[vista]} subtitulo={ayuda} acciones={
      <select className="input" aria-label="Indicador" value={vista} onChange={e => elegir(e.target.value as keyof typeof vistas)}>
        {Object.entries(vistas).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>}>
      <TablaExportable key={vista} filas={filas} nombre={vista + '-' + desde + '-' + hasta} />
    </SectionCard>
    <div className="grid gap-4 lg:grid-cols-2">
      <SectionCard titulo={'Meta de ventas · ' + data.mes.slice(0, 7)} subtitulo="Mes actual, independiente del periodo consultado">
        <div className="space-y-3 p-4">
          <strong>{dinero(data.vendido)} {data.meta ? 'de ' + dinero(data.meta) + ' · ' + porcentaje + ' %' : '· Sin meta'}</strong>
          {data.meta > 0 && <progress aria-label="Cumplimiento de meta" value={Math.max(0, Math.min(100, porcentaje))}
            max={100} className="block w-full accent-emerald-600" />}
          <form className="flex flex-wrap items-end gap-3" onSubmit={e => {
            e.preventDefault()
            guardar('meta', { importe: new FormData(e.currentTarget).get('meta') })
          }}>
            <label><span className="label">Meta en pesos · cero para quitar</span>
              <input className="input" type="number" name="meta" min="0" step="0.01" required defaultValue={data.meta} />
            </label>
            <button className="btn btn-ghost" disabled={accion.ocupado}>Guardar meta</button>
          </form>
        </div>
      </SectionCard>
      <SectionCard titulo="Reportes automáticos" subtitulo="Se conserva el PDF del último periodo cerrado de cada frecuencia. Se actualiza al abrir el sistema y cada 15 minutos mientras esté activo."
        acciones={<button className="btn btn-ghost" onClick={reload}>Actualizar</button>}>
        <div className="space-y-2 p-4 text-sm">
          {data.programas.map(p => <div className="flex items-center justify-between gap-3" key={p.frecuencia}>
            <label className="capitalize"><input type="checkbox" disabled={accion.ocupado} checked={p.activo}
              onChange={e => guardar('programar', { frecuencia: p.frecuencia, activo: e.target.checked })} /> {p.frecuencia.toLowerCase()}</label>
            {p.fin && <button className="btn btn-ghost" disabled={accion.ocupado}
              onClick={() => void accion.ejecutar(() => descargarArchivo('/api/analisis/descarga/' + p.frecuencia,
                'Reporte-' + p.frecuencia + '-' + p.fin + '.pdf'))}>PDF · {p.inicio} al {p.fin}</button>}
          </div>)}
        </div>
      </SectionCard>
    </div>
    {accion.error && <p role="alert" className="text-rose-700">{accion.error}</p>}
    {accion.mensaje && <p role="status">{accion.mensaje}</p>}
  </>
}

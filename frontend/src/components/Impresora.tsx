import client from '../api/client'
import { useApi } from '../api/useApi'
import { useAccion } from '../api/useAccion'
import { SectionCard } from './ui/SectionCard'
import { ErrorState, LoadingState } from './ui/Status'

type Configuracion = {
  papel_alto_min_mm: number
  papel_alto_max_mm: number
  papel_bottom_feed_mm: number
  copias: number
  entorno: string
  efectiva: string | null; configurada: string; impresoras_disponibles: string[]; papel_ancho_mm: number }

export function Impresora() {
  const ruta = '/api/impresion/impresora'
  const { data, error: consulta, reload } = useApi<Configuracion>(ruta)
  const { ocupado, ejecutar, error, mensaje, avisar } = useAccion()
  return <SectionCard titulo="Impresora de tickets" acciones={<button className="btn btn-ghost" onClick={reload}>Buscar impresoras</button>}>
    {consulta ? <ErrorState mensaje={consulta} onRetry={reload} /> : !data ? <LoadingState mensaje="Consultando Windows…" /> :
      <form className="flex flex-wrap items-end gap-3 p-4 text-sm" onSubmit={e => {
        e.preventDefault()
        const nombre = new FormData(e.currentTarget).get('nombre')
        void ejecutar(async () => {
          await client.post(ruta, { nombre })
          avisar('Impresora guardada.')
          reload()
        })
      }}>
        <label className="grow">Impresora térmica · papel de {data.papel_ancho_mm} mm
          <select aria-label="Impresora de tickets" key={data.configurada} className="input" name="nombre" defaultValue={data.configurada}>
            <option value="">Selección automática</option>
            {data.configurada && !data.impresoras_disponibles.includes(data.configurada) &&
              <option value={data.configurada} disabled>{data.configurada} · desconectada</option>}
            {data.impresoras_disponibles.map(nombre => <option key={nombre}>{nombre}</option>)}
          </select>
        </label>
        <button className="btn btn-primary" disabled={ocupado}>Guardar impresora</button>
        <p className="w-full">Impresora en uso · {data.efectiva || 'Sin impresora disponible'}</p>
        <p className="w-full text-xs">Alto dinámico de {data.papel_alto_min_mm} a {data.papel_alto_max_mm} mm · Avance de {data.papel_bottom_feed_mm} mm · Copias {data.copias}</p>
        {data.entorno && <p>La configuración externa de Windows tiene prioridad · {data.entorno}</p>}
        {error && <p role="alert" className="text-rose-700">{error}</p>}
        {mensaje && <p role="status">{mensaje}</p>}
      </form>}
  </SectionCard>
}

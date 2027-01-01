import { useState, type FormEvent } from 'react'
import client, { objectsToTable } from '../api/client'
import { useApi } from '../api/useApi'
import { useAccion } from '../api/useAccion'
import { fechaHoraLocal } from '../utils/fechas'
import { dinero } from '../utils/csv'
import { ConfirmDialog } from './ui/ConfirmDialog'
import { SectionCard } from './ui/SectionCard'
import { DataTable } from './ui/DataTable'

type Remota = {
  sede: string; dia: string; ventas: string; generado: string
  productos: { producto: string; codigo: string | null; unidad: string; cantidad: number }[]
}
type Datos = { activo: false } | { activo: true; actualizado: string; red: { local: string; sedes: Remota[] } }
const ruta = '/api/sucursales/red'

export function RedSucursales() {
  const { data, error, reload } = useApi<Datos>(ruta)
  const [sede, elegir] = useState('')
  const [filtro, buscar] = useState('')
  const [salir, confirmar] = useState(false)
  const accion = useAccion()
  const sedes = data?.activo ? data.red.sedes : []
  const actual = sedes.find(s => s.sede === sede) ?? sedes[0]
  const filas = actual?.productos.filter(p => [p.codigo, p.producto].join(' ').toLowerCase().includes(filtro.toLowerCase().trim())) ?? []
  function conectar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = e.currentTarget
    void accion.ejecutar(async () => {
      await client.put(ruta, Object.fromEntries(new FormData(form)))
      form.reset()
      reload()
    })
  }
  return <SectionCard titulo="Red de tiendas independientes"
    subtitulo="Cada caja mantiene sus propias existencias. La red comparte cifras de venta diaria y stock cada cinco minutos.">
    <div className="space-y-3 p-4 text-sm">
      {error && <button className="btn btn-ghost" onClick={reload}>{error} · Reintentar</button>}
      {data?.activo === false && <details>
        <summary className="cursor-pointer font-semibold">Conectar al servidor de sucursales</summary>
        <form className="mt-3 grid gap-3" onSubmit={conectar}>
          <label>URL HTTPS de la red<input className="input" type="url" required name="url" maxLength={300} /></label>
          <label>Token exclusivo de esta sucursal<input required className="input" name="token" type="password" autoComplete="new-password" minLength={32} maxLength={400} /></label>
          <label><input type="checkbox" required /> Autorizo compartir productos, códigos, existencias y ventas netas del día con las tiendas de esta red.</label>
          <button disabled={accion.ocupado} className="btn btn-primary">Conectar y sincronizar</button>
        </form>
      </details>}
      {data?.activo && <>
        <div className="flex flex-wrap items-center gap-2">
          <strong>{data.red.local} · Última conexión {fechaHoraLocal(data.actualizado)}</strong>
          <button className="btn btn-primary" disabled={accion.ocupado} onClick={() => void accion.ejecutar(async () => {
            await client.post(ruta)
            reload()
          })}>Sincronizar ahora</button>
          <button className="btn btn-ghost" disabled={accion.ocupado} onClick={() => confirmar(true)}>Desconectar</button>
        </div>
        {actual ? <>
          <label>Sucursal remota<select className="input" value={actual.sede} onChange={e => elegir(e.target.value)}>
            {sedes.map(s => <option key={s.sede}>{s.sede}</option>)}
          </select></label>
          <p>Datos del {fechaHoraLocal(actual.generado)} · Ventas del {actual.dia} · {dinero(Number(actual.ventas))}</p>
          <input className="input" aria-label="Buscar en sucursal" placeholder="Nombre o código" value={filtro} onChange={e => buscar(e.target.value)} />
          {filas.length ? <DataTable data={objectsToTable(filas)} /> : <p>Sin coincidencias.</p>}
        </> : <p>Esperando la primera sincronización de otra tienda.</p>}
      </>}
      <p role="status">{accion.ocupado ? 'Conectando…' : accion.error}</p>
    </div>
    <ConfirmDialog abierto={salir} titulo="Desconectar sucursal"
      mensaje="Se eliminará la copia local y el acceso de este equipo. El administrador de la red debe retirar la sucursal del servidor para dejar de compartir sus últimos datos."
      onCancelar={() => confirmar(false)} onConfirmar={() => {
        confirmar(false)
        void accion.ejecutar(async () => { await client.delete(ruta); reload() })
      }} />
  </SectionCard>
}

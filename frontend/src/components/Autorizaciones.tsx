import { useState, type FormEvent } from 'react'
import client, { errorMessage, objectsToTable } from '../api/client'
import { useApi } from '../api/useApi'
import { SectionCard } from './ui/SectionCard'
import { DataTable } from './ui/DataTable'
import { ErrorState, LoadingState } from './ui/Status'

type Datos = {
  empleados: { id: number; nombre: string; usuario: string; actualizado: string | null }[]
  historial: Record<string, unknown>[]
}

export function Autorizaciones() {
  const consulta = useApi<Datos>('/api/autorizaciones')
  const [quitar, desactivar] = useState(false)
  const [ocupado, guardar] = useState(false)
  const [error, fallar] = useState('')
  const [mensaje, avisar] = useState('')

  async function enviar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (ocupado) return
    fallar('')
    avisar('')
    const form = e.currentTarget
    const f = new FormData(form)
    if (!quitar && f.get('pin') !== f.get('repetir')) return fallar('Los dos PIN deben coincidir.')
    guardar(true)
    form.reset()
    try {
      await client.post('/api/autorizaciones/pin', {
        empleado: Number(f.get('empleado')), password: f.get('password'), pin: f.get('pin'), quitar,
      })
      avisar(quitar ? 'PIN desactivado.' : 'PIN guardado.')
      consulta.reload()
      desactivar(false)
    } catch (e) { fallar(errorMessage(e)) } finally { guardar(false) }
  }

  if (consulta.error) return <ErrorState mensaje={consulta.error} onRetry={consulta.reload} />
  if (!consulta.data) return <LoadingState />
  return <SectionCard titulo="Autorizaciones de precio" subtitulo="Últimos 200 cambios de precio en ventas. Los precios se expresan por pieza o kilogramo.">
    <details className="p-4 text-sm">
      <summary className="cursor-pointer font-semibold">Configurar PIN de supervisor</summary>
      <p className="my-3">El supervisor debe escribir su PIN en la caja para autorizar el descuento. Cinco fallos bloquean su PIN durante 15 minutos.</p>
      <form onSubmit={enviar}>
        <fieldset className="grid gap-3 sm:grid-cols-2" disabled={ocupado}>
          <label><span className="label">Responsable</span>
            <select required className="input" name="empleado" defaultValue="">
              <option value="">Elegir responsable</option>
              {consulta.data.empleados.map(e => <option key={e.id} value={e.id}>{e.nombre} · {e.usuario} · {e.actualizado ? 'Con PIN' : 'Sin PIN'}</option>)}
            </select>
          </label>
          <label className="self-center"><input type="checkbox" checked={quitar} onChange={e => desactivar(e.target.checked)} /> Desactivar su PIN</label>
          {!quitar && <>
            <label><span className="label">PIN nuevo de 6 a 10 dígitos</span>
              <input className="input" name="pin" inputMode="numeric" pattern="[0-9]{6,10}" type="password" required autoComplete="new-password" /></label>
            <label><span className="label">Repetir PIN</span>
              <input className="input" name="repetir" inputMode="numeric" type="password" required autoComplete="new-password" /></label>
          </>}
          <label><span className="label">Contraseña actual del dueño</span>
            <input className="input" name="password" type="password" required autoComplete="off" /></label>
          <button className="btn btn-primary self-end">{quitar ? 'Desactivar PIN' : 'Guardar PIN'}</button>
        </fieldset>
      </form>
      {mensaje && <p role="status" className="mt-3">{mensaje}</p>}
      {error && <p role="alert" className="mt-3 text-rose-700">{error}</p>}
    </details>
    <DataTable data={objectsToTable(consulta.data.historial)} pageSize={6} />
  </SectionCard>
}

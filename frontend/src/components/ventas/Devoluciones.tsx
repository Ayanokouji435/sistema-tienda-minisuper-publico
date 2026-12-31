import { unidadCorta } from '../../utils/cantidades'
import { useState, type FormEvent } from 'react'
import client, { errorMessage } from '../../api/client'
import { useApi } from '../../api/useApi'
import { dinero } from '../../utils/csv'
import { fechaHoraLocal } from '../../utils/fechas'
import { ErrorState, LoadingState } from '../ui/Status'

interface Linea {
  id_detalle: number
  nombre: string
  unidad_medida: string
  disponible: number
}
interface Detalle {
  proveedor: 'CLIP' | 'MERCADO_PAGO' | null
  pendiente?: { operacion: string; externo: string | null; electronico: number; efectivo: number; turno: number | null; puede_aclarar: boolean }
  metodo: string
  estado: string
  revision: number
  partidas: Linea[]
  historial: {
    id_devolucion: number
    tipo: string
    fecha: string
    motivo: string
    responsable: string
    efectivo: number
    electronico: number
    credito: number
    referencia: string | null
  }[]
}
interface Cotizacion {
  operacion: string
  tipo: string
  revision: number
  partidas: { id_detalle: number; cantidad: number; reponer: boolean }[]
  efectivo: number
  electronico: number
  credito: number
  total: number
}
interface Caja {
  id_turno: number
  cajero: string
  cierre: string | null
  disponible: number
}

export function Devoluciones({ venta, actualizar }: { venta: number; actualizar: () => void }) {
  const ruta = '/api/ventas/' + venta + '/devoluciones'
  const detalle = useApi<Detalle>(ruta)
  const [tipo, elegir] = useState('')
  const [cotizacion, cotizar] = useState<Cotizacion | null>(null)
  const [error, fallar] = useState('')
  const [guardando, guardar] = useState(false)
  const [automatico, automatizar] = useState(false)
  const [aviso, avisar] = useState('')
  const turnos = useApi<Caja[]>(cotizacion?.efectivo ? '/api/turnos' : null)
  const datos = detalle.data
  const disponibles = datos?.partidas.filter(p => p.disponible > 0) ?? []
  const cancelar = tipo === 'CANCELACION'

  function iniciar(valor: string) {
    automatizar(false)
    elegir(valor)
    cotizar(null)
    fallar('')
    avisar('')
  }

  async function revisar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault()
    if (!datos || guardando) return
    const form = new FormData(evento.currentTarget)
    const partidas = disponibles.map(p => ({
      id_detalle: p.id_detalle,
      cantidad: cancelar ? p.disponible : Number(form.get('cantidad-' + p.id_detalle)),
      reponer: cancelar || form.has('reponer-' + p.id_detalle),
    })).filter(p => p.cantidad > 0)
    if (!partidas.length) return fallar('Indica la cantidad que se devuelve.')
    const solicitud = { tipo, partidas, revision: datos.revision }
    guardar(true)
    fallar('')
    try {
      const { data } = await client.post(ruta + '/cotizar', solicitud)
      cotizar({ ...solicitud, ...data, operacion: crypto.randomUUID() })
    } catch (e) {
      fallar(errorMessage(e))
    } finally {
      guardar(false)
    }
  }

  async function confirmar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault()
    if (!cotizacion || guardando) return
    const form = new FormData(evento.currentTarget)
    guardar(true)
    fallar('')
    try {
      const { total, ...datosRegistro } = cotizacion
      const { data } = await client.post(ruta + (automatico ? '/reembolsar' : ''), {
        ...datosRegistro, confirmado: form.has('confirmado'), motivo: form.get('motivo'),
        referencia: form.get('referencia') || '', id_turno: Number(form.get('turno')) || null,
        ...(automatico ? { password: form.get('password') } : {}),
      }, { timeout: 45000 })
      iniciar('')
      avisar('Operación #' + data.folio + ' registrada por ' + dinero(total) + '.')
      detalle.refresh()
      actualizar()
    } catch (e) {
      fallar(errorMessage(e) + ' Revisa el historial antes de repetir la operación.')
      if (automatico) {
        cotizar(null)
        elegir('')
        automatizar(false)
        actualizar()
      }
      detalle.reload()
      turnos.reload()
    } finally {
      guardar(false)
    }
  }

  async function resolver(evento: FormEvent<HTMLFormElement>, aclarar = false) {
    evento.preventDefault()
    if (!datos?.pendiente || guardando) return
    const form = new FormData(evento.currentTarget)
    guardar(true)
    fallar('')
    try {
      const { data } = await client.post(ruta + (aclarar ? '/aclarar' : '/verificar'), {
        operacion: datos.pendiente.operacion,
        ...(aclarar ? { password: form.get('password'), folio: form.get('folio'), sin_reembolso: form.has('sin_reembolso') }
          : { externo: form.get('externo') || '' }),
      })
      avisar(aclarar ? 'Aclaración registrada sin modificar la venta.' : 'Reembolso verificado y registrado con folio #' + data.folio + '.')
    } catch (e) {
      fallar(errorMessage(e))
    } finally {
      guardar(false)
      detalle.reload()
      actualizar()
    }
  }

  if (detalle.loading) return <LoadingState />
  if (detalle.error || !datos) return <ErrorState mensaje={detalle.error} onRetry={detalle.reload} />
  const proveedor = datos.proveedor === 'CLIP' ? 'Clip' : 'Mercado Pago'
  return (
    <div className="space-y-3 border-t border-slate-100 p-4 text-sm">
      {datos.historial.map(h => (
        <div key={h.id_devolucion} className="rounded-xl bg-slate-50 p-3">
          <strong>{h.tipo === 'CANCELACION' ? 'Cancelación' : 'Devolución'} #{h.id_devolucion} · {dinero(h.efectivo + h.electronico + h.credito)}</strong>
          {h.credito > 0 && <p>Ajuste de deuda {dinero(h.credito)} · Efectivo devuelto {dinero(h.efectivo)}</p>}
          <p>{fechaHoraLocal(h.fecha)} · {h.responsable}</p>
          <p className="break-words">{h.motivo} {h.referencia && '· Folio externo ' + h.referencia}</p>
        </div>
      ))}
      {aviso && <p role="status">{aviso}</p>}
      {error && <p role="alert" className="font-semibold text-rose-700">{error}</p>}
      {datos.pendiente && <div className="space-y-3 rounded-xl bg-amber-50 p-4 text-amber-900">
        <strong>Reembolso pendiente · {proveedor} · {dinero(datos.pendiente.electronico)}</strong>
        <p>La solicitud ya se guardó. Consulta el resultado sin volver a enviar dinero.</p>
        {datos.pendiente.turno && <p>Efectivo reservado en el turno #{datos.pendiente.turno} · {dinero(datos.pendiente.efectivo)}</p>}
        <form onSubmit={resolver}>
          {datos.pendiente.externo ? <p className="break-words">ID de reembolso · {datos.pendiente.externo}</p> :
            <label className="block">ID del reembolso en {proveedor}
              <input className="input" name="externo" required maxLength={56} autoComplete="off" />
            </label>}
          <button disabled={guardando} className="btn btn-primary mt-2">Verificar reembolso</button>
        </form>
        <button type="button" disabled={guardando} className="btn btn-ghost" onClick={detalle.reload}>Actualizar estado</button>
        {datos.pendiente.puede_aclarar ? <details>
          <summary className="cursor-pointer">El proveedor confirmó que no hubo reembolso</summary>
          <form className="mt-3 space-y-3" onSubmit={e => resolver(e, true)}>
            <label className="block">Folio de aclaración con el proveedor<input required name="folio" className="input" minLength={3} maxLength={64} /></label>
            <label className="block">Contraseña del dueño<input required name="password" className="input" type="password" autoComplete="current-password" /></label>
            <label className="block"><input type="checkbox" required name="sin_reembolso" /> Confirmé que no se procesó el reembolso y recuperé cualquier efectivo entregado.</label>
            <button className="btn btn-ghost" disabled={guardando}>Cerrar solicitud sin devolución</button>
          </form>
        </details> : <p>Si no hay reembolso, pide al proveedor un folio de aclaración. Podrás registrarlo transcurridos 30 minutos.</p>}
      </div>}
      {!datos.pendiente && datos.estado === 'CERRADA' && disponibles.length > 0 && !tipo && (
        <div className="flex flex-wrap gap-2">
          <button className="btn btn-ghost" onClick={() => iniciar('DEVOLUCION')}>Devolver artículos</button>
          {!datos.revision && <button className="btn btn-ghost" onClick={() => iniciar('CANCELACION')}>Cancelar venta</button>}
        </div>
      )}
      {tipo && !cotizacion && <form onSubmit={revisar}>
        <fieldset className="space-y-3" disabled={guardando}>
          <legend className="font-bold">{cancelar ? 'Cancelar toda la venta y reponer los productos' : 'Seleccionar artículos para devolución'}</legend>
          {!cancelar && <p className="mt-1">Marca Reponer solo si la mercancía puede volver a venderse.</p>}
          {disponibles.map(p => <div key={p.id_detalle} className="flex flex-wrap items-center gap-3">
            <label className="grow">{p.nombre} · {p.disponible} {unidadCorta(p.unidad_medida)}
              {!cancelar && <input type="number" className="input mt-1" min="0" max={p.disponible}
                step="1" name={'cantidad-' + p.id_detalle} placeholder="Cantidad a devolver" />}
            </label>
            {!cancelar && <label><input type="checkbox" name={'reponer-' + p.id_detalle} /> Reponer</label>}
          </div>)}
          <button className="btn btn-primary" type="submit">Calcular reembolso</button>
          <button type="button" className="btn btn-ghost" onClick={() => iniciar('')}>Volver</button>
        </fieldset>
      </form>}
      {cotizacion && <form onSubmit={confirmar}>
        <fieldset disabled={guardando || cotizacion.revision !== datos.revision} className="space-y-3">
          <legend className="font-bold">{cancelar ? 'Cancelación' : 'Devolución'} · {dinero(cotizacion.total)}</legend>
          {cotizacion.credito > 0 && <p>Se descontarán {dinero(cotizacion.credito)} del saldo pendiente del cliente.</p>}
          {cotizacion.efectivo > 0 && <>
            <label className="block"><span className="label">Turno que entrega {dinero(cotizacion.efectivo)} en efectivo</span>
              <select className="input" name="turno" required defaultValue="">
                <option value="">Selecciona un turno abierto</option>
                {turnos.data?.filter(t => !t.cierre).map(t => <option key={t.id_turno} value={t.id_turno}
                  disabled={t.disponible < cotizacion.efectivo}>
                  #{t.id_turno} · {t.cajero} · Disponible {dinero(t.disponible)}
                </option>)}
              </select>
            </label>
            {turnos.error && <ErrorState mensaje={turnos.error} onRetry={turnos.reload} />}
            <p>Si falta efectivo, revisa Turnos de caja antes de entregar dinero.</p>
          </>}
          {cotizacion.electronico > 0 && <>
            {datos.proveedor && <label className="block"><span className="label">Cómo devolver {dinero(cotizacion.electronico)}</span>
              <select className="input" value={automatico ? 'proveedor' : 'manual'} onChange={e => automatizar(e.target.value === 'proveedor')}>
                <option value="manual">Registrar un reembolso ya realizado</option>
                <option value="proveedor">Solicitar a {proveedor} desde la caja</option>
              </select>
            </label>}
            {automatico ? <>
              <p className="rounded-xl bg-amber-50 p-3 text-amber-900">Se solicitará a {proveedor} devolver {dinero(cotizacion.electronico)} al pago original. Si ya lo tramitaste fuera de la caja, elige el registro manual.</p>
              <label className="block">Contraseña del dueño<input className="input" name="password" type="password" required autoComplete="current-password" /></label>
            </> : <><p className="rounded-xl bg-amber-50 p-3 text-amber-900">
              Tramita {dinero(cotizacion.electronico)} con el banco o proveedor de {datos.metodo.toLowerCase()}.
              Registra aquí el folio una vez confirmado.
            </p>
            <label className="block"><span className="label">Folio del reembolso externo</span>
              <input className="input" name="referencia" required minLength={3} maxLength={64} />
            </label></>}
          </>}
          <label className="block"><span className="label">Motivo</span>
            <input className="input" name="motivo" required minLength={3} maxLength={200} />
          </label>
          <label className="block"><input key={String(automatico)} type="checkbox" required name="confirmado" /> {automatico
            ? 'Verifiqué los artículos y el efectivo entregado. Autorizo el reembolso electrónico por única vez.'
            : 'Verifiqué los artículos, el ajuste de saldo y cualquier reembolso entregado.'}</label>
          <button className="btn btn-primary" type="submit">{automatico
            ? 'Solicitar reembolso de ' + dinero(cotizacion.electronico) : 'Registrar ' + (cancelar ? 'cancelación' : 'devolución')}</button>
        </fieldset>
        <button disabled={guardando} type="button" className="btn btn-ghost" onClick={() => iniciar('')}>Volver</button>
      </form>}
    </div>
  )
}

import { useState, type FormEvent } from 'react'
import client from '../api/client'
import { useAccion } from '../api/useAccion'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { SectionCard } from '../components/ui/SectionCard'
import { dinero } from '../utils/csv'

type Registro = {
  operacion: string; folio: string; concepto: string; referencia: string; fecha: string
  importe: number; estado: string; autorizacion: string | null
}
type Datos = { servicios: string; facturas: { modo: string; serie?: string; cp?: string }; filas: Registro[] }
type Producto = { sku: string; nombre: string; importe: number }
const ruta = '/api/servicios'

function Cuenta({ canal, modo, recargar }: { canal: string; modo: string; recargar: () => void }) {
  const facturacion = canal === 'FACTURAMA'
  const [seleccion, elegir] = useState(modo)
  const accion = useAccion()
  function guardar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault()
    const formulario = evento.currentTarget
    const campos = Object.fromEntries(new FormData(formulario))
    void accion.ejecutar(async () => {
      await client.put(ruta + '/cuenta', { ...campos, canal, modo: seleccion })
      formulario.reset()
      accion.avisar('Configuración guardada.')
      recargar()
    })
  }
  return <details className="rounded-xl border border-slate-200 p-4">
    <summary className="cursor-pointer font-semibold">{facturacion ? 'Facturama · CFDI' : 'Alistae · Recargas y servicios'} · {modo}</summary>
    <form onSubmit={guardar} autoComplete="off" className="mt-3 grid gap-3">
      <p>{facturacion ? 'Necesitas una cuenta de API Web con el emisor y sus certificados configurados. Usa una serie exclusiva para esta tienda. El folio será el número de venta.' :
        'Usa los accesos de tu contrato con Alistae. Al activar producción se operará con saldo real.'}</p>
      <label>Ambiente<select className="input" value={seleccion} onChange={e => elegir(e.target.value)}>
        <option value="APAGADO">Desactivado · eliminar accesos</option>
        {facturacion && <option value="PRUEBAS">Pruebas sin valor fiscal</option>}
        <option value="PRODUCCION">Producción</option>
      </select></label>
      {seleccion !== 'APAGADO' && <>
        <label>Usuario del proveedor<input required name="usuario" className="input" maxLength={facturacion ? 100 : 20} /></label>
        <label>{facturacion ? 'Contraseña de API' : 'Clave MD5 del proveedor (32 caracteres)'}
          <input required className="input" name="secreto" type="password" autoComplete="new-password" /></label>
        {facturacion ? <div className="grid grid-cols-2 gap-2">
          <label>CP de expedición<input required className="input" name="cp" pattern="[0-9]{5}" /></label>
          <label>Serie<input required name="serie" className="input" pattern="[A-Z]{1,10}" placeholder="MS" /></label>
        </div> : <label>SharedKey<input required className="input" name="prefijo" type="password" maxLength={14} /></label>}
        {seleccion === 'PRODUCCION' && <label><input required type="checkbox" /> Autorizo operaciones reales con esta cuenta</label>}
      </>}
      <button className="btn btn-primary" disabled={accion.ocupado}>Guardar configuración</button>
      <span role="status">{accion.error || accion.mensaje}</span>
    </form>
  </details>
}

export function ServiciosPage() {
  const dueno = useAuth().user?.rol === 'DUENO'
  const { data, error, reload } = useApi<Datos>(ruta)
  const activo = data?.servicios === 'PRODUCCION'
  const [productos, cargar] = useState<Producto[]>([])
  const [sku, elegir] = useState('')
  const [pendiente, confirmar] = useState<{ texto: string; url: string; datos: object } | null>(null)
  const accion = useAccion()
  const producto = productos.find(p => p.sku === sku)
  function procesar(url: string, datos: object) {
    confirmar(null)
    void accion.ejecutar(async () => {
      try {
        const r = await client.post(ruta + url, datos, { timeout: 190000 })
        accion.avisar(r.data.estado === 'PENDIENTE' ? 'Pendiente de confirmación. Consulta el folio antes de continuar.' :
          r.data.estado === 'APROBADO' ? 'Aprobado. El efectivo quedó registrado en caja.' : 'Rechazado. Devuelve el efectivo al cliente.')
        elegir('')
      } finally {
        reload()
      }
    }, ' Verifica el historial antes de volver a cobrar.')
  }
  function preparar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!producto) return
    const form = new FormData(e.currentTarget)
    const importe = producto.importe || Number(form.get('importe'))
    const referencia = String(form.get('referencia'))
    if (referencia !== form.get('repetir')) {
      accion.fallar('Las referencias no coinciden.')
      return
    }
    confirmar({ texto: producto.nombre + ' · ' + referencia + ' · ' + dinero(importe) + ' en efectivo. Verifica los datos con el cliente antes de enviar.',
      url: '', datos: { sku, importe, referencia, operacion: crypto.randomUUID() } })
  }
  return <div className="space-y-4 text-sm">
    <SectionCard titulo="Recargas y pago de servicios" subtitulo="Cobro en efectivo con turno abierto" acciones={
      <button className="btn btn-ghost" onClick={reload}>Actualizar historial</button>}>
      <div className="space-y-3 p-4">
        {error && <p role="alert">{error}</p>}
        {data && !activo && <p>Servicio desactivado. El dueño puede configurar Alistae en esta pantalla.</p>}
        {activo && <>
          <button className="btn btn-ghost" disabled={accion.ocupado} onClick={() => void accion.ejecutar(async () => {
            const respuesta = await client.get<Producto[]>(ruta + '/catalogo', { timeout: 65000 })
            elegir('')
            cargar(respuesta.data)
            if (!respuesta.data.length) accion.avisar('El proveedor no devolvió productos disponibles.')
          })}>Cargar catálogo de Alistae</button>
          {productos.length > 0 && <form onSubmit={preparar} className="grid gap-3 sm:grid-cols-2">
            <label className="sm:col-span-2">Producto o servicio<select required className="input" value={sku} onChange={e => elegir(e.target.value)}>
              <option value="">Selecciona una opción</option>
              {productos.map(p => <option key={p.sku} value={p.sku}>{p.nombre} · {p.sku} · {p.importe ? dinero(p.importe) : 'Importe libre'}</option>)}
            </select></label>
            {producto && <>
              <label>Teléfono o referencia<input required className="input" name="referencia" maxLength={20} /></label>
              <label>Repite el teléfono o referencia<input required className="input" name="repetir" maxLength={20} /></label>
              {!producto.importe && <label>Importe<input required type="number" name="importe" min="0.01" step="0.01" className="input" /></label>}
              <button disabled={accion.ocupado} className="btn btn-primary">Revisar cobro</button>
            </>}
          </form>}
        </>}
        <p role="status">{accion.ocupado ? 'Consultando al proveedor…' : accion.error || accion.mensaje}</p>
      </div>
    </SectionCard>
    {data && <SectionCard titulo="Movimientos recientes" subtitulo="Las operaciones pendientes se muestran primero y requieren resolución antes de cerrar el turno.">
      {!data.filas.length && <p className="p-4">Sin operaciones.</p>}
      {data.filas.map(r => <div key={r.operacion} className="space-y-2 border-t border-slate-200 p-4">
        <strong>{r.estado} · {dinero(r.importe)} · {r.concepto}</strong>
        <p>{r.fecha.replace('T', ' ')} · {r.referencia} · Folio {r.folio} {r.autorizacion && '· Comprobante ' + r.autorizacion}</p>
        {r.estado === 'PENDIENTE' && <>
          <button className="btn btn-primary" disabled={accion.ocupado} onClick={() => procesar('/' + r.operacion + '/consultar', {})}>Consultar estado</button>
          {dueno && <details><summary className="cursor-pointer">Conciliar con comprobante del proveedor</summary>
            <form className="mt-2 flex flex-wrap gap-2" onSubmit={e => {
              e.preventDefault()
              const datos = Object.fromEntries(new FormData(e.currentTarget))
              confirmar({ texto: 'Confirmar el folio ' + r.folio + ' como ' + datos.estado + ' según el comprobante ' + datos.comprobante + '. La aprobación registra ' + dinero(r.importe) + ' en caja.',
                url: '/' + r.operacion + '/conciliar', datos })
            }}>
              <select required name="estado" className="input" aria-label="Resultado confirmado">
                <option value="">Resultado confirmado</option><option>APROBADO</option><option>RECHAZADO</option>
              </select>
              <input required name="comprobante" minLength={5} maxLength={100} className="input" placeholder="Folio de aclaración" aria-label="Folio de aclaración" />
              <button disabled={accion.ocupado} className="btn btn-ghost">Conciliar</button>
            </form>
          </details>}
        </>}
      </div>)}
    </SectionCard>}
    {dueno && data && <SectionCard titulo="Proveedores" subtitulo="Accesos cifrados en este equipo. Cada tienda usa su propia configuración.">
      <div className="grid items-start gap-3 p-4 lg:grid-cols-2">
        <Cuenta canal="ALISTAE" modo={data.servicios} recargar={reload} />
        <Cuenta canal="FACTURAMA" modo={data.facturas.modo} recargar={reload} />
      </div>
    </SectionCard>}
    <ConfirmDialog abierto={!!pendiente} titulo="Confirmar operación" mensaje={pendiente?.texto ?? ''}
      onCancelar={() => confirmar(null)} onConfirmar={() => pendiente && procesar(pendiente.url, pendiente.datos)} />
  </div>
}

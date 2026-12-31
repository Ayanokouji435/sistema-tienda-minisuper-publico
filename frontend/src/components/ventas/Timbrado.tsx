import { useState, type FormEvent } from 'react'
import client from '../../api/client'
import { descargarArchivo } from '../../api/descargas'
import { useAccion } from '../../api/useAccion'
import { useApi } from '../../api/useApi'
import { dinero } from '../../utils/csv'

type Emision = {
  modo: string; serie: string; cp: string; pendiente: string | null; finalizado: boolean
  partidas: { id: number; nombre: string; total: number }[]
}

export function Timbrado({ venta, metodo, recargar }: { venta: number; metodo: string; recargar: () => void }) {
  const ruta = '/api/ventas/' + venta + '/timbrado'
  const [abrir, mostrar] = useState(false)
  const { data, reload, error } = useApi<Emision>(abrir ? ruta : null)
  const accion = useAccion()
  const pruebas = data?.modo === 'PRUEBAS'
  function enviar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!data) return
    const form = new FormData(e.currentTarget)
    const datos = data.pendiente ? null : {
      ambiente: data.modo, confirmado: true, forma: form.get('forma'),
      rfc: String(form.get('rfc')).toUpperCase(), nombre: form.get('nombre'), cp: form.get('cp'),
      regimen: form.get('regimen'), uso: String(form.get('uso')).toUpperCase(),
      conceptos: data.partidas.map(p => ({ id: p.id, clave: form.get('clave' + p.id), iva: form.get('iva' + p.id) })),
    }
    void accion.ejecutar(async () => {
      try {
        await client.post(ruta + '/' + data.modo, datos, { timeout: 135000 })
        accion.avisar(pruebas ? 'Comprobante de prueba disponible.' : 'Factura vinculada.')
        recargar()
      } finally {
        reload()
      }
    })
  }
  return <details className="rounded-lg border border-slate-200 p-3" onToggle={e => mostrar(e.currentTarget.open)}>
    <summary className="cursor-pointer font-semibold">Emitir con Facturama</summary>
    {data && (data.modo === 'APAGADO' ? <p>Configura Facturama en Servicios y CFDI.</p> :
      data.finalizado ? (pruebas ? <button className="btn btn-ghost" disabled={accion.ocupado} onClick={() =>
        void accion.ejecutar(() => descargarArchivo(ruta + '/prueba', 'Prueba-' + venta + '.xml'))}>Descargar XML de prueba sin valor fiscal</button> :
        <p>Ya se emitió una factura para esta venta. Consulta el historial.</p>) :
      <form key={data.modo} className="mt-3 space-y-3" onSubmit={enviar}>
        <p className="font-semibold">{pruebas ? 'Pruebas sin valor fiscal' : 'Producción · factura real'} · {data.serie}{venta} · CP {data.cp}</p>
        {data.pendiente ? <p>Emisión pendiente para {data.pendiente}. Retoma la misma solicitud para recuperar el XML.</p> : <>
          <div className="grid gap-2 sm:grid-cols-2">
            <label>RFC<input required className="input uppercase" name="rfc" minLength={12} maxLength={13} /></label>
            <label>Nombre o razón social<input required className="input" name="nombre" /></label>
            <label>Régimen fiscal<input required className="input" pattern="[0-9]{3}" name="regimen" /></label>
            <label>Código postal fiscal<input required className="input" pattern="[0-9]{5}" name="cp" /></label>
            <label>Uso del CFDI<input required className="input uppercase" name="uso" placeholder="G03" /></label>
            <label>Forma de pago<select required name="forma" className="input">
              {metodo === 'EFECTIVO' ? <option value="01">Efectivo</option> :
                metodo === 'TRANSFERENCIA' ? <option value="03">Transferencia</option> :
                <><option value="">Selecciona el tipo de tarjeta</option><option value="04">Crédito</option><option value="28">Débito</option></>}
            </select></label>
          </div>
          {data.partidas.map(p => <fieldset key={p.id} className="grid gap-2 sm:grid-cols-2">
            <legend className="font-semibold">{p.nombre} · {dinero(p.total)}</legend>
            <label>Clave SAT del producto<input required name={'clave' + p.id} pattern="[0-9]{8}" className="input" /></label>
            <label>IVA incluido<select required className="input" name={'iva' + p.id}>
              <option value="">Selecciona</option>
              {['16', '8', '0'].map(t => <option key={t} value={t}>{t} %</option>)}
              <option value="NO">No objeto</option>
            </select></label>
          </fieldset>)}
          <p>Pago en una sola exhibición. Para conceptos con otros impuestos, usa el vínculo de XML.</p>
        </>}
        <label className="block"><input type="checkbox" required /> Confirmo el envío a Facturama en {pruebas ? 'pruebas' : 'producción'}</label>
        <button disabled={accion.ocupado} className="btn btn-primary">{data.pendiente ? 'Retomar emisión' : pruebas ? 'Emitir prueba' : 'Timbrar factura'}</button>
      </form>)}
    <p role="status">{accion.ocupado ? 'Consultando a Facturama…' : error || accion.error || accion.mensaje}</p>
  </details>
}

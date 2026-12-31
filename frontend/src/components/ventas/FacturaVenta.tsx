import { Timbrado } from './Timbrado'
import { useAccion } from '../../api/useAccion'
import { descargarArchivo } from '../../api/descargas'
import { useState, type FormEvent } from 'react'
import client from '../../api/client'
import { useApi } from '../../api/useApi'
import { dinero } from '../../utils/csv'
import { fechaHoraLocal } from '../../utils/fechas'

interface Documento {
  folio: string
  emisor: string
  receptor: string
}
interface Revision extends Documento {
  nombre_emisor: string
  nombre_receptor: string
  total: number
  fecha: string
  huella: string
  revision: number
}
interface Registro extends Documento {
  id: number
  registrado: string
  motivo: string | null
}
interface Datos {
  fecha: string
  total: number
  metodo: string
  efectivo_mixto: number
  aviso: string
  historial: Registro[]
}

export function FacturaVenta({ venta }: { venta: number }) {
  const ruta = '/api/ventas/' + venta + '/cfdi'
  const { data, error, reload, loading } = useApi<Datos>(ruta)
  const { ocupado, error: fallo, mensaje: aviso, avisar, fallar, ejecutar } = useAccion()
  const [vista, mostrar] = useState<{ datos: Revision; archivo: File } | null>(null)
  const activo = data?.historial.find(f => !f.motivo)

  function revisar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const archivo = form.get('archivo')
    if (!(archivo instanceof File)) return
    void ejecutar(async () => {
      if (archivo.size > 2_000_000) throw new Error('El XML supera 2 MB.')
      const res = await client.post<Revision>(ruta + '/revisar', form)
      mostrar({ datos: res.data, archivo })
    })
  }

  function vincular(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!vista) return
    const form = new FormData(e.currentTarget)
    form.set('archivo', vista.archivo)
    form.set('huella', vista.datos.huella)
    form.set('revision', String(vista.datos.revision))
    void ejecutar(async () => {
      await client.post(ruta, form)
      mostrar(null)
      avisar('XML vinculado a la venta.')
      reload()
    })
  }

  return <section className="no-print my-4 space-y-2 text-sm">
    {activo && <p className="rounded-lg bg-amber-50 p-3 text-amber-900">
      Venta con CFDI vinculado. Si registras una devolución o cancelación, revisa también la factura en el SAT.
    </p>}
    {error && <p role="alert">{error} <button className="btn btn-ghost" onClick={reload}>Reintentar consulta de CFDI</button></p>}
    <details className="rounded-xl border border-slate-200 p-4">
      <summary className="cursor-pointer font-semibold">Factura electrónica · CFDI 4.0</summary>
      {loading && <p role="status">Consultando comprobantes…</p>}
      {data && <div className="mt-3 space-y-3">
        <p>Venta #{venta} · {fechaHoraLocal(data.fecha)} · <strong>{dinero(data.total)} MXN</strong></p>
        <p>{data.efectivo_mixto > 0 && <>Efectivo {dinero(data.efectivo_mixto)} · </>}
          {data.metodo} {dinero(data.total - data.efectivo_mixto)}</p>
        {data.aviso && <p role="status" className="rounded-lg bg-amber-50 p-3 text-amber-900">{data.aviso}</p>}
        {!activo && !data.aviso && !data.efectivo_mixto && ['EFECTIVO', 'TRANSFERENCIA', 'TARJETA'].includes(data.metodo) &&
          <Timbrado venta={venta} metodo={data.metodo} recargar={reload} />}
        {!activo && !data.aviso && <p>Revisa los artículos y descuentos del ticket. Para facturar reúne el RFC, nombre o razón social, régimen y código postal fiscal del cliente. Si ya la emitiste en el SAT o con otro proveedor, vincula el XML aquí.</p>}
        <div className="flex flex-wrap gap-2">
          {!activo && !data.aviso && <a className="btn btn-ghost" rel="noopener noreferrer" target="_blank"
            href="https://wwwmat.sat.gob.mx/aplicacion/75169/servicio-de-facturacion-cfdi-version-4.0-">Facturar en el SAT</a>}
          <a className="btn btn-ghost" rel="noopener noreferrer" target="_blank"
            href="https://verificacfdi.facturaelectronica.sat.gob.mx/default.aspx">Verificar en el SAT</a>
        </div>
        {!activo && !data.aviso && !vista && <form className="space-y-2" onSubmit={revisar}>
          <label className="block">XML timbrado de esta venta · máximo 2 MB
            <input type="file" name="archivo" required accept=".xml" className="input mt-1" disabled={ocupado} />
          </label>
          <button disabled={ocupado || loading} className="btn btn-primary">Revisar XML</button>
        </form>}
        {vista && !activo && !data.aviso && <form onSubmit={vincular} className="space-y-2 rounded-xl bg-slate-50 p-3">
          <p className="break-words">Folio fiscal · {vista.datos.folio}</p>
          <p className="break-words">Emisor · {vista.datos.emisor} · {vista.datos.nombre_emisor}</p>
          <p className="break-words">Receptor · {vista.datos.receptor} · {vista.datos.nombre_receptor}</p>
          <p className="break-words">Timbrado · {vista.datos.fecha} · {dinero(vista.datos.total)} MXN</p>
          <p>Se revisaron importes, unidades y cantidades. Confirma los productos y verifica la vigencia en el SAT.</p>
          <label className="block"><input type="checkbox" required name="confirmado" value="true" /> Comprobé la vigencia en el SAT, los RFC y los conceptos de esta venta.</label>
          <div className="flex flex-wrap gap-2">
            <button className="btn btn-primary" disabled={ocupado || loading}>Vincular XML</button>
            <button className="btn btn-ghost" type="button" disabled={ocupado} onClick={() => { mostrar(null); fallar('') }}>Cambiar archivo</button>
          </div>
        </form>}
        {data.historial.map(f => <article key={f.id} className="space-y-2 rounded-xl bg-slate-50 p-3">
          <p className="break-words font-semibold">{f.motivo ? 'Desvinculado' : 'Vinculado'} · {f.folio}</p>
          <p>Emisor {f.emisor} · Receptor {f.receptor}</p>
          <p>Archivado el {fechaHoraLocal(f.registrado)}</p>
          <button className="btn btn-ghost" disabled={ocupado} onClick={() => ejecutar(async () => {
            await descargarArchivo(ruta + '/' + f.id + '/xml', 'CFDI-' + f.folio + '.xml')
          })}>Descargar XML</button>
          {f.motivo ? <p className="break-words">Motivo · {f.motivo}</p> : <details>
            <summary className="cursor-pointer">Corregir vínculo</summary>
            <form className="mt-2 space-y-2" onSubmit={e => {
              e.preventDefault()
              const motivo = new FormData(e.currentTarget).get('motivo')
              void ejecutar(async () => {
                await client.post(ruta + '/' + f.id + '/desvincular', { motivo })
                avisar('Se conservó el XML en el historial. La factura sigue sin cambios en el SAT.')
                reload()
              })
            }}>
              <p>Desvincular conserva el archivo y no cancela la factura en el SAT.</p>
              <label className="block">Motivo<input name="motivo" className="input" minLength={5} maxLength={200} required /></label>
              <button className="btn btn-ghost" disabled={ocupado || loading}>Desvincular de esta venta</button>
            </form>
          </details>}
        </article>)}
      </div>}
      {fallo && <p role="alert" className="mt-2 text-rose-700">{fallo}</p>}
      {aviso && <p role="status" className="mt-2">{aviso}</p>}
    </details>
  </section>
}

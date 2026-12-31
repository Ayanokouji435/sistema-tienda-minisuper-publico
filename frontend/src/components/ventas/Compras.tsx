import { useState } from 'react'
import client from '../../api/client'
import { useAccion } from '../../api/useAccion'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { SectionCard } from '../ui/SectionCard'
import { TablaExportable } from '../ui/TablaExportable'
import { dinero } from '../../utils/csv'
import { fechaHoraLocal } from '../../utils/fechas'
import type { ProductoCarrito } from './model'

export type Pedido = {
  id_pedido: number
  revision: number
  fecha: string
  estado: string
  proveedor: string
  empleado: string
  id_proveedor: number
  detalle: { id_producto: number; nombre: string; unidad: string; costo: number; solicitado: number; recibido: number }[]
}
export type FacturaXML = { xml: string; folio: string; total: number; emisor: string; nombre_emisor: string }
type Concepto = { codigo: string; nombre: string; importe: number; unidad: string; cantidad: number; granel: boolean; unidades: number; precio: number }
type Linea = { producto: ProductoCarrito; cantidad: number; precio: number }

export function pendiente(p: Pedido) {
  return p.estado === 'PENDIENTE' || p.estado === 'PARCIAL'
}

export function Pedidos({ filas, dueno, actualizar }: { filas: Pedido[]; dueno: boolean; actualizar: () => void }) {
  const [id, elegir] = useState(0)
  const p = filas.find(f => f.id_pedido === id) ?? filas[0]
  const [cancelar, confirmar] = useState<Pedido | null>(null)
  const { ocupado, ejecutar, error } = useAccion()
  function cerrar() {
    if (!cancelar) return
    confirmar(null)
    void ejecutar(async () => {
      await client.post('/api/compras/pedidos/cancelar', { pedido: cancelar.id_pedido, revision: cancelar.revision })
      actualizar()
    })
  }
  return <SectionCard titulo="Órdenes de compra" subtitulo="Órdenes abiertas y 100 más recientes. Recibe la mercancía desde Nueva compra. Cantidades en piezas o gramos."
    acciones={<button className="btn btn-ghost" onClick={actualizar}>Actualizar órdenes</button>}>
    {p ? <>
      <div className="flex flex-wrap items-center gap-3 p-4 text-sm">
        <select className="input max-w-sm" value={p.id_pedido} onChange={e => elegir(Number(e.target.value))} aria-label="Consultar orden">
          {filas.map(f => <option key={f.id_pedido} value={f.id_pedido}>#{f.id_pedido} · {f.proveedor} · {f.estado}</option>)}
        </select>
        <span>{p.empleado} · {fechaHoraLocal(p.fecha)}</span>
        {dueno && pendiente(p) && <button disabled={ocupado} className="btn btn-ghost" onClick={() => confirmar(p)}>Cancelar pendiente</button>}
      </div>
      <TablaExportable filas={p.detalle.map(d => ({ ...d, pendiente: pendiente(p) ? d.solicitado - d.recibido : 0 }))}
        nombre={'orden-' + p.id_pedido} />
    </> : <p className="p-4 text-sm">Crea una orden desde Nueva compra para recibirla después.</p>}
    {error && <p role="alert" className="p-3 text-rose-700">{error}</p>}
    {cancelar && <ConfirmDialog abierto titulo={'Cancelar saldo de orden #' + cancelar.id_pedido}
      mensaje="Las compras recibidas se conservan. Ya no se podrá recibir el resto de esta orden."
      onConfirmar={cerrar} onCancelar={() => confirmar(null)} />}
  </SectionCard>
}

export function ImportarFactura({ productos, importar }: {
  productos: ProductoCarrito[]
  importar: (datos: FacturaXML, lineas: Linea[]) => void
}) {
  const [datos, cargar] = useState<(FacturaXML & { partidas: Concepto[] }) | null>(null)
  const [mapa, asignar] = useState<number[]>([])
  const { ocupado, ejecutar, error, fallar } = useAccion()
  function leer(archivo: File) {
    cargar(null)
    void ejecutar(async () => {
      const form = new FormData()
      form.append('archivo', archivo)
      const res = await client.post<FacturaXML & { partidas: Concepto[] }>('/api/compras/factura-xml', form)
      asignar(res.data.partidas.map(d => productos.find(p => d.codigo && p.codigoBarras === d.codigo)?.id ?? 0))
      cargar(res.data)
    })
  }
  function completar() {
    if (!datos) return
    const lineas: Linea[] = []
    for (const [i, d] of datos.partidas.entries()) {
      const producto = productos.find(p => p.id === mapa[i])
      if (!producto || lineas.some(l => l.producto.id === producto.id)) return fallar('Elige un producto distinto para cada concepto.')
      if (producto.esGranel !== d.granel) return fallar('La unidad del catálogo no coincide con ' + d.nombre)
      lineas.push({ producto, cantidad: d.unidades, precio: d.precio })
    }
    importar(datos, lineas)
  }
  return <div className="space-y-2 rounded-xl bg-brand-50 p-3 text-sm">
    <label className="block">Importar XML del proveedor · CFDI 4.0 de ingreso en MXN
      <input className="input mt-1" type="file" accept=".xml" disabled={ocupado || !productos.length}
        onChange={e => { const archivo = e.target.files?.[0]; e.target.value = ''; if (archivo) leer(archivo) }} />
    </label>
    {datos && <>
      <p>{datos.nombre_emisor} · {datos.emisor} · {dinero(datos.total)}. Verifica el proveedor, los impuestos y las unidades.</p>
      {datos.partidas.map((d, i) => <label key={i} className="grid gap-2 sm:grid-cols-2">
        <span>{d.nombre} · {d.cantidad} {d.unidad} · {dinero(d.importe)}</span>
        <select className="input" value={mapa[i]} onChange={e => asignar(mapa.map((v, j) => j === i ? Number(e.target.value) : v))}>
          <option value={0}>Vincular producto…</option>
          {productos.map(p => <option key={p.id} value={p.id}>{p.nombre} · {p.codigoBarras || '#' + p.id}</option>)}
        </select>
      </label>)}
      <button type="button" className="btn btn-ghost" onClick={completar}>Cargar conceptos en la compra</button>
    </>}
    {error && <p role="alert" className="text-rose-700">{error}</p>}
  </div>
}

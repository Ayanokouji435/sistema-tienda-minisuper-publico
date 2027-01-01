import { useState, type FormEvent } from 'react'
import client from '../api/client'
import { useApi } from '../api/useApi'
import { useAccion } from '../api/useAccion'
import { useAuth } from '../auth/AuthContext'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { SectionCard } from '../components/ui/SectionCard'
import { TablaExportable } from '../components/ui/TablaExportable'
import { ErrorState, LoadingState } from '../components/ui/Status'

const vistas = {
  historial: ['Historial de precios', 'Últimos 500 cambios de precio de venta o compra.'],
  proveedores: ['Comparar proveedores', 'Última compra de cada proveedor por producto y diferencia respecto al menor costo por pieza o kilogramo.'],
  estancados: ['Inventario sin ventas', 'Desde la última venta o el alta si nunca se ha vendido. Granel en gramos.'],
  lentos: ['Baja rotación', 'Las ventas netas de los últimos 30 días no superan el 10 % del stock actual. Granel en gramos.'],
}
type Fila = Record<string, unknown>
type Tarifa = {
  id_producto: number; codigo_barras: string; nombre: string; precio_venta: number
  paquete: number | null; caja: number | null; minimo: number | null; mayoreo: number | null
}
type Datos = Record<keyof typeof vistas, Fila[]> & { tarifas: Tarifa[]; categorias: { id: number; nombre: string }[]; marcas: string[] }
type Propuesta = { filtros: object; filas: Fila[]; cambios: Record<string, number[]> }

export function PreciosPage() {
  const { bdConectada } = useAuth()
  const consulta = useApi<Datos>('/api/precios')
  const [producto, seleccionar] = useState(0)
  const tarifa = consulta.data?.tarifas.find(t => t.id_producto === producto)
  const [dias, plazo] = useState(30)
  const [vista, elegir] = useState<keyof typeof vistas>('historial')
  const [previa, revisar] = useState<Propuesta | null>(null)
  const [confirmando, confirmar] = useState(false)
  const { ocupado, ejecutar, mensaje, avisar, error } = useAccion()
  const cantidad = Object.keys(previa?.cambios ?? {}).length
  const bloqueado = ocupado || bdConectada === false
  function calcular(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    const filtros = { categoria: Number(form.get('categoria')) || null, marca: form.get('marca') || null,
      metodo: form.get('metodo'), porcentaje: form.get('porcentaje') }
    revisar(null)
    void ejecutar(async () => {
      const res = await client.post('/api/precios/lote', filtros)
      revisar({ ...res.data, filtros })
    })
  }
  function aplicar() {
    confirmar(false)
    if (!previa || bloqueado) return
    void ejecutar(async () => {
      const res = await client.post('/api/precios/lote', { ...previa.filtros, confirmar: previa.cambios })
      revisar(null)
      avisar('Precios actualizados · ' + res.data.actualizados)
      elegir('historial')
      consulta.reload()
    })
  }
  if (consulta.error) return <ErrorState mensaje={consulta.error} onRetry={consulta.reload} />
  if (!consulta.data) return <LoadingState mensaje="Consultando precios…" />
  return <div className="space-y-4">
    <SectionCard titulo="Actualizar precios de venta" subtitulo="Filtra por marca, categoría o ambas. El margen se calcula sobre el precio final a partir del costo promedio o de compra.">
      <form onSubmit={calcular} onChange={() => revisar(null)}>
        <fieldset disabled={bloqueado} className="grid items-end gap-3 p-4 md:grid-cols-2 xl:grid-cols-5">
          <label><span className="label">Categoría</span><select name="categoria" className="input">
            <option value="">Todas</option>
            {consulta.data.categorias.map(c => <option key={c.id} value={c.id}>{c.nombre}</option>)}
          </select></label>
          <label><span className="label">Marca</span><select name="marca" className="input">
            <option value="">Todas</option>
            {consulta.data.marcas.map(m => <option key={m}>{m}</option>)}
          </select></label>
          <label><span className="label">Cálculo</span><select name="metodo" className="input">
            <option value="porcentaje">Variación del precio (+/−)</option>
            <option value="margen">Margen deseado</option>
          </select></label>
          <label><span className="label">Porcentaje</span>
            <input required className="input" type="number" step="0.01" min="-99.99" max="1000" name="porcentaje" />
          </label>
          <button className="btn btn-primary">Calcular precios</button>
        </fieldset>
      </form>
      {error && <p role="alert" className="p-4 text-rose-700">{error}</p>}
      {mensaje && <p role="status" className="p-4">{mensaje}</p>}
      {previa && <>
        <div className="flex items-center justify-between gap-3 p-4 text-sm">
          <strong>Vista previa · {cantidad} cambios</strong>
          <button className="btn btn-primary" disabled={bloqueado || !cantidad} onClick={() => confirmar(true)}>Aplicar precios</button>
        </div>
        <TablaExportable filas={previa.filas} nombre="precios-propuestos" />
      </>}
    </SectionCard>
    <SectionCard titulo="Presentaciones y mayoreo" subtitulo="Una caja o paquete descuenta piezas del mismo inventario. Se aplica el mejor descuento vigente sin acumular promociones. Deja los campos vacíos para quitar la configuración.">
      <form className="space-y-3 p-4 text-sm" onSubmit={e => {
        e.preventDefault()
        const form = new FormData(e.currentTarget)
        void ejecutar(async () => {
          const datos = Object.fromEntries(['caja', 'paquete', 'minimo', 'mayoreo'].map(k => [k, form.get(k) || null]))
          await client.post('/api/precios/tarifa', { ...datos, producto })
          avisar('Presentaciones y mayoreo actualizados.')
          consulta.reload()
        })
      }}>
        <select aria-label="Producto por pieza" value={producto} className="input" disabled={bloqueado} onChange={e => seleccionar(Number(e.target.value))}>
          <option value={0}>Elige un producto por pieza…</option>
          {consulta.data.tarifas.map(t => <option key={t.id_producto} value={t.id_producto}>
            {t.nombre} · {t.codigo_barras || '#' + t.id_producto} · $ {t.precio_venta}
          </option>)}
        </select>
        {tarifa && <fieldset key={producto} disabled={bloqueado} className="grid items-end gap-3 sm:grid-cols-2 xl:grid-cols-5">
          <label>Piezas por paquete<input className="input" name="paquete" type="number" min="2" defaultValue={tarifa.paquete ?? ''} /></label>
          <label>Piezas por caja<input className="input" name="caja" type="number" min="2" defaultValue={tarifa.caja ?? ''} /></label>
          <label>Mayoreo desde<input className="input" name="minimo" type="number" min="2" defaultValue={tarifa.minimo ?? ''} /></label>
          <label>Precio por pieza<input className="input" name="mayoreo" type="number" min="0.01" step="0.01" defaultValue={tarifa.mayoreo ?? ''} /></label>
          <button className="btn btn-ghost">Guardar tarifa</button>
        </fieldset>}
      </form>
    </SectionCard>
    <SectionCard titulo={vistas[vista][0]} subtitulo={vistas[vista][1]} acciones={
      <select className="input" value={vista} aria-label="Análisis de precios" onChange={e => elegir(e.target.value as keyof typeof vistas)}>
        {Object.entries(vistas).map(([clave, [nombre]]) => <option key={clave} value={clave}>{nombre}</option>)}
      </select>}>
      {vista === 'estancados' && <label className="flex items-center gap-2 p-3">Sin ventas durante
        <select className="input max-w-48" value={dias} onChange={e => plazo(Number(e.target.value))}>
          {[30, 60, 90].map(n => <option key={n} value={n}>{n} días o más</option>)}
        </select></label>}
      <TablaExportable key={vista + dias} filas={vista === 'estancados'
        ? consulta.data.estancados.filter(f => Number(f.dias_sin_venta) >= dias) : consulta.data[vista]} nombre={vista} />
    </SectionCard>
    {confirmando && <ConfirmDialog abierto titulo="Actualizar lista de precios"
      mensaje={'Se modificarán ' + cantidad + ' precios de venta. Los cambios se registrarán a tu nombre.'}
      onCancelar={() => confirmar(false)} onConfirmar={aplicar} />}
  </div>
}

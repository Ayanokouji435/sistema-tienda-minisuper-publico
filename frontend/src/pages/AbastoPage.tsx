import { unidadCorta as unidad } from '../utils/cantidades'
import { useState, type FormEvent } from 'react'
import { RefreshCw } from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { tienePermiso } from '../components/layout/AppShell'
import { DataTable } from '../components/ui/DataTable'
import { ImportarProductos } from '../components/ImportarProductos'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { TableData } from '../types'
import { descargarCsv, dinero } from '../utils/csv'

interface Lote {
  id_producto: number
  producto: string
  id_lote: number
  lote: string
  caducidad: string
  descuento_sugerido?: number
  dias: number
  unidad_medida: string
  cantidad: number
}
interface Inventario {
  lotes: Lote[]
  vencidos: number
  proximos: number
  sin_lote: [number, string, string, number][]
}


export function AbastoPage() {
  const { user, bdConectada } = useAuth()
  const editar = tienePermiso(user, 'puede_editar_inventario') || tienePermiso(user, 'puede_ajustar_inventario')
  const [todos, ampliar] = useState(false)
  const [dias, plazo] = useState(7)
  const [filtro, filtrar] = useState('')
  const [producto, elegir] = useState('')
  const [merma, retirar] = useState<Lote | null>(null)
  const [error, fallar] = useState('')
  const [aviso, avisar] = useState('')
  const [ocupado, guardar] = useState(false)
  const lotes = useApi<Inventario>('/api/abasto/lotes')
  const pedidos = useApi<TableData>('/api/abasto/reposicion?dias=' + dias + '&todos=' + todos)
  const perdidas = useApi<{ tabla: TableData; total?: number }>('/api/abasto/perdidas')
  const datos = lotes.data
  const fila = datos?.sin_lote.find(f => f[0] === Number(producto))
  const bloqueado = ocupado || bdConectada === false
  const visibles = datos?.lotes.filter(l => (l.producto + ' ' + l.lote).toLowerCase().includes(filtro.trim().toLowerCase()))
  const actualizar = () => { lotes.reload(); pedidos.reload(); perdidas.reload() }

  async function enviar(evento: FormEvent<HTMLFormElement>, lote?: Lote) {
    evento.preventDefault()
    if (bloqueado) return
    const form = evento.currentTarget
    const datos = new FormData(form)
    const cantidad = Number(datos.get('cantidad'))
    fallar('')
    avisar('')
    guardar(true)
    try {
      if (lote) {
        await client.post('/api/inventario/ajustes', {
          tipo: 'MERMA', cantidad, id_lote: lote.id_lote, id_producto: lote.id_producto, nota: datos.get('nota'),
        })
        avisar('Merma registrada en el lote ' + lote.lote + '.')
        retirar(null)
      } else if (fila) {
        await client.post('/api/abasto/lotes', {
          producto: fila[0], cantidad, sin_asignar: fila[3], codigo: datos.get('codigo'), caducidad: datos.get('caducidad'),
        })
        avisar('Lote asignado al inventario existente.')
        elegir('')
      }
      form.reset()
    } catch (e) {
      fallar(errorMessage(e))
    } finally {
      guardar(false)
      actualizar()
    }
  }

  if (lotes.error) return <ErrorState mensaje={lotes.error} onRetry={actualizar} />
  if (!datos) return <LoadingState />
  return <div className="space-y-4">
    {user?.rol === 'DUENO' && <ImportarProductos actualizar={actualizar} />}
    <SectionCard titulo="Lotes y caducidades"
      subtitulo="La caja descuenta primero los lotes vigentes que vencen antes. Los caducados no se ofrecen a la venta."
      acciones={<button type="button" className="btn btn-ghost" onClick={actualizar}><RefreshCw className="h-4 w-4" />Actualizar</button>}>
      <div className="space-y-3 p-4 text-sm">
        <div className="flex flex-wrap items-center gap-3">
          <strong className="rounded-xl bg-rose-50 p-3 text-rose-700">{datos.vencidos} lotes caducados</strong>
          <strong className="rounded-xl bg-amber-50 p-3 text-amber-900">{datos.proximos} por vencer en 30 días</strong>
          <input className="input max-w-xs" placeholder="Buscar producto o lote" aria-label="Buscar producto o lote"
            value={filtro} onChange={e => filtrar(e.target.value)} />
        </div>
        {error && <p role="alert" className="font-semibold text-rose-700">{error}</p>}
        {aviso && <p role="status">{aviso}</p>}
        {editar && <details>
          <summary className="cursor-pointer font-semibold">Asignar existencias sin lote · {datos.sin_lote.length} productos</summary>
          <p className="my-2">Usa esta opción para clasificar mercancía que ya tienes. Las entradas nuevas se registran en Compras.</p>
          <form onSubmit={e => enviar(e)} className="grid items-end gap-3 sm:grid-cols-2 xl:grid-cols-5">
            <label><span className="label">Producto</span>
              <select required className="input" value={producto} onChange={e => elegir(e.target.value)}>
                <option value="">Selecciona</option>
                {datos.sin_lote.map(([id, nombre, tipo, cant]) =>
                  <option key={id} value={id}>{nombre} · {cant} {unidad(tipo)}</option>)}
              </select>
            </label>
            <label><span className="label">Código de lote</span><input name="codigo" required maxLength={60} className="input" /></label>
            <label><span className="label">Caducidad</span><input type="date" name="caducidad" required className="input" /></label>
            <label><span className="label">Cantidad {fila && unidad(fila[2])}</span>
              <input type="number" name="cantidad" min="1" max={fila?.[3]} step="1" required className="input" /></label>
            <button className="btn btn-primary" disabled={bloqueado || !fila}>Asignar lote</button>
          </form>
        </details>}
        {merma && <form className="space-y-3 rounded-xl bg-slate-50 p-3" onSubmit={e => enviar(e, merma)} key={merma.id_lote}>
          <strong>Retirar de existencias · {merma.producto} · {merma.lote}</strong>
          <div className="flex flex-wrap items-end gap-3">
            <label><span className="label">Cantidad {unidad(merma.unidad_medida)}</span>
              <input type="number" name="cantidad" min="1" step="1" max={merma.cantidad} required className="input" /></label>
            <label className="grow"><span className="label">Motivo de la merma</span>
              <input name="nota" required minLength={3} maxLength={180} className="input" placeholder="Caducidad, daño o robo" /></label>
            <button className="btn btn-primary" disabled={bloqueado}>Registrar merma</button>
            <button className="btn btn-ghost" type="button" onClick={() => retirar(null)}>Cancelar</button>
          </div>
        </form>}
        {!visibles?.length ? <p>Sin lotes que mostrar.</p> :
          <div className="table-wrap scroll-thin max-h-96"><table className="data-table">
            <thead><tr><th>Producto</th><th>Lote</th><th>Caducidad</th><th>Estado</th><th>Existencias</th>{editar && <th>Acción</th>}</tr></thead>
            <tbody>{visibles.map(l => <tr key={l.id_lote}>
              <td>{l.producto}</td><td>{l.lote}</td><td>{l.caducidad}</td>
              <td className={l.dias < 0 ? 'font-semibold text-rose-700' : ''}>
                {l.dias < 0 ? 'Caducado' : l.dias === 0 ? 'Vence hoy' : 'Vence en ' + l.dias + ' días'}
                {l.descuento_sugerido && <p className="text-xs">Sugerencia de liquidación · {l.descuento_sugerido} % de descuento</p>}
              </td>
              <td>{l.cantidad} {unidad(l.unidad_medida)}</td>
              {editar && <td><button className="btn btn-ghost" disabled={bloqueado} onClick={() => retirar(l)}>Merma</button></td>}
            </tr>)}</tbody>
          </table></div>}
      </div>
    </SectionCard>
    <SectionCard titulo="Sugerencias de compra"
      subtitulo="Demanda por día de semana de las últimas cuatro semanas. Si hubo ventas netas positivas hace 52 semanas, la temporada aporta un 20 %. Días restantes según ventas de 30 días. Se descuentan existencias y pedidos abiertos. Granel en gramos."
      acciones={<div className="flex gap-2">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={todos} onChange={e => ampliar(e.target.checked)} />Todo el catálogo</label>
        <select aria-label="Días de cobertura" value={dias} className="input" onChange={e => plazo(Number(e.target.value))}>
          {[7, 14, 30, 60, 90].map(n => <option key={n} value={n}>Cubrir {n} días</option>)}
        </select>
        {pedidos.data && tienePermiso(user, 'puede_exportar_reportes') &&
          <button type="button" className="btn btn-ghost" onClick={() => descargarCsv(pedidos.data!, 'reposicion')}>CSV</button>}
      </div>}>
      {pedidos.error ? <ErrorState mensaje={pedidos.error} onRetry={pedidos.reload} /> :
        pedidos.data && <DataTable data={pedidos.data} emptyMessage="Las existencias cubren la demanda prevista." />}
    </SectionCard>
    <SectionCard titulo="Mermas de los últimos 30 días"
      subtitulo={perdidas.data?.total === undefined ? 'Salidas documentadas por el equipo' :
        'Pérdida estimada con costo registrado · ' + dinero(perdidas.data.total)}>
      {perdidas.error ? <ErrorState mensaje={perdidas.error} onRetry={perdidas.reload} /> :
        perdidas.data && <DataTable data={perdidas.data.tabla} emptyMessage="Sin mermas en el periodo." />}
    </SectionCard>
  </div>
}

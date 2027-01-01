import { esGranelUnidad, unidadCorta } from '../utils/cantidades'
import { RedSucursales } from '../components/RedSucursales'
import { TiendasLocales } from '../components/TiendasLocales'
import { useAccion } from '../api/useAccion'
import { useState, type FormEvent } from 'react'
import client, { objectsToTable } from '../api/client'
import { useApi } from '../api/useApi'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { DataTable } from '../components/ui/DataTable'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import { descargarCsv } from '../utils/csv'

type Sede = { id: number; nombre: string }
type Saldo = {
  sede: number; id_producto: number; producto: string; codigo_barras: string | null
  lote: number | null; codigo: string | null; caducidad: string | null; unidad_medida: string; cantidad: number
}
type Datos = { sedes: Sede[]; existencias: Saldo[]; movimientos: Record<string, unknown>[] }
type Confirmacion = { datos: object; texto: string }

function opcionSede(s: Sede) { return <option value={s.id} key={s.id}>{s.nombre}</option> }

function clave(s: Saldo) { return s.sede + '-' + s.id_producto + '-' + (s.lote ?? 0) }

export function SucursalesPage() {
  const consulta = useApi<Datos>('/api/sucursales')
  const [origen, elegir] = useState(1)
  const [busqueda, buscar] = useState('')
  const [seleccion, seleccionar] = useState('')
  const [operacion, siguiente] = useState(() => crypto.randomUUID())
  const [confirmacion, confirmar] = useState<Confirmacion | null>(null)
  const { ocupado, error, mensaje, avisar, ejecutar } = useAccion()
  const datos = consulta.data
  if (consulta.loading) return <LoadingState />
  if (consulta.error || !datos) return <ErrorState mensaje={consulta.error} onRetry={consulta.reload} />
  const nombre = (id: number) => datos.sedes.find(s => s.id === id)?.nombre
  const filas = datos.existencias.filter(s => s.sede === origen &&
    [s.producto, s.codigo_barras, s.codigo].join(' ').toLowerCase().includes(busqueda.trim().toLowerCase()))
  const fila = filas.find(s => clave(s) === seleccion)
  const tabla = objectsToTable(filas.map(s => ({
    producto: s.producto, codigo_barras: s.codigo_barras, lote: s.codigo, caducidad: s.caducidad,
    cantidad: s.cantidad, unidad_medida: s.unidad_medida,
  })))

  async function enviar(ruta: string, cuerpo: object) {
    if (ocupado) return
    await ejecutar(async () => {
      const { data } = await client.post('/api/sucursales' + ruta, cuerpo)
      avisar(data.folio ? 'Traspaso #' + data.folio + ' registrado.' : 'Sucursal creada.')
      siguiente(crypto.randomUUID())
      seleccionar('')
    })
    consulta.reload()
    confirmar(null)
  }

  function revisar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (!fila) return
    const f = new FormData(e.currentTarget)
    const destino = Number(f.get('destino')), cantidad = Number(f.get('cantidad'))
    const unidad = esGranelUnidad(fila.unidad_medida) ? ' g' : ' piezas'
    confirmar({ datos: { operacion, origen, destino, producto: fila.id_producto, lote: fila.lote, cantidad, motivo: f.get('motivo') },
      texto: 'Mover ' + cantidad + unidad + ' de ' + fila.producto + (fila.codigo ? ' · lote ' + fila.codigo : '') +
        ' desde ' + nombre(origen) + ' a ' + nombre(destino) + '. Los dos inventarios se actualizarán al confirmar.' })
  }

  return <div className="space-y-5">
    <TiendasLocales />
    <RedSucursales />
    <SectionCard titulo="Existencias por sucursal vinculada" subtitulo="La caja y las compras operan en Matriz. Las demás sucursales reciben y devuelven mercancía mediante traspasos."
      acciones={<button className="btn btn-ghost" onClick={consulta.reload}>Actualizar</button>}>
      <div className="space-y-4 p-4 text-sm">
        <form key={operacion} className="flex flex-wrap items-end gap-3" onSubmit={e => {
          e.preventDefault()
          void enviar('', { nombre: new FormData(e.currentTarget).get('nombre') })
        }}>
          <label><span className="label">Nueva sucursal</span>
            <input className="input" name="nombre" minLength={2} maxLength={80} required /></label>
          <button className="btn btn-primary" disabled={ocupado}>Crear sucursal</button>
        </form>
        <div className="flex flex-wrap items-end gap-3">
          <label><span className="label">Sucursal de origen</span>
            <select className="input" value={origen} onChange={e => { elegir(Number(e.target.value)); seleccionar('') }}>
              {datos.sedes.map(opcionSede)}
            </select>
          </label>
          <label className="grow"><span className="label">Buscar por producto, código o lote</span>
            <input type="search" className="input" value={busqueda} onChange={e => { buscar(e.target.value); seleccionar('') }} /></label>
          <button className="btn btn-ghost" disabled={!filas.length} onClick={() => descargarCsv(tabla, 'Existencias-' + origen + '.csv')}>Descargar CSV</button>
        </div>
        {datos.sedes.length > 1 && <form onSubmit={revisar} key={operacion + origen}>
          <fieldset disabled={ocupado} className="grid gap-3 md:grid-cols-3">
            <label className="min-w-0 md:col-span-2"><span className="label">Producto y lote</span>
              <select className="input" required value={seleccion} onChange={e => seleccionar(e.target.value)}>
                <option value="">Seleccionar existencias</option>
                {filas.map(s => <option key={clave(s)} value={clave(s)}>{s.producto} · {s.codigo ?? 'Sin lote'} · {s.cantidad} {unidadCorta(s.unidad_medida)}</option>)}
              </select>
            </label>
            <label><span className="label">Destino</span>
              <select className="input" name="destino" required defaultValue="">
                <option value="">Elegir sucursal</option>
                {datos.sedes.filter(s => s.id !== origen).map(opcionSede)}
              </select>
            </label>
            <label><span className="label">Cantidad {esGranelUnidad(fila?.unidad_medida) ? 'en gramos' : 'en piezas'}</span>
              <input className="input" name="cantidad" type="number" required min={1} step={1} max={fila?.cantidad} /></label>
            <label><span className="label">Motivo</span><input className="input" name="motivo" required minLength={3} maxLength={120} /></label>
            <button disabled={!fila} className="btn btn-primary self-end">Revisar traspaso</button>
          </fieldset>
        </form>}
        {mensaje && <p role="status">{mensaje}</p>}
        {error && <p role="alert" className="text-rose-700">{error}</p>}
      </div>
      <DataTable data={tabla} pageSize={8} />
    </SectionCard>
    <SectionCard titulo="Últimos 500 traspasos"><DataTable data={objectsToTable(datos.movimientos)} pageSize={8} /></SectionCard>
    <ConfirmDialog abierto={!!confirmacion} titulo="Confirmar traspaso" mensaje={confirmacion?.texto ?? ''}
      textoConfirmar="Confirmar traspaso" onConfirmar={() => confirmacion && void enviar('/traspasos', confirmacion.datos)}
      onCancelar={() => { if (!ocupado) confirmar(null) }} />
  </div>
}

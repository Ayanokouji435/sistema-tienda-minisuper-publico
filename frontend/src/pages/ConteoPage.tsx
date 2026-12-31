import { esGranelUnidad } from '../utils/cantidades'
import { useRef, useState, type FormEvent } from 'react'
import client, { objectsToTable } from '../api/client'
import { useApi } from '../api/useApi'
import { useAccion } from '../api/useAccion'
import { useAuth } from '../auth/AuthContext'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import { descargarCsv } from '../utils/csv'

type Producto = { producto: number; nombre: string; codigo: string | null; unidad: string; stock: number }

export function ConteoPage() {
  const { bdConectada } = useAuth()
  const consulta = useApi<Producto[]>('/api/inventario/conteo')
  const [conteo, contar] = useState<Record<number, number>>({})
  const [dialogo, abrir] = useState<'aplicar' | 'descartar' | null>(null)
  const { ejecutar, ocupado, error, fallar, mensaje, avisar } = useAccion()
  const lector = useRef<HTMLInputElement>(null)
  const filas = (consulta.data ?? []).filter(p => p.producto in conteo).map(p => ({
    ...p, contado: conteo[p.producto], diferencia: conteo[p.producto] - p.stock,
  }))
  const cambios = filas.filter(f => f.diferencia).length
  const invalido = filas.some(f => !Number.isInteger(f.contado) || f.contado < 0 || f.contado > 2147483647)
  const bloqueado = ocupado || bdConectada === false
  function agregar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const entrada = lector.current!
    const codigo = entrada.value.trim()
    const productos = consulta.data?.filter(p => codigo && (p.codigo === codigo || '#' + p.producto + ' ' + p.nombre === codigo))
    entrada.select()
    avisar('')
    if (productos?.length !== 1) return fallar('Código desconocido o ambiguo. Elige el producto de la lista.')
    const p = productos[0]
    if (!(p.producto in conteo) && filas.length >= 500) return fallar('Termina este conteo antes de agregar más productos.')
    fallar('')
    const granel = esGranelUnidad(p.unidad)
    contar(prev => ({ ...prev, [p.producto]: granel ? prev[p.producto] ?? NaN : (prev[p.producto] || 0) + 1 }))
    avisar(p.nombre + (granel ? ' · Escribe el peso total en gramos.' : ' · Se sumó una pieza.'))
    entrada.value = ''
    entrada.focus()
  }
  function reiniciar() {
    contar({})
    consulta.refresh()
  }
  function confirmar() {
    abrir(null)
    if (dialogo === 'descartar') {
      avisar('')
      fallar('')
      reiniciar()
    } else if (!bloqueado && !invalido) {
      void ejecutar(async () => {
        const res = await client.post('/api/inventario/conteo', filas.map(({ producto, unidad, stock, contado }) =>
          ({ producto, unidad, stock, contado })))
        avisar('Conteo finalizado · ' + res.data.ajustes + ' ajustes registrados.')
        reiniciar()
      })
    }
  }
  if (consulta.error) return <ErrorState mensaje={consulta.error} onRetry={consulta.reload} />
  if (!consulta.data) return <LoadingState mensaje="Leyendo existencias…" />
  return <SectionCard titulo="Conteo físico por código o nombre"
    subtitulo="Cada lectura suma una pieza. Para granel captura el total en gramos. Solo se ajustan los productos incluidos. El conteo pendiente se pierde al salir.">
    <form className="flex flex-wrap items-end gap-3 p-4" onSubmit={agregar}>
      <label className="grow"><span className="label">Escanear o buscar producto</span>
        <input className="input" list="productos-conteo" autoComplete="off" ref={lector} required disabled={ocupado} />
        <datalist id="productos-conteo">
          {consulta.data.map(p => <option key={p.producto} value={'#' + p.producto + ' ' + p.nombre}>{p.codigo}</option>)}
        </datalist>
      </label>
      <button className="btn btn-primary" disabled={ocupado}>Agregar</button>
      <button type="button" className="btn btn-ghost" disabled={bloqueado}
        onClick={() => filas.length ? abrir('descartar') : reiniciar()}>Reiniciar y actualizar</button>
    </form>
    {error && <p role="alert" className="px-4 text-rose-700">{error}</p>}
    {mensaje && <p role="status" className="px-4">{mensaje}</p>}
    <div className="flex flex-wrap items-center gap-3 p-4 text-sm">
      <strong>{filas.length} productos · {cambios} diferencias</strong>
      <button className="btn btn-ghost" disabled={!filas.length || invalido}
        onClick={() => descargarCsv(objectsToTable(filas), 'conteo')}>Exportar conteo</button>
      <button className="btn btn-primary" disabled={bloqueado || !filas.length || invalido}
        onClick={() => abrir('aplicar')}>Finalizar conteo</button>
    </div>
    <div className="max-h-[55vh] overflow-auto">
      {filas.map(f => <div key={f.producto} className="flex flex-wrap items-center gap-4 border-t border-slate-100 p-4 text-sm">
        <div className="min-w-40 flex-1"><strong>{f.nombre}</strong><p>#{f.producto} · Sistema {f.stock}</p></div>
        <label className="w-32"><span className="label">{esGranelUnidad(f.unidad) ? 'Gramos' : 'Piezas'}</span>
          <input className="input" type="number" min={0} max={2147483647} required disabled={ocupado}
            aria-label={'Contado ' + f.nombre} value={Number.isNaN(f.contado) ? '' : f.contado}
            onChange={e => contar({ ...conteo, [f.producto]: e.target.valueAsNumber })} />
        </label>
        <span className="w-32 tabular-nums">{Number.isNaN(f.contado) ? 'Falta cantidad' : 'Diferencia ' + f.diferencia}</span>
        <button disabled={ocupado} className="btn btn-ghost" onClick={() => {
          const resto = { ...conteo }
          delete resto[f.producto]
          contar(resto)
        }}>Quitar</button>
      </div>)}
    </div>
    {dialogo && <ConfirmDialog abierto titulo={dialogo === 'descartar' ? 'Descartar conteo' : 'Conciliar existencias'}
      mensaje={dialogo === 'descartar' ? 'Se perderán las cantidades capturadas.' :
        'Se registrarán ' + cambios + ' ajustes. Las salidas consumirán primero los lotes que vencen antes.'}
      onCancelar={() => abrir(null)} onConfirmar={confirmar} />}
  </SectionCard>
}

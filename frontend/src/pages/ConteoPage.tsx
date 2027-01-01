import plantilla from '../components/conteo-camara.html?raw'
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
  function importar(archivo: File) {
    void ejecutar(async () => {
      if (archivo.size > 150000) throw Error('Archivo de conteo demasiado grande.')
      const datos = JSON.parse(await archivo.text())
      if (!Array.isArray(datos) || !datos.length || datos.length > 500) throw Error('Conteo inválido.')
      const nuevo: Record<number, number> = {}
      for (const fila of datos) {
        if (!Array.isArray(fila) || fila.length !== 2 || typeof fila[0] !== 'string' || !fila[0] ||
          !Number.isInteger(fila[1]) || fila[1] < 0 || fila[1] > 2147483647) throw Error('Revisa los códigos y cantidades.')
        const coincidencias = consulta.data?.filter(p => p.codigo === fila[0])
        if (coincidencias?.length !== 1 || coincidencias[0].producto in nuevo)
          throw Error('Código desconocido o repetido · ' + fila[0].slice(0, 40))
        nuevo[coincidencias[0].producto] = fila[1]
      }
      contar(nuevo)
      avisar('Revisa piezas, gramos y diferencias antes de finalizar el conteo.')
    })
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
    <details className="px-4 pt-4 text-sm">
      <summary className="cursor-pointer font-semibold">Conteo con cámara del celular</summary>
      <p className="my-2">Abre la hoja HTML en el navegador del celular. Usa la cámara en un navegador compatible o escribe los códigos. Trae el archivo JSON a esta caja y revísalo antes de aplicar.</p>
      <button type="button" className="btn btn-ghost" onClick={() => {
        const enlace = document.createElement('a')
        enlace.href = URL.createObjectURL(new Blob([plantilla], { type: 'text/html' }))
        enlace.download = 'conteo-camara.html'
        enlace.click()
        setTimeout(() => URL.revokeObjectURL(enlace.href), 5000)
      }}>Descargar hoja para celular</button>
      <label className="mt-3 block">Importar JSON en un conteo vacío
        <input type="file" accept=".json" className="input" disabled={bloqueado || filas.length > 0} onChange={e => {
          const archivo = e.target.files?.[0]
          e.target.value = ''
          if (archivo) importar(archivo)
        }} />
      </label>
    </details>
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

import { useAccion } from '../api/useAccion'
import { descargarArchivo } from '../api/descargas'
import { useState, type ChangeEvent } from 'react'
import { Download, FileSpreadsheet, Printer } from 'lucide-react'
import client, { objectsToTable } from '../api/client'
import { useApi } from '../api/useApi'
import { descargarBlob } from '../utils/csv'
import { productosDesdeTabla } from './ventas/model'
import { ConfirmDialog } from './ui/ConfirmDialog'
import { DataTable } from './ui/DataTable'
import { SectionCard } from './ui/SectionCard'
import type { TableData } from '../types'

interface Fila {
  id: number | null
  codigo: string
  nombre: string
  categoria: string
  unidad: string
  costo: number
  precio: number
  precio_anterior: number | null
  costo_anterior: number | null
  stock: number
  minimo: number
}

export function ImportarProductos({ actualizar }: { actualizar: () => void }) {
  const [filas, cambiarFilas] = useState<Fila[]>([])
  const [aceptar, confirmar] = useState(false)
  const { ocupado, error, mensaje, avisar, ejecutar } = useAccion()
  const [busqueda, buscar] = useState('')
  const [seleccion, seleccionar] = useState<number[]>([])
  const [formato, cambiarFormato] = useState('normal')
  const [copias, cantidad] = useState('1')
  const productos = useApi<TableData>('/api/ventas/productos-para-carrito')
  const opciones = productosDesdeTabla(productos.data).filter(p => p.codigoBarras)
  const visibles = opciones.filter(p => (p.nombre + ' ' + p.codigoBarras).toLowerCase().includes(busqueda.trim().toLowerCase()))
  const altas = filas.filter(f => !f.id).length

  function revisar(e: ChangeEvent<HTMLInputElement>) {
    const archivo = e.target.files?.[0]
    if (!archivo) return
    e.target.value = ''
    cambiarFilas([])
    const form = new FormData()
    form.append('archivo', archivo)
    void ejecutar(async () => {
      const { data } = await client.post<Fila[]>('/api/abasto/revisar', form)
      cambiarFilas(data)
    })
  }

  function importar() {
    confirmar(false)
    void ejecutar(async () => {
      const { data } = await client.post('/api/abasto/importar', { filas })
      avisar(data.altas + ' altas y ' + data.actualizados + ' actualizaciones de precio.')
      cambiarFilas([])
      actualizar()
      productos.reload()
    })
  }

  function descargar() {
    void ejecutar(async () => {
      const { data } = await client.post('/api/abasto/etiquetas', { productos: seleccion, formato, copias: Number(copias) }, { responseType: 'blob' })
      descargarBlob(data, 'Etiquetas-MiniSuper.pdf')
    })
  }

  return <SectionCard titulo="Productos, precios y etiquetas" subtitulo="Herramientas del dueño">
    <fieldset disabled={ocupado} className="space-y-4 p-4 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <button className="btn btn-ghost" onClick={() => ejecutar(async () => {
          await descargarArchivo('/api/exportes/catalogo/clientes', 'Catalogo-clientes.pdf')
        })}><Download className="h-4 w-4" />Catálogo para clientes</button>
        <span>PDF con productos disponibles en Matriz y precios de lista, sin costos ni saldos.</span>
      </div>
      <details>
        <summary className="cursor-pointer font-semibold">Importar o actualizar productos desde Excel</summary>
        <p className="my-3">Usa una categoría activa y un código de barras único por producto. Para cambiar precios conserva el nombre, la unidad y la categoría. Escribe cero en stock inicial y mínimo. Se mantendrán las existencias y el mínimo actuales.</p>
        <div className="flex flex-wrap gap-2">
          <button className="btn btn-ghost" onClick={() => ejecutar(async () => {
            await descargarArchivo('/api/abasto/plantilla', 'Plantilla-productos.xlsx')
          })}><Download className="h-4 w-4" />Descargar plantilla</button>
          <label className="btn btn-primary cursor-pointer">
            <FileSpreadsheet className="h-4 w-4" />Revisar archivo
            <input type="file" className="sr-only" accept=".xlsx" onChange={revisar} />
          </label>
        </div>
        {filas.length > 0 && <>
          <DataTable data={objectsToTable(filas.map(f => ({
            accion: f.id ? 'Precios' : 'Alta', codigo_barras: f.codigo, producto: f.nombre,
            categoria: f.categoria, unidad_medida: f.unidad, precio_anterior: f.precio_anterior,
            precio_venta: f.precio, costo_anterior: f.costo_anterior, precio_compra: f.costo,
            stock: f.id ? null : f.stock, stock_minimo: f.id ? null : f.minimo,
          })))} pageSize={8} />
          <button className="btn btn-primary" onClick={() => confirmar(true)}>Aplicar {filas.length} cambios</button>
          <button className="btn btn-ghost" onClick={() => cambiarFilas([])}>Descartar</button>
        </>}
      </details>
      <details>
        <summary className="cursor-pointer font-semibold">Etiquetas de precio y código de barras</summary>
        <p className="my-3">Elige productos con código de barras. Imprime el PDF en papel carta a tamaño real. Comprueba una etiqueta con el lector antes de imprimir el resto.</p>
        {productos.error && <button className="btn btn-ghost" onClick={productos.reload}>Reintentar carga</button>}
        <input className="input max-w-md" aria-label="Buscar para etiquetas" placeholder="Producto o código" value={busqueda} onChange={e => buscar(e.target.value)} />
        <div className="my-3 grid max-h-52 gap-2 overflow-auto sm:grid-cols-2">
          {visibles.map(p => <label key={p.id} className="break-words">
            <input type="checkbox" className="mr-2" checked={seleccion.includes(p.id)}
              onChange={e => seleccionar(e.target.checked ? [...seleccion, p.id] : seleccion.filter(id => id !== p.id))} />
            {p.nombre} · {p.codigoBarras}
          </label>)}
          {!visibles.length && !productos.loading && <p>Sin productos con código para mostrar.</p>}
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label><span className="label">Etiqueta de anaquel</span>
            <select className="input" value={formato} onChange={e => cambiarFormato(e.target.value)}>
              <option value="normal">98 × 36 mm · 14 por hoja</option>
              <option value="grande">98 × 51 mm · 10 por hoja</option>
            </select></label>
          <label><span className="label">Copias por producto</span>
            <input className="input" value={copias} type="number" min={1} max={30} onChange={e => cantidad(e.target.value)} /></label>
          <button className="btn btn-primary" onClick={descargar}
            disabled={!seleccion.length || Number(copias) < 1 || Number(copias) > 30 || !Number.isInteger(Number(copias)) || seleccion.length * Number(copias) > 300}>
            <Printer className="h-4 w-4" />Generar PDF · {seleccion.length * Number(copias)} de 300
          </button>
          <button className="btn btn-ghost" onClick={() => seleccionar([])}>Limpiar selección</button>
        </div>
      </details>
      {ocupado && <p role="status">Procesando…</p>}
      {mensaje && <p role="status">{mensaje}</p>}
      {error && <p role="alert" className="text-rose-700">{error}</p>}
    </fieldset>
    <ConfirmDialog abierto={aceptar} titulo="Aplicar cambios al catálogo"
      mensaje={'Se crearán ' + altas + ' productos y se actualizarán los precios de ' + (filas.length - altas) + '. Comprueba los importes antes de continuar.'}
      textoConfirmar="Guardar productos" onCancelar={() => confirmar(false)} onConfirmar={importar} />
  </SectionCard>
}

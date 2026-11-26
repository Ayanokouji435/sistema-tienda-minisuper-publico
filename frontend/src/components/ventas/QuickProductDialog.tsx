/** Alta rápida de un producto escaneado que no existe en el catálogo. */
import { useEffect, useId, useState, type FormEvent } from 'react'
import { createPortal } from 'react-dom'
import { AlertCircle, Barcode, X } from 'lucide-react'
import client, { errorMessage } from '../../api/client'
import { useApi } from '../../api/useApi'
import type { TableData } from '../../types'
import { opcionesDesdeTabla, type ProductoCarrito } from './model'

interface ProductoCreado {
  id: number
  nombre: string
  precio_venta: number
  stock: number
  unidad_medida: string
  codigo_barras: string
  marca: string | null
  es_granel: number | boolean
}

interface QuickProductDialogProps {
  codigoBarras: string
  onCerrar: () => void
  onCreado: (producto: ProductoCarrito) => void
}

/** Diálogo para dar de alta un producto con el código de barras leído. */
export function QuickProductDialog({ codigoBarras, onCerrar, onCreado }: QuickProductDialogProps) {
  const [nombre, setNombre] = useState('')
  const [marca, setMarca] = useState('')
  const [idCategoria, setIdCategoria] = useState('')
  const [unidad, setUnidad] = useState('pieza')
  const [precioVenta, setPrecioVenta] = useState('')
  const [precioCompra, setPrecioCompra] = useState('0')
  const [stock, setStock] = useState('1')
  const [error, setError] = useState('')
  const [guardando, setGuardando] = useState(false)
  const tituloId = useId()
  const categorias = useApi<TableData>('/api/catalogos/categorias')

  useEffect(() => {
    const alPresionar = (evento: KeyboardEvent) => {
      if (evento.key !== 'Escape') return
      // Es el diálogo superior: evita que Escape cierre también la venta que
      // está detrás. En captura corre antes que el listener del Modal padre.
      evento.stopImmediatePropagation()
      if (!guardando) onCerrar()
    }
    window.addEventListener('keydown', alPresionar, true)
    return () => window.removeEventListener('keydown', alPresionar, true)
  }, [onCerrar, guardando])

  const guardar = async (evento: FormEvent<HTMLFormElement>) => {
    evento.preventDefault()
    // El diálogo se renderiza en un portal, pero React aún burbujea el evento
    // por el árbol de componentes hasta el <form> de la venta. Sin esto, un
    // Enter en el alta rápida podría cobrar el carrito antes de crear el producto.
    evento.stopPropagation()
    // Un segundo submit (Enter, doble clic) no debe crear dos productos.
    if (guardando) return
    setError('')
    if (!nombre.trim()) {
      setError('Escribe el nombre del producto.')
      return
    }
    const precio = Number(precioVenta)
    if (!precioVenta.trim() || !Number.isFinite(precio) || precio <= 0) {
      setError('Captura un precio de venta mayor a 0.')
      return
    }
    setGuardando(true)
    try {
      const body: Record<string, unknown> = {
        nombre: nombre.trim(),
        codigo_barras: codigoBarras.trim(),
        marca: marca.trim() || null,
        unidad_medida: unidad,
        precio_compra: Number(precioCompra || 0),
        precio_venta: precio,
        stock: Math.max(0, Math.round(Number(stock || 0))),
      }
      if (idCategoria) body.id_categoria = Number(idCategoria)
      const { data } = await client.post<ProductoCreado>('/api/ventas/productos-rapidos', body)
      onCreado({
        id: data.id,
        nombre: data.nombre,
        precioVenta: Number(data.precio_venta),
        // El alta rápida guarda precio_compra = costo_promedio (backend
        // _insertar_producto_rapido), así que el costo sugerido es ese.
        precioCompra: Number(body.precio_compra),
        costoPromedio: Number(body.precio_compra),
        stock: Number(data.stock),
        unidadMedida: data.unidad_medida,
        codigoBarras: data.codigo_barras,
        marca: data.marca ?? '',
        esGranel:
          data.es_granel === true ||
          data.es_granel === 1 ||
          String(data.unidad_medida).toLowerCase() === 'granel',
      })
      onCerrar()
    } catch (err: unknown) {
      setError(errorMessage(err))
    } finally {
      setGuardando(false)
    }
  }

  return createPortal(
    <div
      className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/50 p-4 backdrop-blur-sm"
      onMouseDown={(evento) => {
        if (evento.target === evento.currentTarget && !guardando) onCerrar()
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={tituloId}
        className="card flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden"
      >
        <header className="flex items-start justify-between gap-4 border-b border-slate-100 px-5 py-4">
          <div>
            <h2 id={tituloId} className="text-base font-bold text-ink-900">
              Alta rápida de producto
            </h2>
            <p className="mt-0.5 flex items-center gap-1.5 text-xs text-slate-500">
              <Barcode className="h-3.5 w-3.5" aria-hidden="true" />
              Código no encontrado: <strong className="font-semibold text-slate-700">{codigoBarras}</strong>
            </p>
          </div>
          <button
            type="button"
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="Cerrar"
            onClick={onCerrar}
            disabled={guardando}
          >
            <X className="h-5 w-5" />
          </button>
        </header>

        <form onSubmit={guardar} className="flex min-h-0 flex-1 flex-col" noValidate>
          <div className="scroll-thin grid gap-4 overflow-y-auto px-5 py-5 sm:grid-cols-2">
            {error && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-700 sm:col-span-2"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            <div className="sm:col-span-2">
              <label className="label" htmlFor="rapido-nombre">Nombre *</label>
              <input
                id="rapido-nombre"
                className="input"
                value={nombre}
                onChange={(evento) => setNombre(evento.target.value)}
                autoFocus
                placeholder="Nombre del producto"
              />
            </div>
            <div className="sm:col-span-2">
              <label className="label" htmlFor="rapido-codigo">Código de barras</label>
              <input
                id="rapido-codigo"
                className="input bg-slate-50 text-slate-500"
                value={codigoBarras}
                readOnly
              />
            </div>
            <div>
              <label className="label" htmlFor="rapido-marca">Marca</label>
              <input
                id="rapido-marca"
                className="input"
                value={marca}
                onChange={(evento) => setMarca(evento.target.value)}
                placeholder="Opcional"
              />
            </div>
            <div>
              <label className="label" htmlFor="rapido-categoria">Categoría</label>
              <select
                id="rapido-categoria"
                className="input"
                value={idCategoria}
                onChange={(evento) => setIdCategoria(evento.target.value)}
              >
                <option value="">General (automática)</option>
                {opcionesDesdeTabla(categorias.data).map((opcion) => (
                  <option key={opcion.id} value={opcion.id}>{opcion.nombre}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="rapido-unidad">Unidad de medida</label>
              <select
                id="rapido-unidad"
                className="input"
                value={unidad}
                onChange={(evento) => setUnidad(evento.target.value)}
              >
                <option value="pieza">Pieza</option>
                <option value="granel">Granel</option>
              </select>
            </div>
            <div>
              <label className="label" htmlFor="rapido-stock">Stock inicial</label>
              <input
                id="rapido-stock"
                type="number"
                min="0"
                step="1"
                className="input"
                value={stock}
                onChange={(evento) => setStock(evento.target.value)}
              />
            </div>
            <div>
              <label className="label" htmlFor="rapido-precio-venta">
                Precio de venta {unidad === 'granel' && '($/kg)'} *
              </label>
              <input
                id="rapido-precio-venta"
                type="number"
                min="0.01"
                step="0.01"
                className="input"
                value={precioVenta}
                onChange={(evento) => setPrecioVenta(evento.target.value)}
                placeholder="0.00"
              />
            </div>
            <div>
              <label className="label" htmlFor="rapido-precio-compra">Precio de compra</label>
              <input
                id="rapido-precio-compra"
                type="number"
                min="0"
                step="0.01"
                className="input"
                value={precioCompra}
                onChange={(evento) => setPrecioCompra(evento.target.value)}
                placeholder="0.00"
              />
            </div>
          </div>

          <footer className="flex items-center justify-end gap-2 border-t border-slate-100 px-5 py-4">
            <button type="button" className="btn btn-ghost" onClick={onCerrar} disabled={guardando}>
              Cancelar
            </button>
            <button type="submit" className="btn btn-primary" disabled={guardando}>
              {guardando ? 'Guardando…' : 'Guardar y agregar'}
            </button>
          </footer>
        </form>
      </div>
    </div>,
    document.body,
  )
}

/** Selector de productos + carrito editable, reutilizable para ventas y compras. */
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { useApi } from '../../api/useApi'
import { useAccion } from '../../api/useAccion'
import { Star, PackageSearch, Plus, Search, ShoppingCart, Trash2 } from 'lucide-react'
import client from '../../api/client'
import { useAuthOpcional } from '../../auth/AuthContext'
import { dinero } from '../../utils/csv'
import {
  formatearCantidad,
  importeLinea,
  totalCarrito,
  normalizarPromocion,
  TIPOS_UNIDAD_COMPRA,
  PRESENTACIONES,
  detalleProducto,
  type ItemCarrito,
  type ProductoCarrito,
  type PromocionActiva,
} from './model'
import { QuickProductDialog } from './QuickProductDialog'

const ATAJOS_GRAMOS = [
  { etiqueta: '250 g', gramos: 250 },
  { etiqueta: '500 g', gramos: 500 },
  { etiqueta: '1 kg', gramos: 1000 },
]

/** Misma regla que `_is_probable_barcode`: >=5 caracteres alfanuméricos. */
function esCodigoEscaneable(texto: string): boolean {
  const compacto = (texto ?? '').replace(/[^\p{L}\p{N}]/gu, '')
  return compacto.length >= 5
}

function LecturaBascula({ maximo, aplicar }: { maximo?: number; aplicar: (gramos: number) => void }) {
  const [activa, activar] = useState(false)
  const [unidad, elegir] = useState('kg')
  const [texto, leer] = useState('')
  const [error, avisar] = useState('')

  function cerrar() {
    leer('')
    avisar('')
    activar(false)
  }

  function usarPeso() {
    // Solo lecturas positivas terminadas. Rechazar pesos inestables y fracciones de gramo.
    const captura = /^(?:ST,\s*(?:GS|NT),\s*)?\+?\s*(\d{1,9})(?:[.,](\d{1,3}))?\s*(kg|g)?$/i.exec(texto.trim())
    if (!captura) return avisar('Revisa el peso y la unidad de la báscula.')
    const milesimas = Number(captura[1]) * 1000 + Number((captura[2] || '').padEnd(3, '0'))
    const gramos = (captura[3] || unidad).toLowerCase() === 'kg' ? milesimas : milesimas / 1000
    if (!Number.isInteger(gramos) || gramos <= 0 || gramos > 2147483647) return avisar('El peso debe representar gramos enteros positivos.')
    if (maximo !== undefined && gramos > maximo) return avisar('El peso supera las existencias disponibles.')
    aplicar(gramos)
    cerrar()
  }

  if (!activa) return <button type="button" className="btn btn-ghost !text-xs" onClick={() => activar(true)}>Leer báscula</button>
  return <div className="w-full space-y-2 text-xs">
    <p>Báscula USB en modo teclado. Si envía el peso sin unidad, elige la que usa el equipo.</p>
    <div className="flex flex-wrap items-center gap-2">
      <select aria-label="Unidad sin sufijo" className="input !w-20" value={unidad} onChange={e => elegir(e.target.value)}>
        <option>kg</option><option>g</option>
      </select>
      <input autoFocus aria-label="Peso de báscula" className="input !w-40" placeholder="0.625 kg" value={texto}
        required maxLength={40} ref={campo => campo?.setCustomValidity('Aplica el peso o cancela la lectura antes de continuar.')}
        onChange={e => { leer(e.target.value); avisar('') }}
        onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); usarPeso() } }} />
      <button type="button" className="btn btn-primary" onClick={usarPeso}>Aplicar peso</button>
      <button type="button" className="btn btn-ghost" onClick={cerrar}>Cancelar lectura</button>
    </div>
    {error && <p role="alert" className="text-rose-700">{error}</p>}
  </div>
}

interface CartPanelProps {
  productos: ProductoCarrito[]
  cargando: boolean
  error: string
  items: ItemCarrito[]
  esCompra: boolean
  onAgregar: (producto: ProductoCarrito) => void
  onCambiarCantidad: (idProducto: number, cantidad: number) => void
  onCambiarPrecio: (idProducto: number, precio: number) => void
  onCambiarTipoUnidad: (idProducto: number, tipo: string, piezasPorUnidad: number) => void
  onQuitar: (idProducto: number) => void
  onVaciar: () => void
  /** El servidor recalcula el descuento; aquí solo se refleja en el carrito. */
  onPromocion: (idProducto: number, promo: PromocionActiva | null) => void
  /** Opcional: recarga el catálogo después de un alta rápida. */
  onRecargarProductos?: () => void
  /** Cambia tras guardar: limpia la búsqueda y reenfoca el lector (like `_reset_capture_after_save`). */
  recepcionPorLector?: boolean
  resetKey?: number
  puntos?: number
}

export function CartPanel({
  productos,
  cargando,
  error,
  items,
  esCompra,
  onAgregar,
  onCambiarCantidad,
  onCambiarPrecio,
  onCambiarTipoUnidad,
  onQuitar,
  onVaciar,
  onPromocion,
  onRecargarProductos,
  recepcionPorLector = false,
  resetKey = 0,
  puntos = 0,
}: CartPanelProps) {
  const auth = useAuthOpcional()
  const favoritos = useApi<number[]>(esCompra ? null : '/api/ventas/favoritos')
  const marcar = useAccion()
  const accesos = (favoritos.data ?? []).map(id => productos.find(p => p.id === id))
    .filter((p): p is ProductoCarrito => !!p)
  function alternar(id: number) {
    void marcar.ejecutar(async () => {
      await client.put('/api/ventas/favoritos/' + id, null, { params: { marcado: !favoritos.data?.includes(id) } })
      favoritos.reload()
    })
  }
  const rol = String(auth?.user?.rol ?? '').trim().toUpperCase()
  const puedeEditarPrecio = rol === 'DUENO' || rol === 'SUPERVISOR'
  const [busqueda, setBusqueda] = useState('')
  const [codigoAltaRapida, setCodigoAltaRapida] = useState<string | null>(null)
  const [mensajeEscaneo, setMensajeEscaneo] = useState('')
  const busquedaRef = useRef<HTMLInputElement>(null)
  const promosSolicitadas = useRef<Map<number, string>>(new Map())
  // Dedupe del lector: se ignora el mismo código durante 0.80 s.
  const ultimoEscaneo = useRef<{ codigo: string; tiempo: number }>({ codigo: '', tiempo: 0 })
  // La lectura se agenda 180 ms después de escribir el código.
  const temporizadorEscaneo = useRef<number | null>(null)

  const productosFiltrados = useMemo(() => {
    const aguja = busqueda.trim().toLowerCase()
    if (!aguja) return productos
    return productos.filter(
      (producto) =>
        producto.nombre.toLowerCase().includes(aguja) ||
        producto.codigoBarras.toLowerCase().includes(aguja) ||
        producto.marca.toLowerCase().includes(aguja) ||
        String(producto.id).includes(aguja),
    )
  }, [productos, busqueda])

  function cancelarEscaneo() {
    if (temporizadorEscaneo.current !== null) {
      window.clearTimeout(temporizadorEscaneo.current)
      temporizadorEscaneo.current = null
    }
  }

  // Tras guardar se limpia la captura y se devuelve el foco al lector.
  useEffect(() => {
    if (!resetKey) return
    cancelarEscaneo()
    setBusqueda('')
    setMensajeEscaneo('')
    busquedaRef.current?.focus()
    busquedaRef.current?.select()
  }, [resetKey])

  useEffect(() => cancelarEscaneo, [])

  function enfocarLector() {
    busquedaRef.current?.focus()
    busquedaRef.current?.select()
  }

  /** Agrega el producto y limpia la búsqueda. */
  function agregarYEnfocar(producto: ProductoCarrito) {
    onAgregar(producto)
    setBusqueda('')
    setMensajeEscaneo('')
    ultimoEscaneo.current = {
      codigo: producto.codigoBarras.trim(),
      tiempo: Date.now(),
    }
    enfocarLector()
  }

  /**
   * Lectura del escáner: con Enter se aplica la misma regla que `_handle_product_lookup`
   * (buscar código, alta rápida, único resultado); en modo automático (sin Enter)
   * sólo se agrega cuando el código exacto existe, como `_handle_scanner_auto_lookup`.
   */
  function procesarLectura(consulta: string, automatico: boolean) {
    const texto = consulta.trim()
    if (!texto) return
    const ahora = Date.now()
    const ultimo = ultimoEscaneo.current
    if (
      !recepcionPorLector && ultimo.codigo.toLowerCase() === texto.toLowerCase() &&
      ahora - ultimo.tiempo < 800
    ) {
      return
    }
    const porCodigo = productos.find(
      (producto) => producto.codigoBarras.trim().toLowerCase() === texto.toLowerCase(),
    )
    if (porCodigo) {
      agregarYEnfocar(porCodigo)
      return
    }
    if (automatico) return
    if (!esCompra && puedeEditarPrecio && esCodigoEscaneable(texto)) {
      setCodigoAltaRapida(texto)
      return
    }
    if (!recepcionPorLector && productosFiltrados.length === 1) {
      agregarYEnfocar(productosFiltrados[0])
      return
    }
    setMensajeEscaneo(
      esCompra
        ? 'No encontré un producto con ese código de barras.'
        : puedeEditarPrecio
          ? 'No encontré un producto. Si es nuevo, usa «Dar de alta producto».'
          : 'No encontré un producto. Pide al DUENO o a un SUPERVISOR que lo dé de alta.',
    )
  }

  function cambiarBusqueda(valor: string) {
    setBusqueda(valor)
    if (mensajeEscaneo) setMensajeEscaneo('')
    cancelarEscaneo()
    if (esCodigoEscaneable(valor)) {
      temporizadorEscaneo.current = window.setTimeout(() => {
        temporizadorEscaneo.current = null
        procesarLectura(valor, true)
      }, 180)
    }
  }

  /** Enter del lector (o del usuario): agrega, abre alta rápida o avisa. */
  function manejarEnterBusqueda(evento: KeyboardEvent<HTMLInputElement>) {
    if (evento.key !== 'Enter') return
    evento.preventDefault()
    cancelarEscaneo()
    procesarLectura(busqueda, false)
  }

  function vaciarCarrito() {
    if (items.length === 0) return
    // Se pide confirmación antes de vaciar el carrito.
    if (window.confirm('¿Vaciar el carrito? Se quitarán todos los productos capturados.')) {
      onVaciar()
      enfocarLector()
    }
  }

  const [minuto, actualizarMinuto] = useState(() => Math.floor(Date.now() / 60000))
  const conVenta = !esCompra && items.length > 0
  useEffect(() => {
    if (!conVenta) return
    const temporizador = window.setTimeout(() => actualizarMinuto(Math.floor(Date.now() / 60000)),
      60050 - Date.now() % 60000)
    return () => window.clearTimeout(temporizador)
  }, [conVenta, minuto])

  // Al agregar o cambiar cantidad/precio se consulta la mejor promo vigente.
  // El servidor vuelve a validarla al guardar: aquí sólo se muestra.
  useEffect(() => {
    if (esCompra) return
    const vigentes = new Set<number>()
    items.forEach((item) => {
      vigentes.add(item.idProducto)
      const clave = `${minuto}|${item.cantidad}|${item.precio}|${item.esGranel ? 'g' : 'p'}|${item.unidadMedida}`
      if (promosSolicitadas.current.get(item.idProducto) === clave) return
      promosSolicitadas.current.set(item.idProducto, clave)
      client
        .get<PromocionActiva>('/api/ventas/promociones-activas', {
          params: {
            ...detalleProducto(item),
            precio: item.precio,
            unidad: item.esGranel ? 'granel' : item.unidadMedida,
          },
        })
        .then(({ data }) => {
          if (promosSolicitadas.current.get(item.idProducto) === clave) {
            onPromocion(item.idProducto, normalizarPromocion(data))
          }
        })
        .catch(() => {
          if (promosSolicitadas.current.get(item.idProducto) === clave) {
            onPromocion(item.idProducto, null)
          }
        })
    })
    promosSolicitadas.current.forEach((_clave, idProducto) => {
      if (!vigentes.has(idProducto)) promosSolicitadas.current.delete(idProducto)
    })
  }, [items, esCompra, onPromocion, minuto])

  const total = totalCarrito(items)
  const piezas = items
    .filter((item) => !item.esGranel)
    .reduce((suma, item) => suma + item.cantidad * item.piezasPorUnidad, 0)
  const gramos = items
    .filter((item) => item.esGranel)
    .reduce((suma, item) => suma + item.cantidad, 0)
  const resumenUnidades = [
    piezas > 0 ? `${piezas} pzas` : '',
    gramos > 0 ? formatearCantidad(gramos, 'granel') : '',
  ]
    .filter(Boolean)
    .join(' · ')

  return (
    <div className="grid gap-5 lg:grid-cols-2">
      {/* Catálogo de productos */}
      <div className="flex min-h-0 flex-col">
        <label className="label" htmlFor="buscar-producto-carrito">
          Buscar producto
        </label>
        <div className="relative">
          <Search className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            ref={busquedaRef}
            id="buscar-producto-carrito"
            className="input input--icono pl-9"
            placeholder="Nombre, código de barras, marca o ID… (Enter para agregar)"
            value={busqueda}
            onChange={(event) => cambiarBusqueda(event.target.value)}
            onKeyDown={manejarEnterBusqueda}
            autoFocus
          />
        </div>
        <p className="mt-1 text-xs text-slate-500">
          {productos.length.toLocaleString('es-MX')} productos disponibles · Enter agrega el código leído
        </p>
        {!esCompra && accesos.length > 0 && <div className="my-2 flex flex-wrap gap-1" aria-label="Mis favoritos">
          {accesos.map(p => <button type="button" className="btn btn-ghost max-w-48 !py-1 !text-xs"
            key={p.id} title={p.nombre + ' · ' + dinero(p.precioVenta)} disabled={p.stock <= 0}
            onClick={() => agregarYEnfocar(p)}><Star className="h-3 w-3 shrink-0 fill-amber-400" />
            <span className="truncate">{p.nombre}</span></button>)}
        </div>}
        {(marcar.error || favoritos.error) && <p role="alert">{marcar.error || favoritos.error}</p>}
        {mensajeEscaneo && (
          <p role="status" className="mt-1 text-xs font-semibold text-amber-700">
            {mensajeEscaneo}
          </p>
        )}

        <div className="scroll-thin mt-3 max-h-72 overflow-y-auto rounded-xl border border-slate-200">
          {cargando ? (
            <p className="p-6 text-center text-sm text-slate-500">Cargando productos…</p>
          ) : error ? (
            <p className="p-6 text-center text-sm text-rose-600">No se pudieron cargar los productos: {error}</p>
          ) : productosFiltrados.length === 0 ? (
            <div className="p-6 text-center">
              <p className="text-sm text-slate-500">No se encontraron productos.</p>
              {!esCompra && puedeEditarPrecio && esCodigoEscaneable(busqueda) && (
                <button
                  type="button"
                  className="btn btn-ghost mt-3 !py-1.5 !text-xs"
                  onClick={() => setCodigoAltaRapida(busqueda.trim())}
                >
                  <Plus className="h-4 w-4" /> Dar de alta producto
                </button>
              )}
            </div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {productosFiltrados.map((producto) => {
                const sinStock = !esCompra && producto.stock <= 0
                return (
                  <li key={producto.id} className="flex items-center gap-3 px-3 py-2.5">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-sm font-semibold text-ink-900">{producto.nombre}</p>
                      <p className="truncate text-xs text-slate-500">
                        {producto.marca && <>Marca {producto.marca} · </>}
                        {producto.codigoBarras && <>Cód. {producto.codigoBarras} · </>}
                        {esCompra
                          ? producto.unidadMedida
                          : producto.esGranel
                            ? `Disponible: ${formatearCantidad(producto.stock, 'granel')}`
                            : `${producto.stock} ${producto.unidadMedida} disponibles`}
                      </p>
                    </div>
                    {!esCompra && (
                      <span className="whitespace-nowrap text-sm font-bold text-brand-700">
                        {dinero(producto.precioVenta)}{producto.esGranel && <small className="font-normal">/kg</small>}
                      </span>
                    )}
                    {!esCompra && <button type="button" aria-label={'Favorito · ' + producto.nombre}
                      aria-pressed={favoritos.data?.includes(producto.id) ?? false}
                      title="Mis favoritos · se conservan los 12 últimos" disabled={marcar.ocupado || favoritos.loading || !favoritos.data}
                      className="btn btn-ghost !p-2" onClick={() => alternar(producto.id)}>
                      <Star className={'h-4 w-4 ' + (favoritos.data?.includes(producto.id) ? 'fill-amber-400' : '')} />
                    </button>}
                    <button
                      type="button"
                      className="btn btn-ghost !px-2 !py-1.5"
                      disabled={sinStock}
                      onClick={() => agregarYEnfocar(producto)}
                      aria-label={`Agregar ${producto.nombre}`}
                      title={sinStock ? 'Sin existencias' : 'Agregar al carrito'}
                    >
                      <Plus className="h-4 w-4" />
                    </button>
                  </li>
                )
              })}
            </ul>
          )}
        </div>
      </div>

      {/* Carrito */}
      <div className="flex min-h-0 flex-col">
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs font-bold uppercase tracking-wider text-ink-400">
            Artículos ({items.length})
          </span>
          {items.length > 0 && (
            <button
              type="button"
              className="text-xs font-semibold text-rose-600 hover:underline"
              onClick={vaciarCarrito}
              title="Pide confirmación antes de vaciar"
            >
              Vaciar carrito
            </button>
          )}
        </div>

        {items.length === 0 ? (
          <div className="mt-3 flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-200 py-10 text-center">
            <ShoppingCart className="h-8 w-8 text-slate-300" />
            <p className="text-sm text-slate-500">Agrega productos para comenzar</p>
          </div>
        ) : (
          <div className="scroll-thin mt-3 max-h-72 space-y-2 overflow-y-auto pr-1">
            {items.map((item) => {
              const tarifa = !esCompra && !item.esGranel ? productos.find(p => p.id === item.idProducto) : undefined
              const excedeStock = !esCompra && item.cantidad > item.stock
              const paquete = esCompra && !item.esGranel && PRESENTACIONES.includes(item.tipoUnidadCompra)
              const importe = importeLinea(
                item.cantidad,
                item.unidadMedida,
                item.precio,
                item.descuentoAplicado,
                item.esGranel,
              )
              const valorPromo = !item.promoTipo
                ? '—'
                : item.promoTipo === 'PORCENTAJE'
                  ? `${item.promoValor}%`
                  : item.promoTipo === 'FIJO'
                    ? dinero(item.promoValor)
                    : item.promoTipo.toLowerCase()
              return (
                <div
                  key={item.idProducto}
                  className="rounded-xl border border-slate-200 p-3"
                  title="Doble clic para editar la cantidad"
                  onDoubleClick={(evento) => {
                    // En la web el campo ya es editable, así que solo lo enfocamos.
                    const entrada = evento.currentTarget.querySelector<HTMLInputElement>(
                      `input[id="cantidad-${item.idProducto}"]`,
                    )
                    entrada?.focus()
                    entrada?.select()
                  }}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-ink-900">{item.nombre}</p>
                      <p className="text-xs text-slate-500">
                        {item.marca && <>Marca {item.marca} · </>}
                        {item.esGranel
                          ? `${formatearCantidad(item.cantidad, item.unidadMedida, true)} · Precio por kg`
                          : item.unidadMedida}
                        {!esCompra && !item.esGranel && ` · ${item.stock} disponibles`}
                      </p>
                    </div>
                    <button
                      type="button"
                      className="rounded-lg p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                      onClick={() => onQuitar(item.idProducto)}
                      aria-label={`Quitar ${item.nombre}`}
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>

                  {tarifa && !!(tarifa.minimo || tarifa.caja || tarifa.paquete) && <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                    {[['Paquete', tarifa.paquete], ['Caja', tarifa.caja]].map(([nombre, valor]) => {
                      const n = Number(valor)
                      if (!n) return null
                      return <button type="button" className="btn btn-ghost !py-1 !text-xs" key={nombre}
                        disabled={item.stock < n} onClick={() => onCambiarCantidad(item.idProducto, n)}>{nombre} · {n} piezas</button>
                    })}
                    {!!tarifa.minimo && <span>Mayoreo · {dinero(tarifa.mayoreo)} c/u desde {tarifa.minimo} piezas</span>}
                  </div>}
                  {excedeStock && (
                    <p className="mt-1 text-xs font-semibold text-rose-600">
                      Stock insuficiente: solo hay {item.stock}
                    </p>
                  )}

                  <div className="mt-2 grid grid-cols-3 gap-2">
                    <div>
                      <label className="label" htmlFor={`cantidad-${item.idProducto}`}>
                        {item.esGranel ? 'Gramos' : 'Cant.'}
                      </label>
                      <input
                        id={`cantidad-${item.idProducto}`}
                        type="number"
                        min="1"
                        step="1"
                        max={esCompra ? undefined : item.stock}
                        className="input !px-2 !py-1.5"
                        value={item.cantidad}
                        onChange={(event) => onCambiarCantidad(item.idProducto, Number(event.target.value))}
                      />
                      {item.esGranel && !esCompra && (
                        <p className="mt-1 text-[11px] text-slate-500">
                          Disponible: {formatearCantidad(item.stock, item.unidadMedida, true)}
                        </p>
                      )}
                    </div>
                    <div>
                      <label className="label" htmlFor={`precio-${item.idProducto}`}>
                        {esCompra ? item.esGranel ? 'Costo/kg' : paquete ? 'Costo/' + item.tipoUnidadCompra : 'Costo' : item.esGranel ? 'Precio/kg' : 'Precio'}
                      </label>
                      <input
                        id={`precio-${item.idProducto}`}
                        type="number"
                        min="0"
                        step={esCompra ? '0.000001' : '0.01'}
                        className="input !px-2 !py-1.5"
                        value={item.precio}
                        max={!esCompra && !puedeEditarPrecio ? productos.find(p => p.id === item.idProducto)?.precioVenta : undefined}
                        title={!esCompra && !puedeEditarPrecio
                          ? 'Para aplicar un descuento necesitas el PIN de un supervisor'
                          : undefined}
                        onChange={(event) => onCambiarPrecio(item.idProducto, Number(event.target.value))}
                      />
                    </div>
                    {esCompra ? (
                      <div>
                        <label className="label" htmlFor={`unidad-${item.idProducto}`}>Unidad</label>
                        <select
                          id={`unidad-${item.idProducto}`}
                          className="input !px-2 !py-1.5"
                          value={item.tipoUnidadCompra}
                          disabled={item.esGranel}
                          onChange={(event) => {
                            const tipo = event.target.value
                            onCambiarTipoUnidad(item.idProducto, tipo, tipo === 'docena' ? 12 : PRESENTACIONES.includes(tipo) ? 0 : 1)
                          }}
                        >
                          {TIPOS_UNIDAD_COMPRA.map((unidad) => (
                            <option key={unidad} value={unidad}>{unidad}</option>
                          ))}
                        </select>
                      </div>
                    ) : (
                      <div>
                        <span className="label">Subtotal</span>
                        <div className="flex h-[37px] items-center text-sm font-bold tabular-nums text-brand-700">
                          {dinero(importe)}
                        </div>
                      </div>
                    )}
                  </div>

                  {paquete && <div className="mt-3 flex items-end gap-3">
                    <label className="max-w-40"><span className="label">Piezas por {item.tipoUnidadCompra}</span>
                      <input className="input" type="number" min={1} max={99999} step={1}
                        disabled={item.tipoUnidadCompra === 'docena'} value={item.piezasPorUnidad || ''}
                        onChange={e => onCambiarTipoUnidad(item.idProducto, item.tipoUnidadCompra, Number(e.target.value))} />
                    </label>
                    {item.piezasPorUnidad > 0 && <p className="text-sm">
                      Entran {item.cantidad * item.piezasPorUnidad} piezas · {dinero(item.precio / item.piezasPorUnidad)} por pieza
                    </p>}
                  </div>}
                  {esCompra && <div className="mt-3 grid grid-cols-2 gap-2">
                    <label><span className="label">Lote (opcional)</span>
                      <input name={'lote-' + item.idProducto} maxLength={60} className="input" />
                    </label>
                    <label><span className="label">Caducidad del lote</span>
                      <input name={'caducidad-' + item.idProducto} type="date" className="input" />
                    </label>
                  </div>}
                  {/* "Importe" se muestra también en compras. */}
                  {esCompra && (
                    <p className="mt-2 text-right text-xs font-semibold text-brand-700">
                      Importe: {dinero(importe)}
                    </p>
                  )}

                  {/* Atajos de gramos en ventas y compras. */}
                  {item.esGranel && (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <span className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                        Atajos
                      </span>
                      <LecturaBascula maximo={esCompra ? undefined : item.stock}
                        aplicar={gramos => onCambiarCantidad(item.idProducto, gramos)} />
                      {ATAJOS_GRAMOS.map((atajo) => (
                        <button
                          key={atajo.gramos}
                          type="button"
                          className="btn btn-ghost !px-2 !py-1 !text-xs"
                          // Compras no se limitan por stock.
                          disabled={!esCompra && item.stock <= 0}
                          onClick={() =>
                            onCambiarCantidad(
                              item.idProducto,
                              esCompra ? atajo.gramos : Math.min(atajo.gramos, item.stock),
                            )
                          }
                        >
                          {atajo.etiqueta}
                        </button>
                      ))}
                    </div>
                  )}

                  {!esCompra && (
                    <div className="mt-2 grid grid-cols-3 gap-2 rounded-lg bg-slate-50 px-2 py-2 text-xs">
                      <div className="min-w-0">
                        <span className="block text-[10px] font-bold uppercase tracking-wide text-slate-400">
                          Promo
                        </span>
                        <span className="block truncate font-semibold text-ink-900" title={item.promoNombre}>
                          {item.promoNombre || '—'}
                        </span>
                      </div>
                      <div>
                        <span className="block text-[10px] font-bold uppercase tracking-wide text-slate-400">
                          Valor promo
                        </span>
                        <span className="block font-semibold text-ink-900">{valorPromo}</span>
                      </div>
                      <div>
                        <span className="block text-[10px] font-bold uppercase tracking-wide text-slate-400">
                          Ahorro
                        </span>
                        <span className="block font-bold tabular-nums text-emerald-700">
                          {dinero(item.descuentoAplicado)}
                        </span>
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}

        <div className="mt-auto flex items-end justify-between gap-3 border-t border-slate-100 pt-3">
          <div>
            <p className="flex items-center gap-1.5 text-xs text-slate-500">
              <PackageSearch className="h-3.5 w-3.5" /> {resumenUnidades || '0 pzas'}
            </p>
            <p className="text-xs font-semibold text-slate-600">{puntos ? 'Subtotal antes del monedero' : 'Total del carrito'}</p>
          </div>
          <span className="text-xl font-extrabold tabular-nums text-ink-900">{dinero(total)}</span>
        </div>
      </div>

      {codigoAltaRapida !== null && (
        <QuickProductDialog
          codigoBarras={codigoAltaRapida}
          onCerrar={() => {
            setCodigoAltaRapida(null)
            // El foco vuelve al escáner al cancelar.
            enfocarLector()
          }}
          onCreado={(producto) => {
            agregarYEnfocar(producto)
            onRecargarProductos?.()
          }}
        />
      )}
    </div>
  )
}

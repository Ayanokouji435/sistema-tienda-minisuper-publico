import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
  type ReactNode,
} from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  CheckCircle2,
  Download,
  FileSearch,
  FileSpreadsheet,
  FileUp,
  Plus,
  Receipt,
  RefreshCw,
  X,
} from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { tienePermiso } from '../components/layout/AppShell'
import { imprimirTicket, ReceiptPrint, TicketHistorial } from '../components/ReceiptPrint'
import { CartPanel } from '../components/ventas/CartPanel'
import {
  costoInicialCompra,
  formatearCantidad,
  importeLinea,
  METODOS_PAGO,
  opcionesDesdeTabla,
  productosDesdeTabla,
  type CompraPayload,
  type ItemCarrito,
  type ProductoCarrito,
  type PromocionActiva,
  type RespuestaCompra,
  type RespuestaVenta,
  type VentaPayload,
} from '../components/ventas/model'
import { DataTable } from '../components/ui/DataTable'
import { SearchableSelect, type SearchableOption } from '../components/ui/SearchableSelect'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { TableData } from '../types'
import { descargarBlob, descargarCsv, dinero } from '../utils/csv'

/** Sólo fechas ISO reales: el backend hace CAST(? AS date) y rechazaría basura. */
function fechaDesdeQuery(valor: string | null): string {
  if (!valor || !/^\d{4}-\d{2}-\d{2}$/.test(valor)) return ''
  const [anio, mes, dia] = valor.split('-').map(Number)
  const fecha = new Date(Date.UTC(anio, mes - 1, dia))
  return fecha.getUTCFullYear() === anio &&
    fecha.getUTCMonth() === mes - 1 &&
    fecha.getUTCDate() === dia
    ? valor
    : ''
}

interface ModalProps {
  titulo: ReactNode
  onCerrar: () => void
  children: ReactNode
  ancho?: string
}

function Modal({ titulo, onCerrar, children, ancho = 'max-w-3xl' }: ModalProps) {
  useEffect(() => {
    const alPresionar = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape') onCerrar()
    }
    window.addEventListener('keydown', alPresionar)
    return () => window.removeEventListener('keydown', alPresionar)
  }, [onCerrar])

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-ink-900/50 p-4"
      onClick={onCerrar}
    >
      <div
        className={`card flex max-h-[90vh] w-full ${ancho} flex-col overflow-hidden`}
        role="dialog"
        aria-modal="true"
        aria-label={typeof titulo === 'string' ? titulo : 'Detalle'}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <h2 className="flex items-center gap-2 text-sm font-bold text-ink-900">{titulo}</h2>
          <button
            type="button"
            className="rounded-lg p-1.5 hover:bg-slate-100"
            onClick={onCerrar}
            aria-label="Cerrar"
          >
            <X className="h-5 w-5 text-slate-500" />
          </button>
        </header>
        <div className="scroll-thin min-h-0 overflow-y-auto">{children}</div>
      </div>
    </div>
  )
}

function OperacionPage({ tipo }: { tipo: 'ventas' | 'compras' }) {
  const esVenta = tipo === 'ventas'
  const esCompra = !esVenta
  const { user, bdConectada } = useAuth()
  const puedeCrear = tienePermiso(user, esVenta ? 'puede_crear_ventas' : 'puede_crear_compras')
  const puedeVer = esCompra || tienePermiso(user, 'puede_ver_ventas')
  const puedeExportar = tienePermiso(user, 'puede_exportar_reportes')
  // El dashboard enlaza a /ventas?desde=...&hasta=... para «ventas de hoy».
  const [searchParams] = useSearchParams()
  const [desde, setDesde] = useState(() => fechaDesdeQuery(searchParams.get('desde')))
  const [hasta, setHasta] = useState(() => fechaDesdeQuery(searchParams.get('hasta')))
  // Un parámetro vacío rompería la consulta de fecha.
  // Si no vienen parámetros válidos se conservan los defaults de siempre.
  const desdeEfectivo = desde || '2020-01-01'
  const hastaEfectivo = hasta || '2030-12-31'
  const historial = useApi<TableData>(
    puedeVer ? `/api/${tipo}/historial?desde=${encodeURIComponent(desdeEfectivo)}` +
      `&hasta=${encodeURIComponent(hastaEfectivo)}` : null,
  )
  const [detalleId, setDetalleId] = useState<number | null>(null)
  const detalle = useApi<TableData>(detalleId ? `/api/${tipo}/${detalleId}/detalle` : null)
  const idKey = esVenta ? '_id_venta_real' : '_id_compra_real'

  const [modalAbierto, setModalAbierto] = useState(false)
  const productos = useApi<TableData>(modalAbierto ? '/api/ventas/productos-para-carrito' : null)
  const clientes = useApi<TableData>(esVenta && puedeCrear ? '/api/clientes/opciones' : null)
  const proveedores = useApi<TableData>(esCompra ? '/api/compras/proveedores-opciones' : null)

  const [items, setItems] = useState<ItemCarrito[]>([])
  const [idCliente, setIdCliente] = useState('')
  const [idProveedor, setIdProveedor] = useState('')
  const [metodoPago, setMetodoPago] = useState<string>('EFECTIVO')
  const [pagoRecibido, setPagoRecibido] = useState('')
  const [numeroFactura, setNumeroFactura] = useState('')
  const [nombreArchivoPdf, setNombreArchivoPdf] = useState('')
  const [subiendoPdf, setSubiendoPdf] = useState(false)
  const [errorPdf, setErrorPdf] = useState('')
  const [mensaje, setMensaje] = useState('')
  const [error, setError] = useState('')
  const [avisoImpresion, setAvisoImpresion] = useState('')
  const [guardando, setGuardando] = useState(false)
  const [idTicket, setIdTicket] = useState<number | null>(null)
  const [ticketAbierto, setTicketAbierto] = useState(false)
  const [resetClave, setResetClave] = useState(0)
  const [errorExportacion, setErrorExportacion] = useState('')
  const archivoPdfRef = useRef<HTMLInputElement>(null)
  // Descarta respuestas de subidas anteriores si el usuario cambia de archivo.
  const cargaPdfRef = useRef(0)

  const esEfectivo = esVenta && metodoPago === 'EFECTIVO'
  const listaProductos = productosDesdeTabla(productos.data)
  // En granel el precio es $/kg y la cantidad son gramos: nunca cantidad*precio.
  const total = items.reduce(
    (suma, item) =>
      suma +
      importeLinea(
        item.cantidad,
        item.unidadMedida,
        item.precio,
        item.descuentoAplicado,
        item.esGranel,
      ),
    0,
  )
  const cambio = Number(pagoRecibido || 0) - total
  const pagoInsuficiente = esEfectivo && pagoRecibido.trim() !== '' && cambio < 0

  const actualizarPromocion = useCallback((idProducto: number, promo: PromocionActiva) => {
    setItems((actuales) =>
      actuales.map((item) =>
        item.idProducto === idProducto
          ? {
              ...item,
              idPromocion: promo.id_promocion,
              promoNombre: promo.promo_nombre,
              promoTipo: promo.tipo,
              promoValor: promo.valor,
              descuentoAplicado: promo.descuento_aplicado,
            }
          : item,
      ),
    )
  }, [])

  function limpiarAdjunto() {
    cargaPdfRef.current += 1 // descarta una subida en curso
    setNumeroFactura('')
    setNombreArchivoPdf('')
    setErrorPdf('')
    setSubiendoPdf(false)
    if (archivoPdfRef.current) archivoPdfRef.current.value = ''
  }

  function limpiarFormulario() {
    setItems([])
    setIdCliente('')
    setIdProveedor('')
    setMetodoPago('EFECTIVO')
    setPagoRecibido('')
    limpiarAdjunto()
    setMensaje('')
    setError('')
    setAvisoImpresion('')
    setTicketAbierto(false)
    setIdTicket(null)
  }

  /**
   * El PDF se sube al servidor y su ruta absoluta se guarda en el campo de
   * factura; el navegador no expone rutas locales del archivo elegido.
   */
  async function subirFacturaPdf(evento: ChangeEvent<HTMLInputElement>) {
    const archivo = evento.target.files?.[0]
    evento.target.value = '' // permite volver a elegir el mismo archivo
    if (!archivo) return

    const idCarga = ++cargaPdfRef.current
    setSubiendoPdf(true)
    setErrorPdf('')
    setMensaje('')
    const datos = new FormData()
    datos.append('archivo', archivo)
    try {
      const respuesta = await client.post<{ ok: boolean; ruta: string; nombre: string }>(
        '/api/compras/factura-pdf',
        datos,
      )
      if (idCarga !== cargaPdfRef.current) return
      if (!respuesta.data?.ok || !respuesta.data.ruta) {
        throw new Error('El servidor no devolvió la ruta del PDF.')
      }
      // La ruta absoluta es lo que el SP de compras recibe en numero_factura.
      setNumeroFactura(respuesta.data.ruta)
      setNombreArchivoPdf(respuesta.data.nombre || archivo.name)
    } catch (err: unknown) {
      if (idCarga !== cargaPdfRef.current) return
      setErrorPdf(`No se pudo subir "${archivo.name}": ${errorMessage(err)}`)
    } finally {
      if (idCarga === cargaPdfRef.current) setSubiendoPdf(false)
    }
  }

  function abrirModal() {
    limpiarFormulario()
    setModalAbierto(true)
  }

  /** Exporta el historial de la operación a Excel. */
  async function exportarExcel() {
    setErrorExportacion('')
    try {
      const desdeValor = desdeEfectivo
      const hastaValor = hastaEfectivo
      const respuesta = await client.get<Blob>(`/api/exportes/${tipo}`, {
        params: { desde: desdeValor, hasta: hastaValor, formato: 'xlsx' },
        responseType: 'blob',
      })
      descargarBlob(respuesta.data, `${tipo}_${desdeValor}_${hastaValor}.xlsx`)
    } catch (err: unknown) {
      setErrorExportacion('No se pudo exportar a Excel: ' + errorMessage(err))
    }
  }

  function agregarProducto(producto: ProductoCarrito) {
    setError('')
    setMensaje('')
    setAvisoImpresion('')
    if (esVenta && producto.stock <= 0) {
      setError(`"${producto.nombre}" no tiene existencias disponibles.`)
      return
    }
    // En compras también se capturan gramos. El tope por stock aplica sólo a
    // ventas: comprar aumenta el inventario.
    const esGranel = producto.esGranel
    const cantidadInicial = esGranel
      ? esVenta
        ? Math.min(250, Math.max(1, producto.stock))
        : 250
      : 1
    setItems((actuales) => {
      const existente = actuales.find((item) => item.idProducto === producto.id)
      if (existente) {
        return actuales.map((item) =>
          item.idProducto === producto.id
            ? {
                ...item,
                cantidad: esVenta
                  ? Math.min(item.cantidad + cantidadInicial, producto.stock)
                  : item.cantidad + cantidadInicial,
              }
            : item,
        )
      }
      return [
        ...actuales,
        {
          idProducto: producto.id,
          nombre: producto.nombre,
          unidadMedida: producto.unidadMedida,
          esGranel,
          marca: producto.marca,
          cantidad: cantidadInicial,
          // Compras: costo sugerido del catálogo (precio_compra -> costo_promedio
          // -> precio_venta). El usuario puede editarlo.
          precio: esVenta ? producto.precioVenta : costoInicialCompra(producto),
          stock: producto.stock,
          tipoUnidadCompra: 'pieza',
          idPromocion: null,
          promoNombre: '',
          promoTipo: null,
          promoValor: 0,
          descuentoAplicado: 0,
        },
      ]
    })
  }

  function cambiarCantidad(idProducto: number, cantidad: number) {
    setItems((actuales) =>
      actuales.map((item) => {
        if (item.idProducto !== idProducto) return item
        if (!esVenta) return { ...item, cantidad: Math.max(0, cantidad) }
        const captura = item.esGranel ? Math.round(cantidad) : cantidad
        return { ...item, cantidad: Math.max(0, Math.min(captura, item.stock)) }
      }),
    )
  }

  function cambiarPrecio(idProducto: number, precio: number) {
    setItems((actuales) =>
      actuales.map((item) =>
        item.idProducto === idProducto ? { ...item, precio: Math.max(0, precio) } : item,
      ),
    )
  }

  function cambiarTipoUnidad(idProducto: number, tipo: string) {
    setItems((actuales) =>
      actuales.map((item) =>
        item.idProducto === idProducto ? { ...item, tipoUnidadCompra: tipo } : item,
      ),
    )
  }

  function quitar(idProducto: number) {
    setItems((actuales) => actuales.filter((item) => item.idProducto !== idProducto))
  }

  function validar(): string {
    if (items.length === 0) return 'Agrega al menos un producto al carrito.'
    for (const item of items) {
      if (!Number.isFinite(item.cantidad) || item.cantidad <= 0) {
        return `La cantidad de "${item.nombre}" debe ser mayor a 0.`
      }
      if (item.esGranel && !Number.isInteger(item.cantidad)) {
        return `La cantidad de "${item.nombre}" debe capturarse en gramos enteros.`
      }
      if (!Number.isFinite(item.precio) || item.precio <= 0) {
        return `El ${esVenta ? 'precio' : 'costo'} de "${item.nombre}" debe ser mayor a 0.`
      }
      // Stock en granel también se compara en gramos (la BD guarda gramos).
      if (esVenta && item.cantidad > item.stock) {
        const hay = item.esGranel
          ? formatearCantidad(item.stock, item.unidadMedida, true)
          : String(item.stock)
        const pide = item.esGranel
          ? formatearCantidad(item.cantidad, item.unidadMedida, true)
          : String(item.cantidad)
        return `Stock insuficiente de "${item.nombre}": solo hay ${hay}, intentas ${pide}.`
      }
    }
    if (esEfectivo) {
      const pago = Number(pagoRecibido)
      if (!pagoRecibido.trim() || !Number.isFinite(pago) || pago <= 0) {
        return 'Ingresa el pago recibido.'
      }
      if (pago < total) return `Pago insuficiente: faltan ${dinero(total - pago)}.`
    } else if (esCompra && !idProveedor) {
      return 'Selecciona un proveedor.'
    }
    return ''
  }

  async function enviar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault()
    // Evita cobrar dos veces si Enter/doble clic alcanza a disparar otro submit.
    if (guardando || bdConectada === false) return
    const problema = validar()
    if (problema) {
      setError(problema)
      setMensaje('')
      return
    }
    setError('')
    setMensaje('')
    setAvisoImpresion('')
    setGuardando(true)
    try {
      if (esVenta) {
        const payload: VentaPayload = {
          id_cliente: idCliente ? Number(idCliente) : null,
          metodo_pago: metodoPago,
          pago_recibido: esEfectivo ? Number(pagoRecibido) : null,
          detalle: items.map((item) => ({
            id_producto: item.idProducto,
            cantidad: item.cantidad,
            precio: item.precio,
            // El backend recalcula y sobrescribe promo/descuento en servidor.
            id_promocion: item.idPromocion,
            descuento_aplicado: item.descuentoAplicado,
          })),
        }
        const respuesta = await client.post<RespuestaVenta>('/api/ventas', payload)
        // El cambio se informa sólo en efectivo (el backend ya lo guardó en la venta).
        const cambiosTexto = esEfectivo ? ` Cambio: ${dinero(respuesta.data.cambio)}.` : ''
        setMensaje(
          `Venta #${respuesta.data.id_venta} registrada por ${dinero(respuesta.data.total)}.${cambiosTexto}`,
        )
        if (puedeVer) {
          setIdTicket(respuesta.data.id_venta)
          try {
            await imprimirTicket(respuesta.data.id_venta)
          } catch (err: unknown) {
            setAvisoImpresion(
              'La venta se guardó, pero no se pudo imprimir el ticket: ' +
                `${errorMessage(err)} Usa «Ver e imprimir ticket» para reintentar.`,
            )
          }
        }
      } else {
        const payload: CompraPayload = {
          id_proveedor: Number(idProveedor),
          numero_factura: numeroFactura.trim() || null,
          detalle: items.map((item) => ({
            id_producto: item.idProducto,
            cantidad: item.cantidad,
            costo: item.precio,
            tipo_unidad_compra: item.tipoUnidadCompra,
          })),
        }
        const respuesta = await client.post<RespuestaCompra>('/api/compras', payload)
        setMensaje(
          `Compra #${respuesta.data.id_compra} registrada por ${dinero(respuesta.data.total)}.`,
        )
      }
      setItems([])
      setPagoRecibido('')
      limpiarAdjunto()
      // Tras guardar, el proveedor vuelve a la opción vacía y el lector de
      // código de barras recupera el foco.
      if (esCompra) setIdProveedor('')
      setResetClave((clave) => clave + 1)
      historial.reload()
    } catch (err: unknown) {
      setError(errorMessage(err))
    } finally {
      setGuardando(false)
    }
  }

  if (historial.loading) return <LoadingState mensaje="Cargando historial…" />
  if (historial.error) return <ErrorState mensaje={historial.error} onRetry={historial.reload} />

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-brand-100 bg-brand-50/70 px-4 py-3 text-sm text-brand-800">
        <span className="flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          {puedeCrear ? (esVenta ? 'Registra una venta.' : 'Registra una compra.') : 'Consulta el historial de ventas.'}
        </span>
        {puedeCrear && (
          <button type="button" className="btn btn-primary whitespace-nowrap" onClick={abrirModal}>
            <Plus className="h-4 w-4" /> Nueva {esVenta ? 'venta' : 'compra'}
          </button>
        )}
      </div>

      {puedeVer && (
        <SectionCard
          titulo={esVenta ? 'Historial de ventas' : 'Historial de compras'}
          subtitulo="Haz clic en una fila para ver el detalle de los productos"
          acciones={
            <div className="flex flex-wrap items-center gap-2">
              <div>
                <label className="label" htmlFor="historial-desde">Desde</label>
                <input
                  id="historial-desde"
                  type="date"
                  className="input !w-auto !py-1.5"
                  value={desde}
                  onChange={(evento) => setDesde(evento.target.value)}
                />
              </div>
              <div>
                <label className="label" htmlFor="historial-hasta">Hasta</label>
                <input
                  id="historial-hasta"
                  type="date"
                  className="input !w-auto !py-1.5"
                  value={hasta}
                  onChange={(evento) => setHasta(evento.target.value)}
                />
              </div>
              <button type="button" className="btn btn-ghost whitespace-nowrap" onClick={() => historial.reload()}>
                <RefreshCw className="h-4 w-4" /> Actualizar
              </button>
              {puedeExportar && (
                <button type="button" className="btn btn-ghost whitespace-nowrap" onClick={exportarExcel}>
                  <FileSpreadsheet className="h-4 w-4" /> Exportar Excel
                </button>
              )}
              {puedeExportar && historial.data && (
                <button type="button" className="btn btn-ghost whitespace-nowrap" onClick={() => descargarCsv(historial.data!, tipo)}>
                  <Download className="h-4 w-4" /> Exportar CSV
                </button>
              )}
            </div>
          }
        >
          {errorExportacion && (
            <p role="alert" className="px-5 py-2 text-xs text-rose-600">
              {errorExportacion}
            </p>
          )}
          {historial.data && (
            <DataTable
              data={historial.data}
              pageSize={12}
              onRowClick={(fila) => {
                const indice = historial.data!.columns.indexOf(idKey)
                const id = Number(indice >= 0 ? fila[indice] : fila[0])
                if (id) setDetalleId(id)
              }}
            />
          )}
        </SectionCard>
      )}
      {detalleId !== null && (
        <Modal
          titulo={
            <span className="flex items-center gap-2">
              <FileSearch className="h-4 w-4 text-brand-600" />
              Detalle de {esVenta ? 'venta' : 'compra'} #{detalleId}
            </span>
          }
          onCerrar={() => setDetalleId(null)}
        >
          {detalle.loading ? (
            <LoadingState />
          ) : detalle.error ? (
            <ErrorState mensaje={detalle.error} />
          ) : detalle.data ? (
            <>
              <DataTable data={detalle.data} pageSize={8} />
              {esVenta && <TicketHistorial key={detalleId} idVenta={detalleId} />}
            </>
          ) : null}
        </Modal>
      )}

      {modalAbierto && (
        <Modal
          titulo={`Nueva ${esVenta ? 'venta' : 'compra'}`}
          onCerrar={() => setModalAbierto(false)}
          ancho="max-w-5xl"
        >
          <form onSubmit={enviar}>
            <div className="space-y-4 p-5">
              <div className="grid gap-4 sm:grid-cols-2">
                {esVenta ? (
                  <>
                    <div>
                      <label className="label" htmlFor="cliente-venta">Cliente</label>
                      <SearchableSelect
                        id="cliente-venta"
                        value={idCliente}
                        onChange={setIdCliente}
                        options={[
                          { value: '', label: 'Público general' },
                          ...opcionesDesdeTabla(clientes.data).map(
                            (cliente): SearchableOption => ({
                              value: String(cliente.id),
                              label: cliente.nombre,
                            }),
                          ),
                        ]}
                        placeholder="Público general"
                        invalid={Boolean(clientes.error)}
                        describedBy={clientes.error ? 'error-clientes' : undefined}
                        disabled={clientes.loading && !clientes.data}
                      />
                      {clientes.error && (
                        <p id="error-clientes" className="mt-1 text-xs text-rose-600">
                          Clientes: {clientes.error}
                        </p>
                      )}
                    </div>
                    <div>
                      <label className="label" htmlFor="metodo-pago">Método de pago</label>
                      <select
                        id="metodo-pago"
                        className="input"
                        value={metodoPago}
                        onChange={(evento) => setMetodoPago(evento.target.value)}
                      >
                        {METODOS_PAGO.map((metodo) => (
                          <option key={metodo.valor} value={metodo.valor}>{metodo.etiqueta}</option>
                        ))}
                      </select>
                    </div>
                    {esEfectivo ? (
                      <div>
                        <label className="label" htmlFor="pago-recibido">Pago recibido</label>
                        <input
                          id="pago-recibido"
                          type="number"
                          min="0"
                          step="0.01"
                          className="input"
                          placeholder="0.00"
                          value={pagoRecibido}
                          onChange={(evento) => setPagoRecibido(evento.target.value)}
                        />
                        <p
                          aria-live="polite"
                          className={`mt-1 text-xs ${pagoInsuficiente ? 'font-semibold text-rose-600' : 'text-slate-500'}`}
                        >
                          {pagoInsuficiente
                            ? `Pago insuficiente: faltan ${dinero(-cambio)}.`
                            : pagoRecibido.trim() !== ''
                              ? `Cambio: ${dinero(cambio)}`
                              : `Total a cobrar: ${dinero(total)}`}
                        </p>
                      </div>
                    ) : (
                      <div>
                        <span className="label">Pago recibido</span>
                        <p className="flex h-[42px] items-center text-sm text-slate-500">
                          No requerido ({metodoPago})
                        </p>
                        <p className="mt-1 text-xs text-slate-500">Total a cobrar: {dinero(total)}</p>
                      </div>
                    )}
                  </>
                ) : (
                  <>
                    <div>
                      <label className="label" htmlFor="proveedor-compra">Proveedor *</label>
                      <SearchableSelect
                        id="proveedor-compra"
                        value={idProveedor}
                        onChange={setIdProveedor}
                        options={opcionesDesdeTabla(proveedores.data).map(
                          (proveedor): SearchableOption => ({
                            value: String(proveedor.id),
                            label: proveedor.nombre,
                          }),
                        )}
                        placeholder="Selecciona un proveedor"
                        invalid={Boolean(proveedores.error)}
                        describedBy={proveedores.error ? 'error-proveedores' : undefined}
                        disabled={proveedores.loading && !proveedores.data}
                      />
                      {proveedores.error && (
                        <p id="error-proveedores" className="mt-1 text-xs text-rose-600">
                          Proveedores: {proveedores.error}
                        </p>
                      )}
                    </div>
                    <div>
                      <label className="label" htmlFor="numero-factura">Número de factura (opcional)</label>
                      <input
                        id="numero-factura"
                        className="input"
                        maxLength={500}
                        placeholder="Ej. A-1234 o la ruta del PDF adjunto"
                        value={numeroFactura}
                        onChange={(evento) => setNumeroFactura(evento.target.value)}
                      />
                      {/* El archivo se sube al servidor y se guarda su ruta
                          absoluta real en el campo de factura. */}
                      <input
                        ref={archivoPdfRef}
                        type="file"
                        accept="application/pdf,.pdf"
                        className="hidden"
                        aria-label="Seleccionar factura PDF"
                        onChange={subirFacturaPdf}
                      />
                      <div className="mt-1 flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          className="btn btn-ghost whitespace-nowrap !py-1.5 !text-xs"
                          onClick={() => archivoPdfRef.current?.click()}
                          disabled={subiendoPdf}
                          title="Sube un PDF; su ruta absoluta se guarda como número de factura"
                        >
                          <FileUp className="h-4 w-4" /> {subiendoPdf ? 'Subiendo…' : 'Adjuntar PDF'}
                        </button>
                        {nombreArchivoPdf && (
                          <>
                            <span
                              className="max-w-full truncate rounded-lg bg-brand-50 px-2 py-1 text-xs text-brand-700"
                              title={numeroFactura}
                            >
                              PDF: {nombreArchivoPdf}
                            </span>
                            <button
                              type="button"
                              className="rounded-lg px-2 py-1 text-xs text-slate-500 hover:bg-slate-100 hover:text-rose-600"
                              onClick={limpiarAdjunto}
                            >
                              Quitar
                            </button>
                          </>
                        )}
                      </div>
                      {errorPdf && (
                        <p role="alert" className="mt-1 text-xs text-rose-600">{errorPdf}</p>
                      )}
                      {nombreArchivoPdf && (
                        <p className="mt-1 text-xs text-slate-500">
                          Ruta absoluta guardada en «Número de factura». Puedes editarla manualmente.
                        </p>
                      )}
                    </div>
                  </>
                )}
              </div>

              <CartPanel
                productos={listaProductos}
                cargando={productos.loading}
                error={productos.error}
                items={items}
                esCompra={esCompra}
                onAgregar={agregarProducto}
                onCambiarCantidad={cambiarCantidad}
                onCambiarPrecio={cambiarPrecio}
                onCambiarTipoUnidad={cambiarTipoUnidad}
                onQuitar={quitar}
                onVaciar={() => setItems([])}
                onPromocion={actualizarPromocion}
                onRecargarProductos={productos.reload}
                resetKey={resetClave}
              />

              {error && (
                <p role="alert" className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700">
                  {error}
                </p>
              )}
              {mensaje && (
                <div className="rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
                  <p className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 shrink-0" /> {mensaje}
                  </p>
                  {esVenta && idTicket !== null && (
                    // Mismo endpoint que la impresión automática: /api/ventas/{id}/ticket.
                    <button
                      type="button"
                      className="btn btn-ghost whitespace-nowrap mt-2 !py-1.5"
                      onClick={() => setTicketAbierto(true)}
                    >
                      <Receipt className="h-4 w-4" />
                      Ver e imprimir ticket
                    </button>
                  )}
                </div>
              )}
              {avisoImpresion && (
                <p role="status" className="rounded-xl bg-amber-50 px-3 py-2 text-sm text-amber-800">
                  {avisoImpresion}
                </p>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-4">
                <span className="text-sm font-bold text-ink-900">Total: {dinero(total)}</span>
                <div className="flex flex-wrap items-center gap-2">
                  <button type="button" className="btn btn-ghost whitespace-nowrap" onClick={() => setModalAbierto(false)}>
                    Cerrar
                  </button>
                  <button type="submit" className="btn btn-primary whitespace-nowrap" disabled={guardando || items.length === 0 || bdConectada === false}>
                    {guardando ? 'Guardando…' : `Confirmar ${esVenta ? 'venta' : 'compra'}`}
                  </button>
                </div>
              </div>
            </div>
          </form>
        </Modal>
      )}

      {ticketAbierto && idTicket !== null && (
        <Modal titulo="Ticket de venta" onCerrar={() => setTicketAbierto(false)} ancho="max-w-lg">
          <div className="p-4">
            <ReceiptPrint idVenta={idTicket} />
          </div>
        </Modal>
      )}
    </>
  )
}

export function VentasPage() {
  return <OperacionPage tipo="ventas" />
}

export function ComprasPage() {
  return <OperacionPage tipo="compras" />
}

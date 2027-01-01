import { descargarArchivo } from '../api/descargas'
import { Modal } from '../components/ui/Modal'
import { fechaDesdeQuery, fechaHoraLocal } from '../utils/fechas'
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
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
} from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { tienePermiso } from '../components/layout/AppShell'
import { imprimirTicket, ReceiptPrint, TicketHistorial } from '../components/ReceiptPrint'
import { CartPanel } from '../components/ventas/CartPanel'
import { VistaCliente } from '../components/ventas/VistaCliente'
import { Devoluciones } from '../components/ventas/Devoluciones'
import { FacturaVenta } from '../components/ventas/FacturaVenta'
import { VerificarCobro, type Cobros } from '../components/ventas/Cobros'
import { CobroAutomatico, nombreProveedor, type Orden } from '../components/ventas/CobroAutomatico'
import {
  costoInicialCompra,
  formatearCantidad,
  totalCarrito,
  METODOS_PAGO,
  opcionesDesdeTabla,
  productosDesdeTabla,
  type CompraPayload,
  detalleProducto,
  type ItemCarrito,
  type ProductoCarrito,
  type PromocionActiva,
  type RespuestaCompra,
  type RespuestaVenta,
  type VentaPayload,
} from '../components/ventas/model'
import { DataTable } from '../components/ui/DataTable'
import { SearchableSelect, type SearchableOption } from '../components/ui/SearchableSelect'
import { ImportarFactura, Pedidos, pendiente, type Pedido, type FacturaXML } from '../components/ventas/Compras'
import { SectionCard } from '../components/ui/SectionCard'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { TableData } from '../types'
import { descargarCsv, dinero } from '../utils/csv'

function opcionesSelector(datos: TableData | null): SearchableOption[] {
  return opcionesDesdeTabla(datos).map(({ id, nombre }) => ({ value: String(id), label: nombre }))
}

interface ResultadoIntento {
  estado: 'REGISTRADA' | 'PAGADA' | 'PENDIENTE' | 'VENCIDA'
  orden: string | null
  suspendida: boolean
  id_venta: number | null
  total: number | null
  cambio: number | null
}

interface Suspendida {
  cotizado?: string | null
  id: string
  revision: number
  fecha: string
  nombre: string
  cliente: number | null
  detalle: { id_producto: number; cantidad: number }[]
}


function partida(producto: ProductoCarrito, cantidad: number, esVenta: boolean): ItemCarrito {
  return {
    idProducto: producto.id, nombre: producto.nombre, unidadMedida: producto.unidadMedida,
    esGranel: producto.esGranel, marca: producto.marca, cantidad,
    precio: esVenta ? producto.precioVenta : costoInicialCompra(producto),
    stock: producto.stock, tipoUnidadCompra: producto.esGranel ? 'kilogramo' : 'pieza', piezasPorUnidad: 1, idPromocion: null,
    promoNombre: '', promoTipo: null, promoValor: 0, descuentoAplicado: 0,
  }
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
  const cobros = useApi<Cobros>(modalAbierto && esVenta ? '/api/ventas/cobros' : null)
  const pendientes = useApi<Orden[]>(esVenta && puedeCrear ? '/api/ventas/cobros/pendientes' : null)
  const reembolsos = useApi<{ id_venta: number; proveedor: string; efectivo: number; electronico: number }[]>(
    esVenta && user?.rol === 'DUENO' ? '/api/ventas/reembolsos/pendientes' : null,
  )
  const [versionTicket, actualizarTicket] = useState(0)
  const recientes = useApi<(Orden & { estado: string; id_venta: number | null })[]>(
    esVenta && puedeCrear ? '/api/ventas/cobros/recientes' : null,
  )
  const suspendidas = useApi<Suspendida[]>(esVenta && puedeCrear ? '/api/ventas/suspendidas' : null)
  const [borrador, setBorrador] = useState(() => ({ id: String(crypto.randomUUID()), revision: 0 }))
  const [intentoCaja, nuevoIntento] = useState(() => crypto.randomUUID())
  const [porDescartar, setPorDescartar] = useState<Suspendida | null>(null)
  const [avisoCarrito, setAvisoCarrito] = useState('')
  const [orden, setOrden] = useState<Orden | null>(null)
  const hayPendientes = Boolean(pendientes.data?.length)
  useEffect(() => {
    if (!hayPendientes || orden) return
    const id = window.setInterval(() => {
      pendientes.reload()
      suspendidas.reload()
      recientes.reload()
      historial.reload()
    }, 15000)
    return () => window.clearInterval(id)
  }, [hayPendientes, orden, pendientes.reload, suspendidas.reload, recientes.reload, historial.reload])
  const clientes = useApi<TableData>(esVenta && puedeCrear ? '/api/clientes/opciones' : null)
  const proveedores = useApi<TableData>(esCompra ? '/api/compras/proveedores-opciones' : null)

  const [items, setItems] = useState<ItemCarrito[]>([])
  const [idCliente, setIdCliente] = useState('')
  const [canje, canjear] = useState('')
  const monedero = useApi<{ saldo: number; porcentaje: number }>(
    esVenta && modalAbierto && idCliente ? '/api/ventas/monedero/' + idCliente : null,
  )
  const pedidos = useApi<Pedido[]>(esCompra ? '/api/compras/pedidos' : null)
  const [porLectura, modoLectura] = useState(false)
  const [recepcion, recibir] = useState<Pedido | null>(null)
  const [crearPedido, programar] = useState(false)
  const [xml, vincular] = useState<FacturaXML | null>(null)
  const [idProveedor, setIdProveedor] = useState('')
  const [metodoPago, setMetodoPago] = useState<string>('EFECTIVO')
  const [apartar, reservar] = useState(false)
  const [pagoRecibido, setPagoRecibido] = useState('')
  const [parteEfectivo, setParteEfectivo] = useState('')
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
  const requierePin = esVenta && !['DUENO', 'SUPERVISOR'].includes(user?.rol ?? '') &&
    items.some(i => i.precio !== listaProductos.find(p => p.id === i.idProducto)?.precioVenta)
  // En granel el precio es $/kg y la cantidad son gramos: nunca cantidad*precio.
  const apartado = esEfectivo && apartar
  const permiteCanje = !apartado && esEfectivo && !!idCliente && ['DUENO','SUPERVISOR'].includes(user?.rol ?? '')
  const puntos = permiteCanje ? Number(canje) : 0
  const subtotal = totalCarrito(items)
  const total = (Math.round(subtotal * 100) - puntos) / 100
  const credito = esVenta && metodoPago === 'CREDITO'
  const electronico = esVenta && !esEfectivo && !credito
  const efectivoMixto = electronico ? Number(parteEfectivo) : 0
  const importeElectronico = (Math.round(total * 100) - Math.round(efectivoMixto * 100)) / 100
  const enTerminal = electronico && metodoPago === 'TARJETA' && cobros.data?.tarjeta === 'POINT'
  const automatico = electronico && (metodoPago === 'TARJETA'
    ? cobros.data?.tarjeta_automatica : cobros.data?.spei_automatico)
  const cobroListo = Boolean(cobros.data && importeElectronico > 0 && efectivoMixto >= 0 && items.every(i => i.promoLista) &&
    (metodoPago === 'TARJETA' ? cobros.data.tarjeta : cobros.data.transferencia))
  const cambio = (Math.round(Number(pagoRecibido) * 100) - Math.round(total * 100)) / 100
  const pagoInsuficiente = esEfectivo && pagoRecibido.trim() !== '' && cambio < 0

  const actualizarPromocion = useCallback((idProducto: number, promo: PromocionActiva | null) => {
    if (!promo) {
      setError('No se pudo verificar el precio final. Quita el producto y vuelve a agregarlo antes de cobrar.')
      return
    }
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
              promoLista: true,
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

  function limpiarCompra() {
    recibir(null)
    modoLectura(false)
    programar(false)
    vincular(null)
    setIdProveedor('')
  }

  function cargarOrden(id: number) {
    const pedido = pedidos.data?.find(p => p.id_pedido === id && pendiente(p))
    if (!pedido) return
    const lineas: ItemCarrito[] = []
    for (const d of pedido.detalle) {
      if (d.recibido === d.solicitado) continue
      const p = listaProductos.find(p => p.id === d.id_producto && p.unidadMedida === d.unidad)
      if (!p) return setError('Producto inactivo o unidad modificada · ' + d.nombre)
      lineas.push({ ...partida(p, d.solicitado - d.recibido, false), precio: d.costo })
    }
    setError('')
    recibir(pedido)
    setIdProveedor(String(pedido.id_proveedor))
    setItems(porLectura ? [] : lineas)
  }

  function limpiarFormulario() {
    canjear('')
    reservar(false)
    nuevoIntento(crypto.randomUUID())
    setBorrador({ id: crypto.randomUUID(), revision: 0 })
    setParteEfectivo('')
    setItems([])
    setIdCliente('')
    limpiarCompra()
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
    setAvisoCarrito('')
    limpiarFormulario()
    setModalAbierto(true)
  }

  useEffect(() => {
    if (!esVenta || !puedeCrear || guardando || orden || porDescartar || detalleId !== null) return
    const tecla = (e: KeyboardEvent) => {
      if (e.repeat || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return
      if (!modalAbierto && e.key === 'F2') {
        e.preventDefault()
        document.getElementById('nueva-venta')?.click()
      } else if (modalAbierto && document.querySelectorAll('[role="dialog"]').length === 1) {
        const id = { F3: 'buscar-producto-carrito', F6: 'metodo-pago', F8: 'pago-recibido' }[e.key]
        if (id && document.getElementById(id)) {
          e.preventDefault()
          document.getElementById(id)?.focus()
        }
      }
    }
    window.addEventListener('keydown', tecla)
    return () => window.removeEventListener('keydown', tecla)
  }, [esVenta, puedeCrear, guardando, orden, porDescartar, detalleId, modalAbierto])

  async function descargarCotizacion(id: string) {
    try {
      await descargarArchivo('/api/ventas/cotizaciones/' + id, 'Cotizacion-' + id.slice(0, 8) + '.pdf')
    } catch (e) {
      setAvisoCarrito('No se descargó el PDF. Puedes reintentarlo en Ventas suspendidas. ' + errorMessage(e))
    }
  }

  async function suspender(cotizar = false) {
    if (guardando || !items.length) return
    setGuardando(true)
    try {
      await client.post(cotizar ? '/api/ventas/cotizaciones' : '/api/ventas/suspendidas', {
        total: cotizar ? total : undefined,
        ...borrador, cliente: idCliente ? Number(idCliente) : null,
        detalle: items.map(detalleProducto),
      })
      setModalAbierto(false)
      limpiarFormulario()
      setAvisoCarrito(cotizar ? 'Cotización guardada. Puedes convertirla en venta desde esta lista.' :
        'Venta suspendida. No se cobró ni se descontaron existencias.')
      if (cotizar) await descargarCotizacion(borrador.id)
    } catch (e) {
      setError(errorMessage(e))
    } finally {
      suspendidas.reload()
      setGuardando(false)
    }
  }

  async function retomar(fila: Suspendida) {
    setGuardando(true)
    try {
      const { data } = await client.get<TableData>('/api/ventas/productos-para-carrito')
      const disponibles = productosDesdeTabla(data)
      const partidas = fila.detalle.map(i => {
        const producto = disponibles.find(p => p.id === i.id_producto)
        if (!producto) throw new Error('Un producto está inactivo. Revisa el catálogo antes de retomar.')
        return partida(producto, i.cantidad, true)
      })
      abrirModal()
      setBorrador({ id: fila.id, revision: fila.revision })
      setItems(partidas)
      setIdCliente(fila.cliente ? String(fila.cliente) : '')
    } catch (e) {
      setAvisoCarrito(errorMessage(e))
    } finally {
      setGuardando(false)
    }
  }

  async function descartar(fila: Suspendida) {
    setPorDescartar(null)
    setGuardando(true)
    try {
      await client.post('/api/ventas/suspendidas/descartar', { id: fila.id, revision: fila.revision })
      setAvisoCarrito('Carrito descartado.')
    } catch (e) {
      setAvisoCarrito(errorMessage(e))
    } finally {
      suspendidas.reload()
      setGuardando(false)
    }
  }

  /** Exporta el historial de la operación a Excel. */
  async function exportarExcel() {
    setErrorExportacion('')
    try {
      const params = new URLSearchParams({ desde: desdeEfectivo, hasta: hastaEfectivo, formato: 'xlsx' })
      await descargarArchivo(`/api/exportes/${tipo}?${params}`, `${tipo}_${desdeEfectivo}_${hastaEfectivo}.xlsx`)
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
    const pendienteOrden = recepcion?.detalle.find(d => d.id_producto === producto.id)
    if (recepcion) {
      const actual = items.find(i => i.idProducto === producto.id)
      if (!pendienteOrden || pendienteOrden.unidad !== producto.unidadMedida)
        return setError('Este producto o unidad no corresponde a la orden.')
      if (((actual?.cantidad ?? 0) + cantidadInicial) * (actual?.piezasPorUnidad ?? 1) > pendienteOrden.solicitado - pendienteOrden.recibido)
        return setError('La lectura supera lo pendiente de ' + producto.nombre + '. Revisa las cantidades.')
    }
    setItems((actuales) => {
      const existente = actuales.find((item) => item.idProducto === producto.id)
      if (existente) {
        if (esVenta && existente.cantidad >= producto.stock) return actuales
        return actuales.map((item) =>
          item.idProducto === producto.id
            ? {
                ...item,
                promoLista: false,
                cantidad: esVenta
                  ? Math.min(item.cantidad + cantidadInicial, producto.stock)
                  : item.cantidad + cantidadInicial,
              }
            : item,
        )
      }
      const nueva = partida(producto, cantidadInicial, esVenta)
      if (pendienteOrden) nueva.precio = pendienteOrden.costo
      return [...actuales, nueva]
    })
  }

  function cambiarCantidad(idProducto: number, cantidad: number) {
    setItems((actuales) =>
      actuales.map((item) => {
        if (item.idProducto !== idProducto) return item
        if (!esVenta) return { ...item, cantidad: Math.max(0, cantidad) }
        const captura = item.esGranel ? Math.round(cantidad) : cantidad
        const nueva = Math.max(0, Math.min(captura, item.stock))
        return nueva === item.cantidad ? item : { ...item, cantidad: nueva, promoLista: false }
      }),
    )
  }

  function cambiarPrecio(idProducto: number, precio: number) {
    setItems((actuales) =>
      actuales.map((item) =>
        item.idProducto === idProducto && item.precio !== Math.max(0, precio)
          ? { ...item, precio: Math.max(0, precio), promoLista: false } : item,
      ),
    )
  }

  function cambiarTipoUnidad(idProducto: number, tipo: string, piezasPorUnidad: number) {
    setItems((actuales) =>
      actuales.map((item) =>
        item.idProducto === idProducto ? {
          ...item, tipoUnidadCompra: tipo, piezasPorUnidad,
          precio: item.tipoUnidadCompra === tipo ? item.precio : 0,
        } : item,
      ),
    )
  }

  function quitar(idProducto: number) {
    setItems((actuales) => actuales.filter((item) => item.idProducto !== idProducto))
  }

  function validar(): string {
    if (puntos && (!Number.isInteger(puntos) || puntos < 0 || puntos > (monedero.data?.saldo ?? 0) || total <= 0)) {
      return 'Revisa los puntos disponibles y deja al menos un centavo por pagar.'
    }
    if (items.length === 0) return 'Agrega al menos un producto al carrito.'
    for (const item of items) {
      if (!Number.isFinite(item.cantidad) || item.cantidad <= 0) {
        return `La cantidad de "${item.nombre}" debe ser mayor a 0.`
      }
      if (!Number.isInteger(item.cantidad) || !Number.isInteger(item.piezasPorUnidad) || item.piezasPorUnidad < 1) {
        return `Revisa las cantidades enteras de "${item.nombre}".`
      }
      if (recepcion) {
        const linea = recepcion.detalle.find(d => d.id_producto === item.idProducto)
        if (!linea || item.cantidad * item.piezasPorUnidad > linea.solicitado - linea.recibido)
          return 'La cantidad de ' + item.nombre + ' supera lo pendiente en la orden.'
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
      if (apartado) {
        if (!idCliente) return 'Selecciona el cliente del apartado.'
        if (pago >= total) return 'Para apartar, el anticipo debe ser menor al total.'
        return ''
      }
      if (pago < total) return `Pago insuficiente: faltan ${dinero(total - pago)}.`
    } else if (credito && !idCliente) {
      return 'Selecciona un cliente con crédito autorizado en Finanzas.'
    } else if (electronico && (efectivoMixto < 0 || importeElectronico <= 0)) {
      return 'El efectivo debe ser menor que el total. Si cubre toda la venta, elige Efectivo.'
    } else if (electronico && !cobroListo) {
      return 'Comprueba el total y los datos del cobro.'
    } else if (esCompra && !idProveedor) {
      return 'Selecciona un proveedor.'
    }
    return ''
  }

  async function mostrarVenta(id: number, importe: number, cambio?: number) {
    const texto = cambio === undefined ? '' : ` Cambio: ${dinero(cambio)}.`
    setMensaje(`Venta #${id} registrada por ${dinero(importe)}.${texto}`)
    if (puedeVer) {
      setIdTicket(id)
      try {
        await imprimirTicket(id)
      } catch (err: unknown) {
        setAvisoImpresion(
          'La venta se guardó, pero no se pudo imprimir el ticket: ' +
            `${errorMessage(err)} Usa «Ver e imprimir ticket» para reintentar.`,
        )
      }
    }
  }

  function dejarPendiente() {
    setOrden(null)
    suspendidas.reload()
    pendientes.reload()
    recientes.reload()
    historial.reload()
  }

  async function pagoAprobado(id: number) {
    if (!orden) return
    const importe = orden.total + orden.efectivo_mixto
    dejarPendiente()
    abrirModal()
    setGuardando(true)
    try {
      await mostrarVenta(id, importe)
    } finally {
      setGuardando(false)
    }
  }

  async function recuperarIntento(mensajeError: string): Promise<boolean> {
    // La respuesta pudo perderse después de confirmar la transacción. Solo consultar.
    const resultado = await client.get<ResultadoIntento | null>('/api/ventas/intentos/' + intentoCaja)
      .catch(() => null)
    if (!resultado) {
      setError(mensajeError + ' No se pudo consultar el resultado. Revisa el historial y los cobros pendientes antes de cobrar de nuevo.')
      return true
    }
    const previo = resultado.data
    if (!previo) return false
    dejarPendiente()
    if (previo.id_venta && previo.total !== null) {
      limpiarFormulario()
      productos.refresh()
      cobros.refresh()
      await mostrarVenta(previo.id_venta, previo.total, previo.cambio ?? undefined)
    } else if (previo.estado === 'PENDIENTE') {
      setModalAbierto(false)
      limpiarFormulario()
      setAvisoCarrito('Hay una orden para esta venta. Usa Retomar cobro en la orden ' + previo.orden?.slice(-8) + '.')
    } else if (previo.estado === 'VENCIDA') {
      if (previo.suspendida) {
        setModalAbierto(false)
        limpiarFormulario()
        setAvisoCarrito(mensajeError + ' Recupera el carrito en Mis ventas suspendidas.')
      } else {
        nuevoIntento(crypto.randomUUID())
        setError(mensajeError + ' La orden se cerró sin registrar la venta.')
      }
    } else {
      setError('Revisa el estado de la venta antes de volver a cobrar.')
    }
    return true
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
        const formulario = new FormData(evento.currentTarget)
        if (apartado) {
          const res = await client.post('/api/reservas/apartados', {
            ...borrador, cliente: Number(idCliente), total, anticipo: pagoRecibido, vence: formulario.get('vence'),
            detalle: items.map(detalleProducto),
          })
          setModalAbierto(false)
          limpiarFormulario()
          setAvisoCarrito('Apartado #' + res.data.folio + ' guardado. Registra abonos y entrega en Apartados y envases.')
          return
        }
        const payload: VentaPayload = {
          puntos,
          ...(requierePin && { autorizacion: {
            usuario: String(formulario.get('supervisor') ?? ''),
            motivo: String(formulario.get('motivo_descuento') ?? ''),
            pin: String(formulario.get('pin_descuento') ?? ''),
          } }),
          carrito: borrador.revision ? borrador : undefined,
          intento_caja: intentoCaja,
          id_cliente: idCliente ? Number(idCliente) : null,
          metodo_pago: metodoPago,
          total_esperado: total,
          ...(electronico && {
            efectivo_mixto: efectivoMixto,
            efectivo_separado: formulario.has('efectivo_separado'),
            version_cobros: cobros.data?.version,
            referencia_pago: String(formulario.get('referencia_pago') ?? '').trim(),
            pago_verificado: formulario.has('pago_verificado'),
          }),
          pago_recibido: esEfectivo ? Number(pagoRecibido) : null,
          detalle: items.map((item) => ({
            ...detalleProducto(item),
            precio: item.precio,
            // El backend recalcula y sobrescribe promo/descuento en servidor.
            id_promocion: item.idPromocion,
            descuento_aplicado: item.descuentoAplicado,
          })),
        }
        const pin = evento.currentTarget.elements.namedItem('pin_descuento') as HTMLInputElement | null
        if (pin) pin.value = ''
        if (automatico) {
          const { data } = await client.post<Orden>('/api/ventas/cobros/automaticos', payload)
          setOrden(data)
          suspendidas.reload()
          setModalAbierto(false)
          limpiarFormulario()
          return
        }
        const { data } = await client.post<RespuestaVenta>('/api/ventas', payload)
        nuevoIntento(crypto.randomUUID())
        setBorrador({ id: crypto.randomUUID(), revision: 0 })
        suspendidas.reload()
        await mostrarVenta(data.id_venta, data.total, esEfectivo ? data.cambio : undefined)
      } else {
        const formulario = new FormData(evento.currentTarget)
        const payload: CompraPayload = {
          id_proveedor: Number(idProveedor),
          crear_pedido: crearPedido ? intentoCaja : undefined,
          recepcion: recepcion ? { pedido: recepcion.id_pedido, revision: recepcion.revision } : undefined,
          factura_xml: xml?.xml,
          a_credito: formulario.has('a_credito'),
          numero_factura: numeroFactura.trim() || null,
          detalle: items.map((item) => ({
            ...detalleProducto(item),
            costo: item.precio,
            tipo_unidad_compra: item.tipoUnidadCompra,
            piezas_por_unidad: item.piezasPorUnidad,
            lote: String(formulario.get('lote-' + item.idProducto) || '').trim(),
            caducidad: String(formulario.get('caducidad-' + item.idProducto) || '') || null,
          })),
        }
        const respuesta = await client.post<RespuestaCompra>('/api/compras', payload)
        pedidos.reload()
        nuevoIntento(crypto.randomUUID())
        setMensaje(respuesta.data.id_pedido ? 'Orden #' + respuesta.data.id_pedido + ' guardada. El inventario se actualizará al recibirla.' :
          `Compra #${respuesta.data.id_compra} registrada por ${dinero(respuesta.data.total)}.`,
        )
      }
      setItems([])
      setIdCliente('')
      canjear('')
      setParteEfectivo('')
      setMetodoPago('EFECTIVO')
      setPagoRecibido('')
      limpiarAdjunto()
      // Tras guardar, el proveedor vuelve a la opción vacía y el lector de
      // código de barras recupera el foco.
      if (esCompra) limpiarCompra()
      setResetClave((clave) => clave + 1)
      productos.refresh()
      if (esVenta) cobros.refresh()
      historial.reload()
    } catch (err: unknown) {
      if (apartado) {
        setError(errorMessage(err) + ' Revisa Apartados y envases antes de cobrar otra vez.')
        return
      }
      if (esVenta && await recuperarIntento(errorMessage(err))) return
      if (automatico) pendientes.reload()
      setError(errorMessage(err) + (enTerminal ? ' Revisa Cobros pendientes y la terminal antes de volver a cobrar.' : ''))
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
          {puedeCrear ? (esVenta ? 'F2 · Nueva venta' : 'Registra una compra.') : 'Consulta el historial de ventas.'}
        </span>
        {puedeCrear && (
          <button type="button" id={esVenta ? 'nueva-venta' : undefined} className="btn btn-primary whitespace-nowrap" disabled={guardando} onClick={abrirModal}>
            <Plus className="h-4 w-4" /> Nueva {esVenta ? 'venta' : 'compra'}
          </button>
        )}
      </div>

      {esCompra && (pedidos.error ? <ErrorState mensaje={pedidos.error} onRetry={pedidos.reload} /> :
        <Pedidos filas={pedidos.data ?? []} dueno={user?.rol === 'DUENO'} actualizar={pedidos.reload} />)}
      {avisoCarrito && <p className="text-sm" role="status">{avisoCarrito}</p>}
      {suspendidas.error && <button className="btn btn-ghost" onClick={suspendidas.reload}>Reintentar carga de ventas suspendidas</button>}
      {!!suspendidas.data?.length && <SectionCard titulo="Mis ventas suspendidas y cotizaciones"
        subtitulo="Al retomar se actualizan existencias, precios y promociones.">
        {suspendidas.data.map(f => <div key={f.id} className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-5 py-3 text-sm">
          <span className="grow">#{f.id.slice(0, 8).toUpperCase()} · {f.nombre} · {fechaHoraLocal(f.fecha)} · {f.detalle.length} productos</span>
          {f.cotizado && <button className="btn btn-ghost" onClick={() => descargarCotizacion(f.id)}>PDF · {dinero(Number(f.cotizado))}</button>}
          <button className="btn btn-ghost" disabled={guardando} onClick={() => setPorDescartar(f)}>Descartar</button>
          <button className="btn btn-primary" disabled={guardando} onClick={() => retomar(f)}>{f.cotizado ? 'Convertir en venta' : 'Retomar venta'}</button>
        </div>)}
      </SectionCard>}
      {porDescartar && <ConfirmDialog abierto titulo="Descartar venta suspendida"
        mensaje={'Se quitará el carrito de ' + porDescartar.nombre + '. No se modificará el inventario.'}
        onCancelar={() => setPorDescartar(null)} onConfirmar={() => void descartar(porDescartar)} />}
      {reembolsos.error && <button className="btn btn-ghost" onClick={reembolsos.reload}>Reintentar consulta de reembolsos</button>}
      {!!reembolsos.data?.length && <SectionCard titulo="Reembolsos por verificar"
        subtitulo="Comprueba la solicitud original antes de entregar dinero o repetir la operación.">
        {reembolsos.data.map(r => <div key={r.id_venta} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm">
          <span>Venta #{r.id_venta} · {r.proveedor === 'CLIP' ? 'Clip' : 'Mercado Pago'} · {dinero(r.electronico)}
            {r.efectivo > 0 && ' + ' + dinero(r.efectivo) + ' en efectivo'}</span>
          <button className="btn btn-ghost" onClick={() => setDetalleId(r.id_venta)}>Revisar reembolso</button>
        </div>)}
      </SectionCard>}
      {esVenta && puedeCrear && pendientes.error && (
        <button className="btn btn-ghost" onClick={pendientes.reload}>Reintentar carga de cobros pendientes</button>
      )}
      {pendientes.data && pendientes.data.length > 0 && (
        <SectionCard titulo="Cobros pendientes" subtitulo="Estos cobros apartan mercancía. Retoma la orden para comprobar el pago antes de generar otro cobro.">
          <div className="max-h-48 divide-y divide-slate-100 overflow-auto">
            {pendientes.data.map(p => (
              <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-sm" key={p.orden}>
                <span>{p.creada && fechaHoraLocal(p.creada)} · {p.orden.slice(-8)} · {nombreProveedor(p)} · {p.metodo === 'TARJETA' ? 'Tarjeta' : 'Transferencia'}</span>
                <strong>{dinero(p.total)}{p.efectivo_mixto > 0 && ' + ' + dinero(p.efectivo_mixto) + ' en efectivo'}</strong>
                <button className="btn btn-ghost" onClick={() => setOrden(p)}>Retomar cobro</button>
              </div>
            ))}
          </div>
        </SectionCard>
      )}
      {recientes.error && <button className="btn btn-ghost" onClick={recientes.reload}>Reintentar historial de cobros</button>}
      {recientes.data && recientes.data.length > 0 && (
        <details className="rounded-xl border border-slate-200 p-4 text-sm">
          <summary className="cursor-pointer font-semibold">Últimos cobros automáticos finalizados</summary>
          <div className="mt-3 max-h-52 divide-y divide-slate-100 overflow-auto">
            {recientes.data.map(p => <div className="flex flex-wrap justify-between gap-2 py-2" key={p.orden}>
              <span>{p.creada && fechaHoraLocal(p.creada)} · {p.orden.slice(-8)} · {nombreProveedor(p)} · {p.metodo}</span>
              <span>{dinero(p.total)}{p.efectivo_mixto > 0 && ' + ' + dinero(p.efectivo_mixto) + ' en efectivo'}</span>
              <strong>{p.id_venta ? 'Pagada · Venta #' + p.id_venta : p.efectivo_mixto ? 'Vencida · Revisar devolución del efectivo' : 'Vencida'}</strong>
            </div>)}
          </div>
        </details>
      )}
      {orden && (
        <Modal titulo="Cobro automático" onCerrar={dejarPendiente} ancho="max-w-md">
          <CobroAutomatico orden={orden} alCerrar={dejarPendiente} alPagar={pagoAprobado} />
        </Modal>
      )}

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
              {esVenta && <TicketHistorial key={detalleId + '-' + versionTicket} idVenta={detalleId} />}
              {esVenta && user?.rol === 'DUENO' && <FacturaVenta key={'cfdi-' + detalleId + '-' + versionTicket} venta={detalleId} />}
              {esVenta && user?.rol === 'DUENO' && <Devoluciones key={'devolucion-' + detalleId} venta={detalleId}
                actualizar={() => { historial.reload(); reembolsos.reload(); actualizarTicket(v => v + 1) }} />}
            </>
          ) : null}
        </Modal>
      )}

      {modalAbierto && (
        <Modal
          titulo={`Nueva ${esVenta ? 'venta' : 'compra'}`}
          onCerrar={() => { if (!guardando) setModalAbierto(false) }}
          ancho="max-w-5xl"
        >
          <form onSubmit={enviar}>
            <fieldset disabled={guardando} className="min-w-0 space-y-4 p-5">
              {esCompra && <>
                {!recepcion && !xml && <label className="block text-sm">
                  <input type="checkbox" checked={crearPedido} onChange={e => { programar(e.target.checked); limpiarAdjunto() }} /> Guardar como orden de compra · recibir después
                </label>}
                {!items.length && !crearPedido && !xml && !recepcion && <>
                  {pedidos.data?.some(pendiente) && <label className="block">
                    <input type="checkbox" checked={porLectura} onChange={e => modoLectura(e.target.checked)} /> Recibir con lector · empezar en cero
                  </label>}
                  {pedidos.data?.some(pendiente) && <label className="block"><span className="label">Recibir orden de compra</span>
                    <select className="input" disabled={productos.loading} value="" onChange={e => cargarOrden(Number(e.target.value))}>
                      <option value="">Compra sin orden</option>
                      {pedidos.data.filter(pendiente).map(p => <option key={p.id_pedido} value={p.id_pedido}>#{p.id_pedido} · {p.proveedor} · {p.estado}</option>)}
                    </select>
                  </label>}
                  <ImportarFactura productos={listaProductos} importar={(datos, lineas) => {
                    vincular(datos)
                    setNumeroFactura(datos.folio)
                    setItems(lineas.map(l => ({ ...partida(l.producto, l.cantidad, false), precio: l.precio })))
                  }} />
                </>}
                {recepcion && <div className="rounded-xl bg-brand-50 p-3 text-sm">
                  <strong>Orden #{recepcion.id_pedido} · Recibido ahora / pendiente de entrega</strong>
                  <p>{porLectura ? 'Escanea cada pieza. Para granel, ajusta el peso en el carrito.' : 'Quita lo que aún no llegó.'} Los faltantes quedarán pendientes.</p>
                  <ul className="mt-2 max-h-36 overflow-auto">
                    {recepcion.detalle.filter(d => d.recibido < d.solicitado).map(d => {
                      const item = items.find(i => i.idProducto === d.id_producto)
                      const capturado = item ? item.cantidad * item.piezasPorUnidad : 0
                      const saldo = d.solicitado - d.recibido
                      return <li key={d.id_producto}>{d.nombre} · {capturado} / {saldo} {d.unidad === 'granel' ? 'g' : 'pzas'}
                        {capturado > saldo ? ' · Exceso' : capturado === saldo ? ' · Completo' : ' · Faltan ' + (saldo - capturado)}</li>
                    })}
                  </ul>
                </div>}
                {xml && <p className="rounded-xl bg-brand-50 p-3 text-sm">XML de {xml.nombre_emisor} · {xml.emisor} · Total esperado {dinero(xml.total)}. Confirma que el proveedor corresponde al emisor.</p>}
              </>}
              {borrador.revision > 0 && <p className="rounded-xl bg-brand-50 p-3 text-sm">
                Venta retomada. Revisa cantidades y precios actuales. Pulsa Suspender venta para guardar cambios al salir.
              </p>}
              {esVenta && cobros.data?.turno_cerrado && (
                <p role="alert" className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
                  Tu turno está cerrado. Abre uno en Turnos de caja antes de recibir cualquier pago.
                </p>
              )}
              <div className="grid gap-4 sm:grid-cols-2">
                {esVenta ? (
                  <>
                    <div>
                      <label className="label" htmlFor="cliente-venta">Cliente</label>
                      <SearchableSelect
                        id="cliente-venta"
                        value={idCliente}
                        onChange={valor => { setIdCliente(valor); canjear('') }}
                        options={[
                          { value: '', label: 'Público general' },
                          ...opcionesSelector(clientes.data),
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
                        onChange={(evento) => {
                          setMetodoPago(evento.target.value)
                          canjear('')
                          setParteEfectivo('')
                          setPagoRecibido('')
                          setError('')
                        }}
                      >
                        {METODOS_PAGO.filter(({ valor }) => valor === 'EFECTIVO' || valor === 'CREDITO' ||
                          (valor === 'TARJETA' ? cobros.data?.tarjeta : cobros.data?.transferencia)
                        ).map((metodo) => (
                          <option key={metodo.valor} value={metodo.valor}>{metodo.etiqueta}</option>
                        ))}
                      </select>
                      {cobros.error ? (
                        <button type="button" className="mt-1 text-xs text-rose-700 underline" onClick={cobros.refresh}>
                          No se pudieron cargar los cobros. Reintentar
                        </button>
                      ) : cobros.data && !cobros.data.tarjeta && !cobros.data.transferencia && (
                        <p className="mt-1 text-xs text-slate-500">El dueño puede activar tarjeta y transferencia en Métodos de pago.</p>
                      )}
                    </div>
                    {idCliente && !monedero.loading && !monedero.error && monedero.data && (monedero.data.porcentaje > 0 || !!monedero.data.saldo) &&
                      <div className="flex flex-wrap items-center gap-3 rounded-xl bg-brand-50 p-3 text-sm sm:col-span-2">
                        <span>Monedero · {monedero.data.saldo} puntos · {dinero(monedero.data.saldo / 100)}
                          {credito ? ' · El fiado no genera puntos' : ' · Acumula ' + monedero.data.porcentaje + '%'}</span>
                        {permiteCanje && monedero.data.saldo > 0 && <label>
                          <span className="label">Puntos a canjear</span>
                          <input className="input !w-40" type="number" min="0" step="1" placeholder="0"
                            max={Math.max(0, Math.min(monedero.data.saldo, Math.round(subtotal * 100) - 1))}
                            value={canje} onChange={e => canjear(e.target.value)} />
                        </label>}
                        {puntos > 0 && <strong>Descuento de {dinero(puntos / 100)}</strong>}
                      </div>}
                    {monedero.error && <button type="button" className="btn btn-ghost" onClick={monedero.reload}>Reintentar consulta del monedero</button>}
                    {electronico && !cobros.data?.turno_cerrado && (
                      <div className="grid items-end gap-3 sm:col-span-2 sm:grid-cols-2">
                        <label>
                          <span className="label">Parte en efectivo (opcional)</span>
                          <input type="number" className="input" min="0" step="0.01" placeholder="0.00"
                            value={parteEfectivo} onChange={e => setParteEfectivo(e.target.value)} />
                        </label>
                        {efectivoMixto > 0 && importeElectronico > 0 ? (
                          <label className="text-sm font-semibold" key={JSON.stringify([metodoPago, parteEfectivo, total, idCliente])}>
                            <input type="checkbox" name="efectivo_separado" required className="mr-2" />
                            Separé {dinero(efectivoMixto)} en efectivo. Faltan {dinero(importeElectronico)}.
                          </label>
                        ) : (
                          <p className="text-sm text-slate-600 dark:text-slate-300">
                            {efectivoMixto && items.length ? 'El efectivo debe ser menor que el total.' :
                              'Para combinar dos métodos, cuenta primero el efectivo exacto.'}
                          </p>
                        )}
                      </div>
                    )}
                    {cobros.data?.turno_cerrado ? null : esEfectivo ? (
                      <div>
                        {!borrador.revision && <label className="mb-2 block text-sm">
                          <input type="checkbox" checked={apartar} onChange={e => { reservar(e.target.checked); canjear(''); setPagoRecibido('') }} />
                          {' '}Apartar con anticipo en efectivo
                        </label>}
                        {apartado && <label className="label">Fecha de entrega
                          <input type="date" className="input" name="vence" required />
                        </label>}
                        <label className="label" htmlFor="pago-recibido">{apartado ? 'Anticipo' : 'Pago recibido'}</label>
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
                          className={`mt-1 text-xs ${!apartado && pagoInsuficiente ? 'font-semibold text-rose-600' : 'text-slate-500'}`}
                        >
                          {apartado ? 'Saldo por cobrar · ' + dinero(-cambio) : pagoInsuficiente
                            ? `Pago insuficiente: faltan ${dinero(-cambio)}.`
                            : pagoRecibido.trim() !== ''
                              ? `Cambio: ${dinero(cambio)}`
                              : `Total a cobrar: ${dinero(total)}`}
                        </p>
                      </div>
                    ) : credito ? (
                      <label key={JSON.stringify([idCliente, total])} className="rounded-xl bg-brand-50 p-3 text-sm sm:col-span-2">
                        <input type="checkbox" required className="mr-2" />
                        Verifiqué el cliente. Quedarán {dinero(total)} por cobrar. El dueño administra límites y abonos en Finanzas.
                      </label>
                    ) : automatico ? (
                      <p className="rounded-xl bg-brand-50 p-3 text-sm sm:col-span-2">
                        Confirmación automática con {metodoPago === 'TARJETA' && cobros.data?.tarjeta === 'CLIP' ? 'Clip' : 'Mercado Pago'}.
                        {' '}{cobroListo && (enTerminal ? 'La terminal ' + cobros.data?.terminal + ' cobrará ' : 'El QR cobrará ') + dinero(importeElectronico) + '. '}La venta se registrará al aprobarse el pago.
                      </p>
                    ) : cobros.data && (
                      <VerificarCobro
                        key={JSON.stringify([metodoPago, parteEfectivo, idCliente, cobros.data.version, items])}
                        datos={cobros.data}
                        transferencia={metodoPago === 'TRANSFERENCIA'}
                        total={importeElectronico}
                        vacio={!items.length}
                        listo={cobroListo}
                      />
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
                        options={opcionesSelector(proveedores.data)}
                        placeholder="Selecciona un proveedor"
                        invalid={Boolean(proveedores.error)}
                        describedBy={proveedores.error ? 'error-proveedores' : undefined}
                        disabled={!!recepcion || (proveedores.loading && !proveedores.data)}
                      />
                      {proveedores.error && (
                        <p id="error-proveedores" className="mt-1 text-xs text-rose-600">
                          Proveedores: {proveedores.error}
                        </p>
                      )}
                    </div>
                    <div hidden={crearPedido}>
                      <label className="mb-2 block text-sm"><input disabled={crearPedido} key={resetClave} type="checkbox" name="a_credito" /> Compra a crédito · pendiente de pago al proveedor</label>
                      <p className="mb-3 text-xs">Sin marcar se registra como pagada al contado fuera del turno de caja.</p>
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
                puntos={puntos}
                key={resetClave}
                productos={listaProductos}
                cargando={productos.loading}
                error={productos.error}
                items={items}
                esCompra={esCompra}
                recepcionPorLector={!!recepcion && porLectura}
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
              {esVenta && items.length > 0 && <VistaCliente items={items} total={total} puntos={puntos}
                borrador={borrador.id} requierePin={requierePin} />}
              {requierePin && <fieldset className="grid gap-3 rounded-xl bg-amber-50 p-4 text-sm sm:grid-cols-3">
                <legend className="font-semibold">Descuento con autorización del supervisor</legend>
                <label><span className="label">Motivo del descuento</span>
                  <input className="input" required minLength={3} maxLength={160} name="motivo_descuento" /></label>
                <label><span className="label">Usuario que autoriza</span>
                  <input className="input" required autoComplete="off" name="supervisor" maxLength={100} /></label>
                <label><span className="label">PIN de autorización</span>
                  <input key={JSON.stringify([items, idCliente, metodoPago])} className="input" type="password"
                    required inputMode="numeric" pattern="[0-9]{6,10}" autoComplete="off" name="pin_descuento" /></label>
              </fieldset>}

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
                {esVenta && <span className="text-xs text-slate-500">F3 Buscar · F6 Método{esEfectivo && ' · F8 Efectivo'}</span>}
                <div className="flex flex-wrap items-center gap-2">
                  {esVenta && !apartado && items.length > 0 && <button type="button" className="btn btn-ghost"
                    disabled={!!pagoRecibido || !!parteEfectivo || !!puntos || bdConectada === false}
                    onClick={() => suspender()}>Suspender venta</button>}
                  {esVenta && !apartado && items.length > 0 && <button type="button" className="btn btn-ghost"
                    disabled={!!pagoRecibido || !!parteEfectivo || !!puntos || bdConectada === false || !items.every(i => i.promoLista)}
                    onClick={() => suspender(true)}>Cotizar PDF</button>}
                  <button type="button" className="btn btn-ghost whitespace-nowrap" onClick={() => setModalAbierto(false)}>
                    Cerrar
                  </button>
                  <button type="submit" className="btn btn-primary whitespace-nowrap" disabled={guardando || items.length === 0 || bdConectada === false || (esVenta && (!cobros.data || cobros.data.turno_cerrado)) || (electronico && !cobroListo)}>
                    {guardando ? 'Procesando…' : apartado ? 'Registrar apartado' : crearPedido ? 'Guardar orden' : recepcion ? 'Confirmar recepción' : enTerminal ? 'Enviar a terminal Point' : automatico ? 'Generar QR de pago' : `Confirmar ${esVenta ? 'venta' : 'compra'}`}
                  </button>
                </div>
              </div>
            </fieldset>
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

/** Tipos y utilidades compartidas por los carritos de ventas y compras. */
import type { CellValue, TableData } from '../../types'
import { esGranelUnidad, esProductoGranel, numeroSeguro } from '../../utils/cantidades'

export { cantidadCarrito as formatearCantidad, esGranelUnidad } from '../../utils/cantidades'

export interface ProductoCarrito {
  id: number
  nombre: string
  precioVenta: number
  paquete?: number
  caja?: number
  minimo?: number
  mayoreo?: number
  /** Catálogo: precio de compra (en $/kg si granel). Puede venir en NULL. */
  precioCompra: number
  /** Catálogo: costo promedio (en $/kg si granel). Puede venir en NULL. */
  costoPromedio: number
  stock: number
  unidadMedida: string
  codigoBarras: string
  marca: string
  /** Derivado en servidor de unidad_medida='granel'; la captura es en gramos. */
  esGranel: boolean
}

export interface ItemCarrito {
  idProducto: number
  nombre: string
  unidadMedida: string
  /** true en granel: cantidad son gramos y precio es $/kg. */
  esGranel: boolean
  marca: string
  cantidad: number
  /** Precio de venta en ventas ($/kg si granel); costo unitario en compras. */
  precio: number
  stock: number
  tipoUnidadCompra: string
  piezasPorUnidad: number
  idPromocion: number | null
  promoNombre: string
  promoTipo: string | null
  promoValor: number
  descuentoAplicado: number
  promoLista?: boolean
}

/** Respuesta de GET /api/ventas/promociones-activas (null-object cuando no hay). */
export interface PromocionActiva {
  id_promocion: number | null
  promo_nombre: string
  tipo: string | null
  valor: number
  cantidad_min: number
  descuento_aplicado: number
  hay_promocion?: boolean
}

export function detalleProducto(item: ItemCarrito) {
  return { id_producto: item.idProducto, cantidad: item.cantidad }
}

export interface OpcionSimple {
  id: number
  nombre: string
}

export interface DetalleVenta {
  id_producto: number
  cantidad: number
  precio: number
  id_promocion: number | null
  descuento_aplicado: number
}

export interface DetalleCompra {
  lote?: string
  caducidad?: string | null
  id_producto: number
  cantidad: number
  costo: number
  tipo_unidad_compra: string
  piezas_por_unidad: number
}

export interface VentaPayload {
  intento_caja: string
  puntos?: number
  autorizacion?: { usuario: string; pin: string; motivo: string }
  carrito?: { id: string; revision: number }
  efectivo_mixto?: number
  efectivo_separado?: boolean
  id_cliente: number | null
  metodo_pago: string
  pago_recibido: number | null
  total_esperado: number
  referencia_pago?: string
  pago_verificado?: boolean
  version_cobros?: string
  detalle: DetalleVenta[]
}

export interface CompraPayload {
  crear_pedido?: string
  recepcion?: { pedido: number; revision: number }
  factura_xml?: string
  id_proveedor: number
  a_credito: boolean
  numero_factura: string | null
  detalle: DetalleCompra[]
}

export interface RespuestaVenta {
  ok: boolean
  id_venta: number
  total: number
  pago_recibido: number | null
  cambio: number
}

export interface RespuestaCompra {
  id_pedido?: number
  ok: boolean
  id_compra: number
  total: number
}

export const METODOS_PAGO = [
  { valor: 'EFECTIVO', etiqueta: 'Efectivo' },
  { valor: 'TARJETA', etiqueta: 'Tarjeta' },
  { valor: 'TRANSFERENCIA', etiqueta: 'Transferencia' },
  { valor: 'CREDITO', etiqueta: 'Fiado · Crédito del cliente' },
] as const

export const PRESENTACIONES = ['caja', 'bulto', 'costal', 'paquete', 'docena', 'cartón']

export const TIPOS_UNIDAD_COMPRA = [
  'pieza',
  ...PRESENTACIONES,
  'kilogramo',
  'litro',
  'otro',
] as const

/**
 * Costo sugerido: precio_compra -> costo_promedio; si ninguno es > 0, cero.
 * Nunca usa el precio de venta: en roles sin acceso al costo daría una
 * sugerencia engañosa. Los valores ya están en unidades de UI ($/kg en
 * granel); el servidor convierte el importe a precio por gramo al guardar.
 */
export function costoInicialCompra(producto: ProductoCarrito): number {
  for (const candidato of [producto.precioCompra, producto.costoPromedio]) {
    const valor = numeroSeguro(candidato)
    if (valor > 0) return Number(valor.toFixed(producto.esGranel ? 3 : 6))
  }
  return 0
}

/** Importe de la línea menos el descuento: (gramos/1000)*$/kg - descuento. */
export function importeLinea(
  cantidad: number,
  unidad: string,
  precio: number,
  descuento: number = 0,
  esGranel: boolean = esGranelUnidad(unidad),
): number {
  // Mismo precio por gramo/pieza DECIMAL(12,6) que SQL. Redondear solo
  // después de multiplicar evita perder el medio centavo de 301 g a $15/kg.
  const unitario = Math.round(numeroSeguro(precio) * (esGranel ? 1000 : 1_000_000))
  const neto = unitario * numeroSeguro(cantidad) - Math.round(numeroSeguro(descuento) * 100) * 10000
  return Math.max(0, Math.round(neto / 10000)) / 100
}

export function totalCarrito(items: ItemCarrito[]): number {
  return items.reduce((suma, i) => suma + Math.round(
    importeLinea(i.cantidad, i.unidadMedida, i.precio, i.descuentoAplicado, i.esGranel) * 100,
  ), 0) / 100
}

export function promocionVacia(): PromocionActiva {
  return {
    id_promocion: null,
    promo_nombre: '',
    tipo: null,
    valor: 0,
    cantidad_min: 1,
    descuento_aplicado: 0,
    hay_promocion: false,
  }
}

export function normalizarPromocion(datos: PromocionActiva | null | undefined): PromocionActiva {
  if (!datos) return promocionVacia()
  return {
    id_promocion: datos.id_promocion ?? null,
    promo_nombre: datos.promo_nombre ?? '',
    tipo: datos.tipo ?? null,
    valor: numeroSeguro(datos.valor),
    cantidad_min: numeroSeguro(datos.cantidad_min) || 1,
    descuento_aplicado: numeroSeguro(datos.descuento_aplicado),
    hay_promocion: datos.hay_promocion ?? datos.id_promocion != null,
  }
}

function aNumero(valor: CellValue): number {
  return numeroSeguro(typeof valor === 'number' ? valor : String(valor ?? '').replace(/,/g, ''))
}

function aTexto(valor: CellValue): string {
  return valor === null || valor === undefined ? '' : String(valor).trim()
}

function opcionesValidas<T extends OpcionSimple>(
  datos: TableData | null,
  convertir: (opcion: OpcionSimple, celda: (nombre: string) => CellValue) => T,
): T[] {
  if (!datos) return []
  const indices = new Map<string, number>()
  datos.columns.forEach((columna, indice) => {
    const clave = columna.trim().toLowerCase()
    if (!indices.has(clave)) indices.set(clave, indice)
  })
  const resultado: T[] = []
  for (const fila of datos.rows) {
    const celda = (clave: string) => fila[indices.get(clave) ?? -1] ?? null
    const id = aNumero(celda('id'))
    const nombre = aTexto(celda('nombre'))
    if (id > 0 && nombre) resultado.push(convertir({ id, nombre }, celda))
  }
  return resultado
}

export function productosDesdeTabla(datos: TableData | null): ProductoCarrito[] {
  return opcionesValidas(datos, (opcion, celda) => ({
    ...opcion,
    paquete: aNumero(celda('paquete')),
    caja: aNumero(celda('caja')),
    minimo: aNumero(celda('minimo')),
    mayoreo: aNumero(celda('mayoreo')),
    precioVenta: aNumero(celda('precio_venta')),
    precioCompra: aNumero(celda('precio_compra')),
    costoPromedio: aNumero(celda('costo_promedio')),
    stock: aNumero(celda('stock')),
    unidadMedida: aTexto(celda('unidad_medida')) || 'pieza',
    codigoBarras: aTexto(celda('codigo_barras')),
    marca: aTexto(celda('marca')),
    esGranel: esProductoGranel(celda('unidad_medida'), celda('es_granel')),
  }))
}

export function opcionesDesdeTabla(datos: TableData | null): OpcionSimple[] {
  return opcionesValidas(datos, (opcion) => opcion)
}

/** Tipos y utilidades compartidas por los carritos de ventas y compras. */
import type { CellValue, TableData } from '../../types'
import { esGranelUnidad, numeroSeguro } from '../../utils/cantidades'

export { cantidadCarrito as formatearCantidad, esGranelUnidad } from '../../utils/cantidades'

export interface ProductoCarrito {
  id: number
  nombre: string
  precioVenta: number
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
 * granel); el backend aplica `ui_price_to_db` al guardar, así que NO se
 * divide aquí.
 */
export function costoInicialCompra(producto: ProductoCarrito): number {
  for (const candidato of [producto.precioCompra, producto.costoPromedio]) {
    const valor = numeroSeguro(candidato)
    if (valor > 0) return valor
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

function indiceColumna(columnas: string[], nombre: string): number {
  return columnas.findIndex((columna) => columna.trim().toLowerCase() === nombre)
}

function aNumero(valor: CellValue): number {
  return numeroSeguro(typeof valor === 'number' ? valor : String(valor ?? '').replace(/,/g, ''))
}

function aTexto(valor: CellValue): string {
  return valor === null || valor === undefined ? '' : String(valor).trim()
}

function celda(columnas: string[], fila: CellValue[], nombre: string): CellValue {
  const indice = indiceColumna(columnas, nombre)
  return indice >= 0 ? fila[indice] : null
}

export function productosDesdeTabla(datos: TableData | null): ProductoCarrito[] {
  if (!datos) return []
  return datos.rows
    .map((fila) => ({
      id: aNumero(celda(datos.columns, fila, 'id')),
      nombre: aTexto(celda(datos.columns, fila, 'nombre')),
      precioVenta: aNumero(celda(datos.columns, fila, 'precio_venta')),
      precioCompra: aNumero(celda(datos.columns, fila, 'precio_compra')),
      costoPromedio: aNumero(celda(datos.columns, fila, 'costo_promedio')),
      stock: aNumero(celda(datos.columns, fila, 'stock')),
      unidadMedida: aTexto(celda(datos.columns, fila, 'unidad_medida')) || 'pieza',
      codigoBarras: aTexto(celda(datos.columns, fila, 'codigo_barras')),
      marca: aTexto(celda(datos.columns, fila, 'marca')),
      esGranel:
        aNumero(celda(datos.columns, fila, 'es_granel')) === 1 ||
        esGranelUnidad(aTexto(celda(datos.columns, fila, 'unidad_medida'))),
    }))
    .filter((producto) => producto.id > 0 && producto.nombre !== '')
}

export function opcionesDesdeTabla(datos: TableData | null): OpcionSimple[] {
  if (!datos) return []
  return datos.rows
    .map((fila) => ({
      id: aNumero(celda(datos.columns, fila, 'id')),
      nombre: aTexto(celda(datos.columns, fila, 'nombre')),
    }))
    .filter((opcion) => opcion.id > 0 && opcion.nombre !== '')
}

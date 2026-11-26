/** Tipos y utilidades compartidas por los carritos de ventas y compras. */
import type { CellValue, TableData } from '../../types'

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
  idPromocion: number | null
  promoNombre: string
  promoTipo: string | null
  promoValor: number
  descuentoAplicado: number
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
  id_producto: number
  cantidad: number
  costo: number
  tipo_unidad_compra: string
}

export interface VentaPayload {
  id_cliente: number | null
  metodo_pago: string
  pago_recibido: number | null
  detalle: DetalleVenta[]
}

export interface CompraPayload {
  id_proveedor: number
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
  { valor: 'OTRO', etiqueta: 'Otro' },
] as const

export const TIPOS_UNIDAD_COMPRA = [
  'pieza',
  'caja',
  'bulto',
  'costal',
  'paquete',
  'docena',
  'cartón',
  'kilogramo',
  'litro',
  'otro',
] as const

function numeroSeguro(valor: unknown): number {
  const numero = typeof valor === 'number' ? valor : Number(valor)
  return Number.isFinite(numero) ? numero : 0
}

function redondear2(valor: number): number {
  return Math.round(valor * 100) / 100
}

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

/** Indica si la unidad es granel. */
export function esGranelUnidad(unidad: string | null | undefined): boolean {
  return String(unidad ?? '').trim().toLowerCase() === 'granel'
}

/** La captura en gramos pasa a kg para los cálculos. */
export function qtyToCalcUnits(
  cantidad: number,
  unidad: string,
  esGranel: boolean = esGranelUnidad(unidad),
): number {
  const q = numeroSeguro(cantidad)
  return esGranel ? q / 1000 : q
}

/** Importe de la línea menos el descuento: (gramos/1000)*$/kg - descuento. */
export function importeLinea(
  cantidad: number,
  unidad: string,
  precio: number,
  descuento: number = 0,
  esGranel: boolean = esGranelUnidad(unidad),
): number {
  const subtotal = qtyToCalcUnits(cantidad, unidad, esGranel) * numeroSeguro(precio)
  return Math.max(0, redondear2(subtotal - numeroSeguro(descuento)))
}

function compacto(valor: number): string {
  const redondeado = redondear2(valor)
  if (Math.abs(redondeado - Math.round(redondeado)) < 1e-9) return String(Math.round(redondeado))
  return redondeado.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

/** Cantidades en gramos o kg: 250 g, 1 kg, 1.25 kg. */
export function formatearCantidad(
  cantidad: number,
  unidad: string,
  esGranel: boolean = esGranelUnidad(unidad),
): string {
  const q = numeroSeguro(cantidad)
  if (esGranel) {
    const gramos = Math.trunc(q)
    if (gramos >= 1000 && gramos % 1000 === 0) return `${gramos / 1000} kg`
    if (gramos >= 1000) return `${compacto(gramos / 1000)} kg`
    return `${gramos} g`
  }
  const normal = String(unidad ?? '').trim().toLowerCase()
  if (['kg', 'kilogramo', 'kilogramos', 'litro', 'litros', 'l'].includes(normal)) {
    return compacto(q)
  }
  return String(Math.trunc(q))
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
  if (typeof valor === 'number') return Number.isFinite(valor) ? valor : 0
  const texto = String(valor ?? '').replace(/,/g, '')
  const numero = Number(texto)
  return Number.isFinite(numero) ? numero : 0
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

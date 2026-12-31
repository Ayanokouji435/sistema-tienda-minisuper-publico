import { cantidadTabla as formatearCantidad, esGranelUnidad, formatCompactNumber } from './cantidades'
import { formatFechaMX } from './fechas'
import type { CellValue, TableData } from '../types'

export { formatFechaMX, formatearCantidad, formatCompactNumber }

/** Utilidades de presentación y exportación de tablas. */

/** Equivalencia de encabezados técnicos a etiquetas legibles. */
export const ENCABEZADOS_COMUNES: Record<string, string> = {
  id: 'ID',
  nombre: 'Nombre',
  codigo_barras: 'Código de barras',
  marca: 'Marca',
  categoria: 'Categoría',
  precio_compra: 'Precio compra',
  precio_venta: 'Precio venta',
  stock: 'Stock',
  activo: 'Activo',
  telefono: 'Teléfono',
  creado_en: 'Creado',
  actualizado_en: 'Actualizado',
  usuario: 'Usuario',
  rol: 'Rol',
  fecha: 'Fecha',
  hora: 'Hora',
  total: 'Total',
  cambio: 'Cambio',
  metodo_pago: 'Método de pago',
  empleado: 'Empleado',
  tipo: 'Tipo',
  fecha_inicio: 'Fecha inicio',
  fecha_fin: 'Fecha fin',
  activa: 'Activa',
  estatus: 'Estatus',
}

const PRETTY_HEADERS: Record<string, string> = {
  ...ENCABEZADOS_COMUNES,
  id_producto: 'Clave de producto',
  id_cliente: 'ID Cliente',
  id_proveedor: 'ID Proveedor',
  id_empleado: 'ID Empleado',
  password: 'Contraseña',
  id_venta: 'ID Venta',
  pago_recibido: 'Pagó con',
  efectivo: 'Efectivo',
  electronico: 'Pago electrónico',
  credito: 'Ajuste de crédito',
  comision: 'Comisión',
  deposito: 'Depósito',
  limite: 'Límite',
  reembolsado: 'Reembolsado acumulado',
  costo_perdida: 'Pérdida estimada',
  ventas_30_dias: 'Ventas en 30 días',
  estado: 'Estado',
  cliente: 'Cliente',
  id_compra: 'ID Compra',
  id_promocion: 'ID Promoción',
  valor: 'Valor de descuento',
  id_movimiento: 'ID Movimiento',
  producto: 'Producto',
  referencia_tipo: 'Referencia',
  referencia_id: 'ID Ref.',
  nota: 'Nota',
  puede_ver_productos: 'Ver productos',
  puede_ver_stock: 'Ver stock',
  puede_ver_ventas: 'Ver ventas',
  puede_crear_ventas: 'Crear ventas',
  puede_crear_compras: 'Crear compras',
  puede_editar_inventario: 'Editar inventario',
  puede_gestionar_promociones: 'Gestionar promociones',
  puede_gestionar_empleados: 'Gestionar empleados',
  id_estatus: 'ID Estatus',
  unidad_medida: 'Unidad',
  cantidad: 'Cantidad',
  importe: 'Importe',
  costo: 'Costo',
  diferencia: 'Diferencia',
  total_sistema: 'Total sistema',
  total_fisico: 'Total físico',
  folio: 'N°',
  id_ajuste: 'ID ajuste',
  numero_factura: 'N.º de factura',
  puede_exportar_reportes: 'Exportar reportes',
  puede_ajustar_inventario: 'Ajustar inventario',
  _id_venta_real: 'Folio de venta',
  _id_compra_real: 'Folio de compra',
  precio: 'Precio',
}

/** Traducciones de valores técnicos a etiquetas legibles. */
const DISPLAY_TRANSLATIONS: Record<string, string> = {
  piece: 'Pieza',
  pieza: 'Pieza',
  bulk: 'Granel',
  granel: 'Granel',
  active: 'Activo',
  activo: 'Activo',
  inactive: 'Desactivado',
  inactivo: 'Desactivado',
  desactivado: 'Desactivado',
}

const COLUMNAS_ESTATUS = new Set(['activo', 'activa', 'estatus', 'estado'])

const COLUMNAS_CANTIDAD = new Set([
  'cantidad',
  'stock',
  'stock_minimo',
  'stock_mínimo',
  'stock_maximo',
  'stock_máximo',
  'stock_actual',
])

const COLUMNAS_DINERO = new Set([
  'monto', 'total', 'importe', 'precio', 'precio_compra', 'precio_venta',
  'costo', 'costo_promedio', 'valor', 'ticket_promedio', 'utilidad',
  'descuento', 'descuento_aplicado', 'ahorro', 'pago_recibido', 'cambio', 'total_sistema', 'efectivo', 'electronico', 'reembolsado', 'costo_perdida',
  'credito', 'saldo', 'limite', 'comision', 'deposito', 'importe',
  'catalogo', 'aplicado',
  'total_fisico', 'diferencia', 'subtotal', 'valor_descuento', 'pago_con',
])

export const FECHAS_CATALOGO = new Set([
  'fecha', 'fecha_inicio', 'fecha_fin', 'creado_en', 'actualizado_en', 'fecha_caducidad',
])

/** Convierte un nombre técnico en una etiqueta legible. */
export function prettyColumnName(col: string): string {
  const nombre = String(col ?? '').trim()
  if (!nombre) return ''
  if (PRETTY_HEADERS[nombre]) return PRETTY_HEADERS[nombre]
  // Las etiquetas que ya son legibles se respetan; sólo se "humanizan" las
  // claves técnicas con guion bajo (id_venta -> ID Venta).
  if (!nombre.includes('_')) return nombre
  return nombre
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (letra) => letra.toUpperCase())
}

function displayValue(col: string, value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'boolean') {
    if (COLUMNAS_ESTATUS.has(col)) return value ? 'Activo' : 'Desactivado'
    return value ? 'Sí' : 'No'
  }
  const texto = String(value).trim()
  if (!texto) return ''
  const normalizado = texto.toLocaleLowerCase('es-MX')
  if (DISPLAY_TRANSLATIONS[normalizado]) return DISPLAY_TRANSLATIONS[normalizado]
  if (COLUMNAS_ESTATUS.has(col)) {
    if (['1', 'true', 'si', 'sí', 'yes'].includes(normalizado)) return 'Activo'
    if (['0', 'false', 'no'].includes(normalizado)) return 'Desactivado'
  }
  return texto
}

/** Construye un contexto columna -> valor para resolver la unidad de medida. */
export function contextoFila(
  columnas: readonly string[],
  fila: readonly CellValue[],
): Record<string, unknown> {
  const contexto: Record<string, unknown> = {}
  columnas.forEach((columna, indice) => {
    contexto[columna] = fila[indice]
  })
  return contexto
}

interface OpcionesCelda {
  /** En pantalla se muestra el símbolo $; en CSV se deja el número plano. */
  monedaConSimbolo?: boolean
}

/** Centraliza el formato de una celda según el tipo de su columna. */
export function formatearCelda(
  col: string,
  value: unknown,
  contexto: Record<string, unknown> = {},
  opciones: OpcionesCelda = {},
): string {
  if (value === null || value === undefined) return ''
  const colL = String(col ?? '').trim().toLowerCase()

  if (COLUMNAS_CANTIDAD.has(colL)) {
    return contexto.unidad_medida
      ? formatearCantidad(value, contexto.unidad_medida)
      : formatCompactNumber(value)
  }

  if (COLUMNAS_DINERO.has(colL)) {
    return opciones.monedaConSimbolo ? formatearDinero(value) : formatCompactNumber(value)
  }

  if (COLUMNAS_ESTATUS.has(colL)) return displayValue(colL, value)

  if (colL.startsWith('puede_') && (typeof value === 'boolean' || typeof value === 'number')) {
    return value ? '✅' : '❌'
  }

  if (FECHAS_CATALOGO.has(colL) || colL.startsWith('fecha') || colL === 'dia') {
    return formatFechaMX(value)
  }

  return displayValue(colL, value)
}

/** ¿La columna contiene values numéricos? Se usa para alinear a la derecha. */
export function esColumnaNumerica(col: string): boolean {
  const colL = String(col ?? '').trim().toLowerCase()
  return COLUMNAS_DINERO.has(colL) || COLUMNAS_CANTIDAD.has(colL)
}

const formateadorMXN = new Intl.NumberFormat('es-MX', {
  style: 'currency',
  currency: 'MXN',
  maximumFractionDigits: 2,
})

export function formatearDinero(valor: unknown): string {
  const numero = Number(valor)
  return formateadorMXN.format(Number.isFinite(numero) ? numero : 0)
}

/** Evita que un valor de texto se interprete como fórmula al abrir el CSV. */
export function sanitizarFormulaCsv(valor: unknown): string {
  const texto = String(valor ?? '')
  const recortado = texto.trimStart()
  const esNumeroNegativo = /^-?\d+(?:[.,]\d+)?$/.test(texto.trim())
  if (/^[=+@]/.test(recortado) || (recortado.startsWith('-') && !esNumeroNegativo)) {
    return "'" + texto
  }
  return texto
}

/** Conserva los índices originales para abrir el detalle al pulsar una fila. */
export function camposVisibles(data: TableData) {
  const venta = data.columns.indexOf('_id_venta_real')
  return data.columns.map((nombre, i) => ({ nombre, i })).filter(({ nombre, i }) => {
    if (nombre === 'folio' && venta >= 0) return data.rows.some(fila => fila[i] !== fila[venta])
    return nombre !== 'estado' || data.rows.some(fila => fila[i] != null)
  })
}

export function contenidoCsv(data: TableData): string {
  // Los saltos de línea se reemplazan por espacios antes de exportar.
  const escapar = (valor: unknown) => {
    const texto = sanitizarFormulaCsv(
      String(valor ?? '').replace(/\r\n?|\n/g, ' '),
    ).replace(/"/g, '""')
    return `"${texto}"`
  }

  const campos = camposVisibles(data)
  const unidad = data.columns.indexOf('unidad_medida')
  const lineas = [
    campos.map(({ nombre }) => escapar(prettyColumnName(nombre))).join(','),
    ...data.rows.map((fila) => {
      const granel = esGranelUnidad(fila[unidad])
      return campos.map(({ nombre: columna, i }) => {
        const valor = fila[i]
        if (granel && columna === 'unidad_medida') return escapar('kg')
        if (COLUMNAS_CANTIDAD.has(columna) && valor != null && valor !== '') {
          return escapar(granel ? Number(valor) / 1000 : valor)
        }
        if (typeof valor === 'number' && COLUMNAS_DINERO.has(columna)) return escapar(valor)
        if (columna.startsWith('puede_') && valor != null) return escapar(valor ? 'Sí' : 'No')
        return escapar(formatearCelda(columna, valor))
      }).join(',')
    }),
  ]
  return `\ufeff${lineas.join('\r\n')}`
}

export function descargarCsv(data: TableData, nombre: string): void {
  const blob = new Blob([contenidoCsv(data)], { type: 'text/csv;charset=utf-8;' })
  descargarBlob(blob, `${nombre}.csv`)
}

export function descargarBlob(blob: Blob, nombre: string): void {
  const url = URL.createObjectURL(blob)
  const enlace = document.createElement('a')
  enlace.href = url
  enlace.download = nombre
  enlace.style.display = 'none'
  document.body.appendChild(enlace)
  enlace.click()
  enlace.remove()
  // Diferir la liberación: algunos navegadores cancelan la descarga si se
  // revoca la URL en el mismo turno del evento.
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export { formatearDinero as dinero }

export const numero = (valor: unknown) =>
  new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 }).format(Number(valor) || 0)

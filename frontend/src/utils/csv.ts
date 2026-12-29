import type { CellValue, TableData } from '../types'

/** Utilidades de presentación y exportación de tablas. */

/** Equivalencia de encabezados técnicos a etiquetas legibles. */
const PRETTY_HEADERS: Record<string, string> = {
  id_producto: 'Clave de producto',
  nombre: 'Nombre',
  codigo_barras: 'Código de barras',
  marca: 'Marca',
  categoria: 'Categoría',
  precio_compra: 'Precio compra',
  precio_venta: 'Precio venta',
  stock: 'Stock',
  activo: 'Activo',
  id_cliente: 'ID Cliente',
  telefono: 'Teléfono',
  creado_en: 'Creado',
  actualizado_en: 'Actualizado',
  id_proveedor: 'ID Proveedor',
  id_empleado: 'ID Empleado',
  usuario: 'Usuario',
  password: 'Contraseña',
  rol: 'Rol',
  id_venta: 'ID Venta',
  fecha: 'Fecha',
  hora: 'Hora',
  total: 'Total',
  pago_recibido: 'Pagó con',
  cambio: 'Cambio',
  estado: 'Estado',
  metodo_pago: 'Método de pago',
  cliente: 'Cliente',
  empleado: 'Empleado',
  id_compra: 'ID Compra',
  id_promocion: 'ID Promoción',
  tipo: 'Tipo',
  valor: 'Valor de descuento',
  fecha_inicio: 'Fecha inicio',
  fecha_fin: 'Fecha fin',
  activa: 'Activa',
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
  estatus: 'Estatus',
  id_estatus: 'ID Estatus',
  unidad_medida: 'Unidad',
  cantidad: 'Cantidad',
  importe: 'Importe',
  costo: 'Costo',
  diferencia: 'Diferencia',
  total_sistema: 'Total sistema',
  total_fisico: 'Total físico',
  folio: 'N°',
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
  'descuento', 'ahorro', 'pago_recibido', 'cambio', 'total_sistema',
  'total_fisico', 'diferencia', 'subtotal', 'valor_descuento', 'pago_con',
])

const COLUMNAS_FECHA = new Set([
  'fecha', 'fecha_inicio', 'fecha_fin', 'creado_en', 'actualizado_en', 'dia',
  'fecha_compra', 'fecha_venta', 'fecha_corte', 'fecha_movimiento',
])

const UNIDADES_DECIMALES = new Set(['kg', 'kilogramo', 'kilogramos', 'litro', 'litros', 'l'])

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

/** Convierte fechas ISO (o Date) al formato mexicano dd/MM/yyyy [HH:mm]. */
export function formatFechaMX(value: unknown): string {
  if (value === null || value === undefined || value === '') return ''
  if (value instanceof Date) {
    if (Number.isNaN(value.getTime())) return ''
    const pad = (n: number) => String(n).padStart(2, '0')
    const base = `${pad(value.getDate())}/${pad(value.getMonth() + 1)}/${value.getFullYear()}`
    const conHora = value.getHours() !== 0 || value.getMinutes() !== 0
    return conHora ? `${base} ${pad(value.getHours())}:${pad(value.getMinutes())}` : base
  }
  const texto = String(value).trim()
  const coincidencia = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?/.exec(texto)
  if (coincidencia) {
    const [, anio, mes, dia, hora] = coincidencia
    return `${dia}/${mes}/${anio}${hora ? ` ${hora}` : ''}`
  }
  return texto
}

/** Quita ruido visual a números enteros o decimales compactos. */
export function formatCompactNumber(value: unknown): string {
  if (value === null || value === undefined) return ''
  if (typeof value === 'boolean') return value ? 'Sí' : 'No'
  let numero: number
  if (typeof value === 'number') {
    numero = value
  } else {
    const texto = String(value).trim()
    if (!texto) return ''
    if (/[a-zA-Z$%:/]/.test(texto)) return String(value)
    numero = Number(texto.replace(/,/g, ''))
  }
  if (!Number.isFinite(numero)) return String(value)
  const redondeado = Math.round(numero * 100) / 100
  if (Math.abs(redondeado - Math.round(redondeado)) < 1e-9) return String(Math.round(redondeado))
  return redondeado.toFixed(2).replace(/0+$/, '').replace(/\.$/, '')
}

/** Formatea cantidades; el granel se muestra en gramos o kg. */
export function formatearCantidad(value: unknown, unidad?: unknown): string {
  const unidadL = String(unidad ?? '').trim().toLowerCase()
  const numero = Number(value)
  const seguro = Number.isFinite(numero) ? numero : 0
  if (unidadL === 'granel') {
    const gramos = Math.round(seguro)
    if (gramos >= 1000 && gramos % 1000 === 0) return `${gramos / 1000} kg`
    if (gramos >= 1000) return `${gramos / 1000} kg`
    return `${gramos.toLocaleString('es-MX')} g`
  }
  if (UNIDADES_DECIMALES.has(unidadL)) return formatCompactNumber(seguro)
  return formatCompactNumber(Math.round(seguro))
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

  if (COLUMNAS_FECHA.has(colL) || colL.startsWith('fecha') || colL === 'dia') {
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

export function descargarCsv(data: TableData, nombre: string): void {
  const contextoPorFila = data.rows.map((fila) => contextoFila(data.columns, fila))

  // Los saltos de línea se reemplazan por espacios antes de exportar.
  const escapar = (valor: unknown) => {
    const texto = sanitizarFormulaCsv(
      String(valor ?? '').replace(/\r\n?|\n/g, ' '),
    ).replace(/"/g, '""')
    return `"${texto}"`
  }

  const lineas = [
    data.columns.map((columna) => escapar(prettyColumnName(columna))).join(','),
    ...data.rows.map((fila, indiceFila) =>
      data.columns
        .map((columna, indiceColumna) =>
          escapar(formatearCelda(columna, fila[indiceColumna], contextoPorFila[indiceFila])),
        )
        .join(','),
    ),
  ]

  const blob = new Blob([`\ufeff${lineas.join('\r\n')}`], { type: 'text/csv;charset=utf-8;' })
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

export const dinero = (valor: unknown) => formatearDinero(valor)

export const numero = (valor: unknown) =>
  new Intl.NumberFormat('es-MX', { maximumFractionDigits: 2 }).format(Number(valor) || 0)

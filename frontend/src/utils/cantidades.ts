const UNIDADES_DECIMALES = new Set(['kg', 'kilogramo', 'kilogramos', 'litro', 'litros', 'l'])

export function stockBajo(stock: number, minimo: unknown): boolean {
  const limite = Number(minimo)
  return stock > 0 && stock <= (limite > 0 ? limite : 5)
}

export function numeroSeguro(valor: unknown): number {
  const numero = typeof valor === 'number' ? valor : Number(valor)
  return Number.isFinite(numero) ? numero : 0
}

export function esGranelUnidad(unidad: unknown): boolean {
  return String(unidad ?? '').trim().toLowerCase() === 'granel'
}

export function esProductoGranel(unidad: unknown, indicador: unknown): boolean {
  return numeroSeguro(indicador) === 1 || esGranelUnidad(unidad)
}

export function unidadCorta(unidad: unknown): string {
  return esGranelUnidad(unidad) ? 'g' : 'pzas.'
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

function formatearCantidad(
  vista: 'carrito' | 'tabla' | 'inventario',
  valor: unknown,
  unidad?: unknown,
  granel?: boolean,
): string {
  const numero = numeroSeguro(valor)
  const carrito = vista === 'carrito'
  const inventario = vista === 'inventario'
  const porPeso = carrito ? (granel ?? esGranelUnidad(unidad)) : granel || esGranelUnidad(unidad)
  const entero = carrito ? Math.trunc(numero) : Math.round(numero)

  if (porPeso) {
    // En inventario se conservan los gramos salvo en kilos exactos.
    const enKilos = inventario ? numero >= 1000 && numero % 1000 === 0 : entero >= 1000
    if (enKilos) {
      const kilos = entero / 1000
      return `${kilos} kg`
    }
    return (carrito ? String(entero) : entero.toLocaleString('es-MX')) + ' g'
  }

  if (inventario) return numero.toLocaleString('es-MX', { maximumFractionDigits: 2 })
  if (UNIDADES_DECIMALES.has(String(unidad ?? '').trim().toLowerCase())) return formatCompactNumber(numero)
  return String(entero)
}

export const cantidadCarrito = formatearCantidad.bind(null, 'carrito')
export const cantidadTabla = formatearCantidad.bind(null, 'tabla')
export const cantidadInventario = formatearCantidad.bind(null, 'inventario')

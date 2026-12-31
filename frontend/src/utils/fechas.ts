/** Fecha local ISO (evita el desfase UTC de toISOString en horas nocturnas MX). */
export function isoLocal(fecha: Date): string {
  const anio = fecha.getFullYear()
  const mes = String(fecha.getMonth() + 1).padStart(2, '0')
  const dia = String(fecha.getDate()).padStart(2, '0')
  return `${anio}-${mes}-${dia}`
}

export function fechaHoraLocal(valor: string): string {
  return new Date(valor).toLocaleString('es-MX')
}

export function hoy(): string {
  return isoLocal(new Date())
}

export function haceDias(dias: number): string {
  const fecha = new Date()
  fecha.setDate(fecha.getDate() - dias)
  return isoLocal(fecha)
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

/** Sólo fechas ISO reales: el backend hace CAST(? AS date) y rechazaría basura. */
export function fechaDesdeQuery(valor: string | null): string {
  if (!valor || !/^\d{4}-\d{2}-\d{2}$/.test(valor)) return ''
  const [anio, mes, dia] = valor.split('-').map(Number)
  const fecha = new Date(Date.UTC(anio, mes - 1, dia))
  return fecha.getUTCFullYear() === anio &&
    fecha.getUTCMonth() === mes - 1 &&
    fecha.getUTCDate() === dia
    ? valor
    : ''
}

/** Valida la fecha de los formularios con la misma regla que los filtros ISO. */
export function fechaLegacyAIso(texto: string): string | null {
  const partes = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(texto.trim())
  if (!partes) return null
  const [, dia, mes, anio] = partes
  return fechaDesdeQuery([anio, mes, dia].join('-')) || null
}

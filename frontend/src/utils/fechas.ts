/** Fecha local ISO (evita el desfase UTC de toISOString en horas nocturnas MX). */
function isoLocal(fecha: Date): string {
  const anio = fecha.getFullYear()
  const mes = String(fecha.getMonth() + 1).padStart(2, '0')
  const dia = String(fecha.getDate()).padStart(2, '0')
  return `${anio}-${mes}-${dia}`
}

export function hoy(): string {
  return isoLocal(new Date())
}

export function haceDias(dias: number): string {
  const fecha = new Date()
  fecha.setDate(fecha.getDate() - dias)
  return isoLocal(fecha)
}

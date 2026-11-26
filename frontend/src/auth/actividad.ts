/** Control de inactividad compartido entre pestañas mediante localStorage. */
export const CLAVE_ACTIVIDAD = 'mini_super_ultima_actividad'

const minutos = Number(import.meta.env.VITE_IDLE_MINUTES ?? 30)
export const MS_INACTIVIDAD =
  Number.isFinite(minutos) && minutos > 0 ? minutos * 60_000 : 30 * 60_000

let ultimaEscritura = 0

export function marcarActividad(forzar = false): void {
  const ahora = Date.now()
  if (!forzar && ahora - ultimaEscritura < 5_000) return
  ultimaEscritura = ahora
  try {
    localStorage.setItem(CLAVE_ACTIVIDAD, String(ahora))
  } catch {
    // localStorage puede estar bloqueado; la sesión sigue funcionando.
  }
}

export function limpiarActividad(): void {
  try {
    localStorage.removeItem(CLAVE_ACTIVIDAD)
  } catch {
    // Sin almacenamiento no hay nada que limpiar.
  }
}

export function inactividadExpirada(ahora = Date.now()): boolean {
  try {
    const guardada = Number(localStorage.getItem(CLAVE_ACTIVIDAD))
    if (!Number.isFinite(guardada) || guardada <= 0) return false
    return ahora - guardada >= MS_INACTIVIDAD
  } catch {
    return false
  }
}
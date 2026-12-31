import axios from 'axios'
import type { CellValue, TableData } from '../types'

// La app de escritorio sirve la UI y la API en el MISMO puerto, así que las
// peticiones son relativas y no hay problemas de CORS con puertos aleatorios.
export const API_URL = import.meta.env.VITE_API_URL ?? ''

const client = axios.create({
  baseURL: API_URL,
  timeout: 30000,
  withCredentials: true,
  headers: { 'X-Requested-With': 'XMLHttpRequest' },
})

// La sesion viaja en una cookie HttpOnly; no se guardan tokens en localStorage.
client.interceptors.response.use(
  (response) => response,
  (error) => {
    const url = String(error.config?.url ?? '')
    const esSesion = url.includes('/auth/me')
    if (error.response?.status === 423 && !esSesion) window.dispatchEvent(new Event('sesion-bloqueada'))
    if (error.response?.status === 503) window.dispatchEvent(new Event('bd-no-disponible'))
    if (error.response?.status === 401 && !url.includes('/auth/login') && !esSesion) {
      if (window.location.pathname !== '/login') window.location.assign('/login')
    }
    return Promise.reject(error)
  },
)

export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail: unknown = error.response?.data?.detail
    if (typeof detail === 'string') return detail
    // FastAPI puede devolver detail como lista de errores de validación.
    if (Array.isArray(detail) && detail.length) {
      const primero = detail[0] as { msg?: unknown }
      if (typeof primero?.msg === 'string') return primero.msg
    }
    if (detail && typeof detail === 'object' && 'msg' in detail) {
      const msg = (detail as { msg?: unknown }).msg
      if (typeof msg === 'string') return msg
    }
    return error.message
  }
  return error instanceof Error ? error.message : String(error)
}

export function objectsToTable(items: Record<string, unknown>[]): TableData {
  // Se unen las claves de todas las filas: la primera fila puede venir con
  // campos opcionales vacíos y ocultar columnas presentes más adelante.
  const columns: string[] = []
  for (const item of items) {
    for (const clave of Object.keys(item)) {
      if (!columns.includes(clave)) columns.push(clave)
    }
  }
  const rows = items.map((item) => columns.map((col) => item[col] as CellValue))
  return { columns, rows, total: rows.length }
}

export default client

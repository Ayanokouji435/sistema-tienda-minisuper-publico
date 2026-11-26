export type CellValue = string | number | boolean | null | undefined

export interface TableData {
  columns: string[]
  rows: CellValue[][]
  total: number
}

export interface AuthUser {
  id_empleado: number
  nombre: string
  usuario: string
  rol: string
  [key: string]: unknown
}

export interface Resumen {
  [key: string]: unknown
}

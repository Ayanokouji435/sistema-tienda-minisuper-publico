import axios from 'axios'
import client, { errorMessage } from './client'
import { descargarBlob } from '../utils/csv'

export async function descargarArchivo(url: string, nombre: string) {
  const { data, headers } = await client.get<Blob>(url, { responseType: 'blob' })
  const tipo = headers['content-type'] as string || 'application/octet-stream'
  descargarBlob(data.type ? data : new Blob([data], { type: tipo }), nombre)
}

/** Con responseType='blob' el detail de FastAPI llega como blob: se decodifica. */
export async function errorDescarga(err: unknown): Promise<string> {
  if (axios.isAxiosError(err) && err.response?.data instanceof Blob) {
    const texto = await err.response.data.text()
    try {
      const cuerpo = JSON.parse(texto) as { detail?: unknown }
      if (typeof cuerpo.detail === 'string') return cuerpo.detail
    } catch { /* no era JSON: se usa el texto plano */ }
    return texto || errorMessage(err)
  }
  return errorMessage(err)
}

import { useState } from 'react'
import { Link } from 'react-router-dom'
import client, { objectsToTable } from '../api/client'
import { useAccion } from '../api/useAccion'
import { DataTable } from './ui/DataTable'

type Respuesta = { titulo: string; ruta: string; filas: Record<string, unknown>[]; total: number }

export function Asistente() {
  const [pregunta, escribir] = useState('')
  const [datos, mostrar] = useState<Respuesta>()
  const { ocupado, error, ejecutar } = useAccion()
  function consultar(texto: string) {
    escribir(texto)
    void ejecutar(async () => {
      mostrar(undefined)
      mostrar((await client.post<Respuesta>('/api/dashboard/consultar', { pregunta: texto })).data)
    })
  }
  return <details className="card p-4 text-sm">
    <summary className="cursor-pointer font-semibold">Asistente de la tienda · consultar datos locales</summary>
    <form className="my-3 flex flex-wrap gap-2" onSubmit={e => { e.preventDefault(); consultar(pregunta) }}>
      <input className="input min-w-48 flex-1" aria-label="Consulta de la tienda" placeholder="¿Cuánto gané esta semana?"
        required maxLength={180} value={pregunta} onChange={e => escribir(e.target.value)} />
      <button className="btn btn-primary" disabled={ocupado || !pregunta.trim()}>Consultar</button>
    </form>
    <div className="flex flex-wrap gap-2">
      {['Resumen de hoy', '¿Qué comprar?', '¿Qué vence?', 'Productos más vendidos del mes', 'Pronóstico de 30 días'].map(q =>
        <button className="btn btn-ghost" key={q} disabled={ocupado} onClick={() => consultar(q)}>{q}</button>)}
    </div>
    {error && <p role="alert">{error}</p>}
    <div aria-live="polite">{ocupado ? 'Consultando…' : datos && <>
      <p className="my-3 font-semibold">{datos.titulo} · <Link className="underline" to={datos.ruta}>Ver detalle</Link></p>
      {datos.total > 12 && <p>Primeros 12 de {datos.total} resultados</p>}
      {datos.total ? <DataTable data={objectsToTable(datos.filas)} /> : <p>Sin resultados.</p>}
    </>}</div>
  </details>
}

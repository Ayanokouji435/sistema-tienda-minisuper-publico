import { useEffect, useState } from 'react'
import { Download } from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { ConfirmDialog } from './ui/ConfirmDialog'

export function Actualizacion() {
  const [version, setVersion] = useState<string | null>(null)
  const [confirmar, setConfirmar] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const controlador = new AbortController()
    async function comprobar() {
      try {
        const { data } = await client.get('/api/config/actualizaciones/estado', { signal: controlador.signal })
        setVersion(data.disponible)
      } catch {
        // Sin conexión se mantiene el aviso hasta la siguiente consulta.
      }
    }
    void comprobar()
    const id = window.setInterval(comprobar, 60000)
    return () => {
      controlador.abort()
      window.clearInterval(id)
    }
  }, [])

  async function instalar() {
    if (ocupado) return
    setConfirmar(false)
    setOcupado(true)
    setError('')
    try {
      await client.post('/api/config/actualizaciones/instalar', null, { params: { version }, timeout: 0 })
    } catch (err) {
      setError(errorMessage(err))
      setOcupado(false)
    }
  }

  if (!version) return null
  return (
    <section className="card flex flex-wrap items-center justify-between gap-3 p-4">
      <div>
        <p className="font-semibold">Versión {version} lista para instalar</p>
        {error && <p role="alert" className="text-red-600">{error}</p>}
      </div>
      <button type="button" className="btn btn-primary" disabled={ocupado} onClick={() => setConfirmar(true)}>
        <Download className="h-4 w-4" aria-hidden="true" />
        {ocupado ? 'Comprobando respaldo…' : 'Instalar actualización'}
      </button>
      <ConfirmDialog
        abierto={confirmar}
        titulo={`¿Instalar la versión ${version}?`}
        mensaje="Termina los cobros y guarda tu trabajo. Primero se creará y probará un respaldo. Si la prueba pasa, la aplicación se cerrará y se abrirá el instalador."
        textoConfirmar="Instalar actualización"
        onCancelar={() => setConfirmar(false)}
        onConfirmar={instalar}
      />
    </section>
  )
}

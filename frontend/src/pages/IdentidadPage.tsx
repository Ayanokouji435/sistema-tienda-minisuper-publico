import { Impresora } from '../components/Impresora'
import { useEffect, useState, type FormEvent } from 'react'
import { Save } from 'lucide-react'
import { errorMessage } from '../api/client'
import { rutaLogo, useIdentidad } from '../Identidad'

type CambioLogo = File | 'quitar' | null

function CampoLogo({ nombre, descripcion, actual, heredado, personalizado, cambio, elegir }: {
  nombre: string
  descripcion: string
  actual: string
  heredado: string
  personalizado: boolean
  cambio: CambioLogo
  elegir: (valor: CambioLogo) => void
}) {
  const [vista, setVista] = useState('')
  const archivo = cambio instanceof File ? cambio : null
  useEffect(() => {
    if (!archivo) {
      setVista('')
      return
    }
    const url = URL.createObjectURL(archivo)
    setVista(url)
    return () => URL.revokeObjectURL(url)
  }, [archivo])

  const imagen = vista || rutaLogo(cambio === 'quitar' ? heredado : actual)
  return (
    <div className="flex min-w-0 flex-col items-start gap-2 rounded-xl border border-slate-200 p-4 dark:border-slate-700">
      <label className="text-sm font-semibold" htmlFor={nombre}>{nombre === 'principal' ? 'Logo principal' : 'Logo secundario'}</label>
      <p className="text-sm text-slate-500 dark:text-slate-400">{descripcion}</p>
      {imagen ? (
        <img src={imagen} alt="Vista previa del logo" className="h-24 w-24 object-contain" />
      ) : (
        <span className="text-sm text-slate-500">Sin logo</span>
      )}
      <input
        id={nombre}
        type="file"
        accept="image/png,image/webp"
        className="w-full min-w-0 text-sm"
        onChange={(event) => {
          const archivo = event.currentTarget.files?.[0]
          if (archivo) elegir(archivo)
          event.currentTarget.value = ''
        }}
      />
      {cambio instanceof File && <span className="max-w-full break-all text-xs">{cambio.name}</span>}
      {(personalizado || cambio) && (
        <button
          type="button"
          className="text-sm font-semibold text-brand-700 underline dark:text-brand-300"
          onClick={() => elegir(cambio ? null : 'quitar')}
        >
          {cambio ? 'Deshacer cambio del logo' : 'Quitar logo'}
        </button>
      )}
    </div>
  )
}

export function IdentidadPage() {
  const { marca, guardar } = useIdentidad()
  const [nombre, setNombre] = useState(marca.nombre)
  const [subtitulo, setSubtitulo] = useState(marca.subtitulo)
  const [principal, setPrincipal] = useState<CambioLogo>(null)
  const [secundario, setSecundario] = useState<CambioLogo>(null)
  const [guardando, setGuardando] = useState(false)
  const [mensaje, setMensaje] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    setNombre(marca.nombre)
    setSubtitulo(marca.subtitulo)
  }, [marca.nombre, marca.subtitulo])

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setMensaje('')
    if (!nombre.trim()) {
      setError('Escribe el nombre de la tienda.')
      return
    }
    const formulario = new FormData()
    formulario.set('nombre', nombre.trim())
    formulario.set('subtitulo', subtitulo.trim())
    const textos = new FormData(event.currentTarget)
    for (const campo of ['pie_ticket', 'pie_reporte']) formulario.set(campo, String(textos.get(campo) ?? '').trim() || ' ')
    for (const [tipo, cambio] of [['principal', principal], ['secundario', secundario]] as const) {
      if (cambio instanceof File) {
        if (cambio.size > 2 * 1024 * 1024) {
          setError('Cada logo debe pesar como máximo 2 MB.')
          return
        }
        formulario.set(tipo, cambio)
      } else if (cambio === 'quitar') {
        formulario.set(`quitar_${tipo}`, 'true')
      }
    }
    setGuardando(true)
    try {
      await guardar(formulario)
      setPrincipal(null)
      setSecundario(null)
      setMensaje('Se guardó la identidad de la tienda.')
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setGuardando(false)
    }
  }

  return (
    <div className="max-w-4xl space-y-4">
    <form className="card max-w-4xl space-y-5 p-5 sm:p-7" onSubmit={enviar}>
      <p className="text-sm text-slate-600 dark:text-slate-300">Personaliza el nombre y los logos que se muestran en la aplicación y en los documentos de la tienda.</p>
      <fieldset disabled={guardando} className="space-y-5">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="grid gap-1.5 text-sm font-semibold">
            Nombre de la tienda
            <input className="input" value={nombre} onChange={(event) => setNombre(event.target.value)} maxLength={70} required />
          </label>
          <label className="grid gap-1.5 text-sm font-semibold">
            Subtítulo (opcional)
            <input className="input" value={subtitulo} onChange={(event) => setSubtitulo(event.target.value)} maxLength={70} />
          </label>
        </div>
        <p className="text-sm text-slate-600 dark:text-slate-300">Usa PNG o WebP con fondo transparente, de hasta 2 MB. Sin logo se muestra solo el nombre.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <CampoLogo nombre="principal" descripcion="Menú, panel y tickets." actual={marca.logo_principal} heredado="" personalizado={marca.principal_personalizado} cambio={principal} elegir={setPrincipal} />
          <CampoLogo nombre="secundario" descripcion="Acceso, PDF y Excel. Si lo dejas vacío se usará el principal." actual={marca.secundario_personalizado ? marca.logo_secundario : ''} heredado="" personalizado={marca.secundario_personalizado} cambio={secundario} elegir={setSecundario} />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="text-sm font-semibold">Mensaje al final del ticket
            <input key={marca.pie_ticket} className="input" name="pie_ticket" defaultValue={marca.pie_ticket} maxLength={120} />
          </label>
          <label className="text-sm font-semibold">Pie de reportes PDF y hojas impresas de Excel
            <input key={marca.pie_reporte} className="input" name="pie_reporte" defaultValue={marca.pie_reporte} maxLength={60} />
          </label>
        </div>
        <button className="btn btn-primary" type="submit">
          <Save className="h-4 w-4" aria-hidden="true" />
          {guardando ? 'Guardando…' : 'Guardar cambios'}
        </button>
      </fieldset>
      {error && <p role="alert" className="text-sm font-medium text-red-700 dark:text-red-300">{error}</p>}
      <p role="status" className="text-sm font-medium text-emerald-700 dark:text-emerald-300">{mensaje}</p>
    </form>
    <Impresora />
    </div>
  )
}

import { useRegistroHabilitado } from '../auth/useRegistroHabilitado'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { BarChart3, Boxes, CheckCircle2, LockKeyhole, ShieldCheck, Store } from 'lucide-react'
import { useAuth } from '../auth/AuthContext'
import { BotonAcceso, CampoAcceso, ErrorAcceso, PantallaAcceso } from '../auth/PantallaAcceso'
import { rutaLogo, useIdentidad } from '../Identidad'

const MAX_INTENTOS = 3
const SEGUNDOS_BLOQUEO = 30

export function LoginPage() {
  const { login, desbloquear, conPin, bdConectada } = useAuth()
  const { marca } = useIdentidad()
  const navigate = useNavigate()
  const location = useLocation()
  const mensajeExito = (location.state as { mensaje?: string } | null)?.mensaje ?? ''
  const [usuario, setUsuario] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [intentos, setIntentos] = useState(0)
  const [bloqueado, setBloqueado] = useState(false)
  const [segundos, setSegundos] = useState(0)
  const [enviando, setEnviando] = useState(false)
  const registroHabilitado = useRegistroHabilitado()
  const hayError = Boolean(error) || bloqueado
  const idError = 'login-error'

  // Bloqueo temporal en cliente: se libera solo sin cerrar la aplicacion.
  useEffect(() => {
    if (!bloqueado) return
    if (segundos <= 0) {
      setBloqueado(false)
      setIntentos(0)
      setError('')
      return
    }
    const temporizador = window.setTimeout(() => setSegundos((valor) => valor - 1), 1000)
    return () => window.clearTimeout(temporizador)
  }, [bloqueado, segundos])

  const enviar = async (event: FormEvent) => {
    event.preventDefault()
    setError('')
    if (bloqueado || bdConectada === false) return
    if (!usuario.trim() || !password) {
      setError('Ingresa tu usuario y contraseña.')
      return
    }
    setEnviando(true)
    try {
      await login(usuario.trim(), password)
      navigate('/', { replace: true })
    } catch (err: unknown) {
      const estado = (err as { response?: { status?: number } })?.response?.status
      if (estado === 503) return
      if (estado !== 401) {
        setError(estado === 429
          ? 'Demasiados intentos. Espera un momento antes de volver a intentarlo.'
          : 'No se pudo iniciar sesión. Verifica tus datos e intenta de nuevo.')
        return
      }
      const nuevosIntentos = intentos + 1
      setIntentos(nuevosIntentos)
      setError(`Usuario o contraseña incorrectos. Intento ${nuevosIntentos} de ${MAX_INTENTOS}.`)
      if (nuevosIntentos >= MAX_INTENTOS) {
        setBloqueado(true)
        setSegundos(SEGUNDOS_BLOQUEO)
      }
    } finally {
      setEnviando(false)
    }
  }

  const mensajeError = bloqueado
    ? `Demasiados intentos. Intenta de nuevo en ${segundos} s.`
    : error

  return (
    <PantallaAcceso portada={<>
        <div className="login-orb right-1/3 top-1/2 h-52 w-52 bg-emerald-400/15" />
        <div className="relative flex items-center gap-4">
          {marca.logo_secundario && <img src={rutaLogo(marca.logo_secundario)} alt="" className="h-20 w-20 shrink-0 object-contain" />}
          <div className="min-w-0">
            <p className="break-words text-xl font-bold">{marca.nombre}</p>
            {marca.subtitulo && <p className="break-words text-sm text-white/60">{marca.subtitulo}</p>}
          </div>
        </div>

        <div className="relative max-w-lg">
          <p className="mb-4 inline-flex max-w-full items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-xs font-semibold ring-1 ring-white/15">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0">Panel de gestión moderno</span>
          </p>
          <h1 className="text-4xl font-bold leading-tight tracking-tight">
            Todo tu negocio,
            <br />
            <span className="text-brand-200">en una sola vista.</span>
          </h1>
          <p className="mt-5 text-sm leading-relaxed text-white/65">
            Ventas, inventario, reportes y respaldos con tablas rápidas y gráficas claras
            para tomar mejores decisiones cada día.
          </p>
          <div className="mt-9 grid gap-3 sm:grid-cols-2">
            {[
              { icono: BarChart3, texto: 'Métricas en tiempo real' },
              { icono: Boxes, texto: 'Control de inventario' },
              { icono: ShieldCheck, texto: 'Acceso por roles' },
              { icono: Store, texto: 'Corte de caja sencillo' },
            ].map(({ icono: Icono, texto }) => (
              <div key={texto} className="flex items-center gap-2.5 rounded-xl bg-white/5 px-3 py-2.5 text-sm ring-1 ring-white/10">
                <Icono className="h-4 w-4 shrink-0 text-brand-200" />
                <span className="min-w-0">{texto}</span>
              </div>
            ))}
          </div>
        </div>
    </>}>
      <div className="mb-7 pr-12">
        <div className="mb-4 hidden justify-center lg:flex">
          <div className="grid h-14 w-14 place-items-center rounded-2xl bg-brand-50 text-brand-600 dark:bg-slate-800">
            <LockKeyhole className="h-6 w-6" />
          </div>
        </div>
        <div className="flex items-center gap-3 lg:mt-4 lg:justify-center">
          {marca.logo_secundario && <img src={rutaLogo(marca.logo_secundario)} alt="" className="h-10 w-10 lg:hidden shrink-0 object-contain" />}
          <div className="min-w-0">
            <p className="mb-1 break-words font-semibold text-brand-600 lg:hidden">{marca.nombre}</p>
            <h2 className="text-2xl font-bold text-ink-900 dark:text-white">Bienvenido de nuevo</h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">Ingresa con tu cuenta para continuar</p>
          </div>
        </div>
      </div>

      {mensajeExito && (
        <div
          role="status"
          className="mb-5 flex items-start gap-2 whitespace-pre-line break-words rounded-xl bg-emerald-50 px-3 py-2.5 text-sm text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
        >
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          <span className="min-w-0 flex-1">{mensajeExito}</span>
        </div>
      )}

      {conPin && <form className="mb-5 space-y-3" onSubmit={async e => {
        e.preventDefault()
        if (enviando) return
        const pin = String(new FormData(e.currentTarget).get('pin'))
        e.currentTarget.reset()
        setEnviando(true)
        try {
          await desbloquear(pin)
        } catch {
          setError('Revisa tu PIN. Después de cinco intentos necesitas tu contraseña.')
        } finally {
          setEnviando(false)
        }
      }}>
        <label className="label">Sesión bloqueada · PIN personal
          <input className="input" required name="pin" type="password" inputMode="numeric"
            autoComplete="off" pattern="[0-9]{6,10}" maxLength={10} />
        </label>
        <button className="btn btn-primary w-full" disabled={enviando || bdConectada === false}>Desbloquear</button>
        <p className="text-xs">También puedes iniciar sesión con usuario y contraseña.</p>
      </form>}
      <form onSubmit={enviar} className="space-y-5">
        <CampoAcceso id="usuario" etiqueta="Usuario" ejemplo="Tu usuario"
          completar="username" valor={usuario} cambiar={setUsuario} error={hayError ? idError : undefined} />
        <CampoAcceso id="password" etiqueta="Contraseña" ejemplo="Tu contraseña"
          completar="current-password" valor={password} cambiar={setPassword} error={hayError ? idError : undefined} />
        {error && <ErrorAcceso id={idError} mensaje={mensajeError} />}
        {bdConectada === false && (
          <p role="status" className="text-sm text-amber-700">Reconectando con la base de datos…</p>
        )}
        <BotonAcceso enviando={enviando} bloqueado={bloqueado || bdConectada === false} texto="Iniciar sesión" progreso="Ingresando…" />
      </form>

      {registroHabilitado && (
        <div className="mt-5 flex flex-col items-center gap-1.5 border-t border-slate-100 pt-5 text-center dark:border-slate-700">
          <p className="text-xs text-slate-500 dark:text-slate-400">¿No tienes cuenta?</p>
          <Link to="/registro" className="text-sm font-semibold text-brand-600 hover:underline dark:text-brand-200">
            Crear cuenta de consulta
          </Link>
          <p className="text-xs text-slate-400 dark:text-slate-500">Solo permite ver inventario y stock.</p>
        </div>
      )}
    </PantallaAcceso>
  )
}

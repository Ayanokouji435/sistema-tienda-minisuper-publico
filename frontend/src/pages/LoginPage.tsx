import { useEffect, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { AlertCircle, BarChart3, Boxes, CheckCircle2, LoaderCircle, LockKeyhole, ShieldCheck, Store, UserRound } from 'lucide-react'
import client from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { ThemeToggle } from '../components/ui/ThemeToggle'
import { rutaLogo, useIdentidad } from '../Identidad'

const MAX_INTENTOS = 3
const SEGUNDOS_BLOQUEO = 30

export function LoginPage() {
  const { login, bdConectada } = useAuth()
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
  const [registroHabilitado, setRegistroHabilitado] = useState(false)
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

  useEffect(() => {
    let vigente = true
    client.get<{ habilitado: boolean }>('/api/auth/register-status')
      .then(({ data }) => { if (vigente) setRegistroHabilitado(data.habilitado) })
      .catch(() => { if (vigente) setRegistroHabilitado(false) })
    return () => { vigente = false }
  }, [])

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
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <section className="relative hidden overflow-hidden bg-gradient-to-br from-ink-900 via-[#152246] to-brand-700 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="login-orb -right-24 -top-24 h-96 w-96 bg-brand-400/40" />
        <div className="login-orb retrasado -bottom-32 -left-20 h-96 w-96 bg-sky-400/25" />
        <div className="login-orb right-1/3 top-1/2 h-52 w-52 bg-emerald-400/15" />
        <div className="relative flex items-center gap-4">
          <div className="grid h-20 w-20 shrink-0 place-items-center rounded-2xl bg-white/95 p-1.5 shadow-2xl shadow-indigo-950/30 ring-1 ring-white/40 backdrop-blur">
            <img
              src={rutaLogo(marca.logo_principal)}
              alt=""
              className="h-full w-full rounded-xl object-contain"
            />
          </div>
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
        <p className="relative text-xs text-white/40">© {new Date().getFullYear()} {marca.nombre} · Sistema interno</p>
      </section>

      <section className="flex items-center justify-center bg-slate-50 px-5 py-12 dark:bg-slate-950">
        <div className="w-full max-w-md">
          <div className="card relative bg-white/95 p-7 shadow-2xl backdrop-blur sm:p-9 dark:bg-slate-900 dark:ring-1 dark:ring-slate-700">
            <div className="absolute right-4 top-4 z-10">
              <ThemeToggle compact />
            </div>
            <div className="mb-7 pr-12">
              <div className="mb-4 hidden justify-center lg:flex">
                <div className="grid h-14 w-14 place-items-center rounded-2xl bg-brand-50 text-brand-600 dark:bg-slate-800">
                  <LockKeyhole className="h-6 w-6" />
                </div>
              </div>
              <div className="flex items-center gap-3 lg:mt-4 lg:justify-center">
                <img
                  src={rutaLogo(marca.logo_secundario)}
                  alt={marca.nombre}
                  className="h-12 w-12 shrink-0 rounded-xl object-contain shadow-sm ring-1 ring-slate-200 lg:hidden dark:ring-slate-600"
                />
                <div className="min-w-0">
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

            <form onSubmit={enviar} className="space-y-5">
              <div>
                <label className="label dark:text-slate-300" htmlFor="usuario">Usuario</label>
                <div className="relative">
                  <UserRound className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    id="usuario"
                    className="input input--icono pl-9 dark:border-slate-600 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-400"
                    autoComplete="username"
                    placeholder="Tu usuario"
                    aria-invalid={hayError}
                    aria-describedby={hayError ? idError : undefined}
                    value={usuario}
                    onChange={(event) => setUsuario(event.target.value)}
                  />
                </div>
              </div>
              <div>
                <label className="label dark:text-slate-300" htmlFor="password">Contraseña</label>
                <div className="relative">
                  <LockKeyhole className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    id="password"
                    type="password"
                    className="input input--icono pl-9 dark:border-slate-600 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-400"
                    autoComplete="current-password"
                    placeholder="Tu contraseña"
                    aria-invalid={hayError}
                    aria-describedby={hayError ? idError : undefined}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                  />
                </div>
              </div>

              {error && (
                <div
                  id={idError}
                  role="alert"
                  aria-live="assertive"
                  className="flex items-start gap-2 rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-700 dark:bg-rose-950/50 dark:text-rose-300"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span className="min-w-0 flex-1 break-words">{mensajeError}</span>
                </div>
              )}

              {bdConectada === false && (
                <p role="status" className="text-sm text-amber-700">Reconectando con la base de datos…</p>
              )}
              <button type="submit" className="btn btn-primary flex w-full items-center justify-center !py-3" disabled={enviando || bloqueado || bdConectada === false}>
                <span className="inline-flex items-center justify-center gap-2">
                  {enviando ? <LoaderCircle className="h-4 w-4 shrink-0 animate-spin" /> : null}
                  {enviando ? 'Ingresando…' : 'Iniciar sesión'}
                </span>
              </button>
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
          </div>
        </div>
      </section>
    </div>
  )
}

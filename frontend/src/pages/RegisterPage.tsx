import { useEffect, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { AlertCircle, ArrowLeft, LoaderCircle, LockKeyhole, ShieldCheck, UserPlus, UserRound } from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { ThemeToggle } from '../components/ui/ThemeToggle'
import { rutaLogo, useIdentidad } from '../Identidad'

interface RegistroExito {
  mensaje: string
}

export function RegisterPage() {
  const navigate = useNavigate()
  const { marca } = useIdentidad()
  const [nombre, setNombre] = useState('')
  const [usuario, setUsuario] = useState('')
  const [password, setPassword] = useState('')
  const [confirmar, setConfirmar] = useState('')
  const [error, setError] = useState('')
  const [enviando, setEnviando] = useState(false)
  const [registroHabilitado, setRegistroHabilitado] = useState<boolean | null>(null)
  const hayError = Boolean(error)
  const idError = 'registro-error'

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
    if (!registroHabilitado) {
      setError('El registro público está deshabilitado.')
      return
    }

    if (!nombre.trim()) {
      setError('El nombre completo es obligatorio.')
      return
    }
    if (!usuario.trim()) {
      setError('El usuario es obligatorio.')
      return
    }
    if (/\s/.test(usuario.trim())) {
      setError('El usuario ingresado no es válido (no debe contener espacios).')
      return
    }
    if (password.length < 8) {
      setError('La contraseña debe tener al menos 8 caracteres.')
      return
    }
    if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
      setError('La contraseña debe combinar letras y números.')
      return
    }
    if (password.trim().toLowerCase() === usuario.trim().toLowerCase()) {
      setError('La contraseña no puede ser igual al usuario.')
      return
    }
    if (password !== confirmar) {
      setError('La confirmación de contraseña no es válida.')
      return
    }

    setEnviando(true)
    try {
      const respuesta = await client.post<RegistroExito>('/api/auth/register', {
        nombre: nombre.trim(),
        usuario: usuario.trim(),
        password,
        confirmar_password: confirmar,
      })
      navigate('/login', {
        replace: true,
        state: { mensaje: respuesta.data.mensaje || 'Cuenta creada. Ya puedes iniciar sesión.' },
      })
    } catch (err: unknown) {
      setError(errorMessage(err))
    } finally {
      setEnviando(false)
    }
  }

  return (
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <section className="relative hidden overflow-hidden bg-gradient-to-br from-ink-900 via-[#152246] to-brand-700 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="login-orb -right-24 -top-24 h-96 w-96 bg-brand-400/40" />
        <div className="login-orb retrasado -bottom-32 -left-20 h-96 w-96 bg-sky-400/25" />
        <div className="relative flex items-center gap-3">
          <div className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-white/10 ring-1 ring-white/20 backdrop-blur">
            {marca.logo_principal && <img src={rutaLogo(marca.logo_principal)} alt="" className="h-11 w-11 shrink-0 object-contain" />}
          </div>
          <div className="min-w-0">
            <p className="break-words font-bold">{marca.nombre}</p>
            {marca.subtitulo && <p className="break-words text-xs text-white/60">{marca.subtitulo}</p>}
          </div>
        </div>

        <div className="relative max-w-lg">
          <p className="mb-4 inline-flex max-w-full items-center gap-2 rounded-full bg-white/10 px-3 py-1 text-xs font-semibold ring-1 ring-white/15">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
            <span className="min-w-0">Cuenta de solo consulta</span>
          </p>
          <h1 className="text-4xl font-bold leading-tight tracking-tight">
            Crear cuenta de consulta
          </h1>
          <p className="mt-5 text-sm leading-relaxed text-white/65">
            Esta cuenta solo permite ver inventario y stock. No puede realizar ventas,
            compras ni cambios en el sistema.
          </p>
        </div>
        <p className="relative text-xs text-white/40">© {new Date().getFullYear()} {marca.nombre} · Sistema interno</p>
      </section>

      <section className="flex items-center justify-center bg-slate-50 px-5 py-12 dark:bg-slate-950">
        <div className="w-full max-w-md">
          <div className="card relative bg-white/95 p-7 shadow-2xl backdrop-blur sm:p-9 dark:bg-slate-900 dark:ring-1 dark:ring-slate-700">
            <div className="absolute right-4 top-4 z-10">
              <ThemeToggle compact />
            </div>
            <div className="mb-7 pr-12 text-center">
              <div className="mx-auto mb-4 grid h-14 w-14 place-items-center rounded-2xl bg-brand-50 text-brand-600 dark:bg-slate-800">
                <UserPlus className="h-6 w-6" />
              </div>
              <h2 className="text-2xl font-bold text-ink-900 dark:text-white">Crear cuenta de consulta</h2>
              <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                Esta cuenta solo permite ver inventario y stock.
              </p>
            </div>

            {!registroHabilitado && (
              <div role="status" className="mb-5 rounded-xl bg-amber-50 px-3 py-2.5 text-sm text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                {registroHabilitado === null
                  ? 'Verificando disponibilidad del registro…'
                  : 'El registro público está deshabilitado. Contacta al administrador para obtener una cuenta.'}
              </div>
            )}

            <form onSubmit={enviar} className="space-y-5">
              <div>
                <label className="label dark:text-slate-300" htmlFor="registro-nombre">Nombre completo</label>
                <div className="relative">
                  <UserRound className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    id="registro-nombre"
                    className="input input--icono pl-9 dark:border-slate-600 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-400"
                    autoComplete="name"
                    placeholder="Tu nombre completo"
                    aria-invalid={hayError}
                    aria-describedby={hayError ? idError : undefined}
                    value={nombre}
                    onChange={(event) => setNombre(event.target.value)}
                  />
                </div>
              </div>
              <div>
                <label className="label dark:text-slate-300" htmlFor="registro-usuario">Usuario</label>
                <div className="relative">
                  <UserRound className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    id="registro-usuario"
                    className="input input--icono pl-9 dark:border-slate-600 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-400"
                    autoComplete="username"
                    placeholder="Nombre de usuario (sin espacios)"
                    aria-invalid={hayError}
                    aria-describedby={hayError ? idError : undefined}
                    value={usuario}
                    onChange={(event) => setUsuario(event.target.value)}
                  />
                </div>
              </div>
              <div>
                <label className="label dark:text-slate-300" htmlFor="registro-password">Contraseña</label>
                <div className="relative">
                  <LockKeyhole className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    id="registro-password"
                    type="password"
                    className="input input--icono pl-9 dark:border-slate-600 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-400"
                    autoComplete="new-password"
                    placeholder="Mínimo 8 caracteres"
                    aria-invalid={hayError}
                    aria-describedby={hayError ? idError : undefined}
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                  />
                </div>
              </div>
              <div>
                <label className="label dark:text-slate-300" htmlFor="registro-confirmar">Confirmar contraseña</label>
                <div className="relative">
                  <LockKeyhole className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    id="registro-confirmar"
                    type="password"
                    className="input input--icono pl-9 dark:border-slate-600 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-400"
                    autoComplete="new-password"
                    placeholder="Repite la contraseña"
                    aria-invalid={hayError}
                    aria-describedby={hayError ? idError : undefined}
                    value={confirmar}
                    onChange={(event) => setConfirmar(event.target.value)}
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
                  <span className="min-w-0 flex-1 break-words">{error}</span>
                </div>
              )}

              <button type="submit" className="btn btn-primary flex w-full items-center justify-center !py-3" disabled={enviando || !registroHabilitado}>
                <span className="inline-flex items-center justify-center gap-2">
                  {enviando ? <LoaderCircle className="h-4 w-4 shrink-0 animate-spin" /> : null}
                  {enviando ? 'Creando cuenta…' : 'Crear cuenta'}
                </span>
              </button>
            </form>

            <div className="mt-5 border-t border-slate-100 pt-5 text-center dark:border-slate-700">
              <button
                type="button"
                onClick={() => navigate('/login', { replace: true })}
                className="inline-flex items-center justify-center gap-2 rounded-xl px-3 py-2 text-sm text-slate-500 transition-colors hover:bg-slate-100 hover:text-ink-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white"
              >
                <ArrowLeft className="h-4 w-4 shrink-0" />
                Volver al inicio de sesión
              </button>
            </div>
          </div>
          <p className="mt-5 text-center text-xs text-slate-400 dark:text-slate-500">
            Solo permite ver inventario y stock · Uso interno de la tienda
          </p>
        </div>
      </section>
    </div>
  )
}

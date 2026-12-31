import type { ReactNode } from 'react'
import { AlertCircle, LoaderCircle, LockKeyhole, UserRound } from 'lucide-react'
import { ThemeToggle } from '../components/ui/ThemeToggle'
import { useIdentidad } from '../Identidad'

export function PantallaAcceso({ portada, children, pie }: {
  portada: ReactNode
  children: ReactNode
  pie?: ReactNode
}) {
  const { marca } = useIdentidad()
  return (
    <div className="grid min-h-screen lg:grid-cols-[1.05fr_1fr]">
      <section className="relative hidden overflow-hidden bg-gradient-to-br from-ink-900 via-[#152246] to-brand-700 p-12 text-white lg:flex lg:flex-col lg:justify-between">
        <div className="login-orb -right-24 -top-24 h-96 w-96 bg-brand-400/40" />
        <div className="login-orb retrasado -bottom-32 -left-20 h-96 w-96 bg-sky-400/25" />
        {portada}
        <p className="relative text-xs text-white/40">© {new Date().getFullYear()} {marca.nombre} · Sistema interno</p>
      </section>

      <section className="flex items-center justify-center bg-slate-50 px-5 py-12 dark:bg-slate-950">
        <div className="w-full max-w-md">
          <div className="card relative bg-white/95 p-7 shadow-2xl backdrop-blur sm:p-9 dark:bg-slate-900 dark:ring-1 dark:ring-slate-700">
            <div className="absolute right-4 top-4 z-10">
              <ThemeToggle compact />
            </div>
            {children}
          </div>
          {pie}
        </div>
      </section>
    </div>
  )
}

interface CampoProps {
  id: string
  etiqueta: string
  ejemplo: string
  completar: 'name' | 'username' | 'current-password' | 'new-password'
  valor: string
  cambiar: (valor: string) => void
  error?: string
}

export function CampoAcceso({ id, etiqueta, ejemplo, completar, valor, cambiar, error }: CampoProps) {
  const secreto = completar.endsWith('-password')
  const Icono = secreto ? LockKeyhole : UserRound
  return (
    <div>
      <label className="label dark:text-slate-300" htmlFor={id}>{etiqueta}</label>
      <div className="relative">
        <Icono className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
        <input id={id} type={secreto ? 'password' : 'text'} autoComplete={completar} placeholder={ejemplo}
          className="input input--icono pl-9 dark:border-slate-600 dark:bg-slate-800 dark:text-white dark:placeholder:text-slate-400"
          aria-invalid={Boolean(error)} aria-describedby={error} value={valor}
          onChange={evento => cambiar(evento.target.value)} />
      </div>
    </div>
  )
}

export function ErrorAcceso({ id, mensaje }: { id: string; mensaje: string }) {
  return (
    <div id={id} role="alert" aria-live="assertive"
      className="flex items-start gap-2 rounded-xl bg-rose-50 px-3 py-2.5 text-sm text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <span className="min-w-0 flex-1 break-words">{mensaje}</span>
    </div>
  )
}

export function BotonAcceso({ enviando, bloqueado, texto, progreso }: {
  enviando: boolean; bloqueado: boolean; texto: string; progreso: string
}) {
  return (
    <button type="submit" className="btn btn-primary flex w-full items-center justify-center !py-3" disabled={enviando || bloqueado}>
      <span className="inline-flex items-center justify-center gap-2">
        {enviando && <LoaderCircle className="h-4 w-4 shrink-0 animate-spin" />}
        {enviando ? progreso : texto}
      </span>
    </button>
  )
}

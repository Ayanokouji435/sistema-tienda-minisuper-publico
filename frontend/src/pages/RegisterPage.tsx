import { useRegistroHabilitado } from '../auth/useRegistroHabilitado'
import { errorClaveNueva } from '../auth/validarClave'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowLeft, ShieldCheck, UserPlus } from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { BotonAcceso, CampoAcceso, ErrorAcceso, PantallaAcceso } from '../auth/PantallaAcceso'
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
  const registroHabilitado = useRegistroHabilitado()
  const hayError = Boolean(error)
  const idError = 'registro-error'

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
    const errorClave = errorClaveNueva(password, usuario)
    if (errorClave) {
      setError(errorClave)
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
    <PantallaAcceso portada={<>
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
    </>}
      pie={
        <p className="mt-5 text-center text-xs text-slate-400 dark:text-slate-500">
          Solo permite ver inventario y stock · Uso interno de la tienda
        </p>
      }>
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
        <CampoAcceso id="registro-nombre" etiqueta="Nombre completo" ejemplo="Tu nombre completo"
          completar="name" valor={nombre} cambiar={setNombre} error={hayError ? idError : undefined} />
        <CampoAcceso id="registro-usuario" etiqueta="Usuario" ejemplo="Nombre de usuario (sin espacios)"
          completar="username" valor={usuario} cambiar={setUsuario} error={hayError ? idError : undefined} />
        <CampoAcceso id="registro-password" etiqueta="Contraseña" ejemplo="Mínimo 8 caracteres"
          completar="new-password" valor={password} cambiar={setPassword} error={hayError ? idError : undefined} />
        <CampoAcceso id="registro-confirmar" etiqueta="Confirmar contraseña" ejemplo="Repite la contraseña"
          completar="new-password" valor={confirmar} cambiar={setConfirmar} error={hayError ? idError : undefined} />
        {error && <ErrorAcceso id={idError} mensaje={error} />}
        <BotonAcceso enviando={enviando} bloqueado={!registroHabilitado} texto="Crear cuenta" progreso="Creando cuenta…" />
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
    </PantallaAcceso>
  )
}

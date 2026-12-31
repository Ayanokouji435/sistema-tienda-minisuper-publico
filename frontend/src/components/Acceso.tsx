import { useState } from 'react'
import client from '../api/client'
import { useAccion } from '../api/useAccion'
import { useApi } from '../api/useApi'
import { PERMISOS } from '../auth/permisos'
import { SectionCard } from './ui/SectionCard'
import { ErrorState, LoadingState } from './ui/Status'

type Perfiles = {
  perfiles: { nombre: string; id_perfil: number; acciones: string[] }[]
  empleados: { nombre: string; id_empleado: number; id_perfil: number | null; usuario: string; rol: string }[]
}

export function PinPersonal() {
  const { ocupado, ejecutar, mensaje, avisar, error } = useAccion()
  return <SectionCard titulo="Bloqueo de pantalla"
    subtitulo="Tras la inactividad puedes volver con tu PIN personal. Sin PIN deberás iniciar sesión de nuevo. Guarda tus operaciones antes de bloquear.">
    <form className="space-y-3 p-4 text-sm" onSubmit={e => {
      e.preventDefault()
      const form = e.currentTarget
      const datos = new FormData(form)
      const quitar = datos.has('quitar')
      void ejecutar(async () => {
        await client.post('/api/acceso/pin', { password: datos.get('password'), pin: datos.get('pin'), quitar })
        form.reset()
        avisar(quitar ? 'PIN desactivado.' : 'PIN actualizado.')
      })
    }}>
      <fieldset disabled={ocupado} className="flex flex-wrap items-end gap-3">
        <label>Contraseña actual<input className="input" required name="password" type="password" autoComplete="current-password" /></label>
        <label>Nuevo PIN · 6 a 10 dígitos<input className="input" name="pin" type="password" inputMode="numeric"
          autoComplete="new-password" pattern="[0-9]{6,10}" maxLength={10} /></label>
        <label className="py-2"><input type="checkbox" name="quitar" /> Quitar PIN</label>
        <button className="btn btn-ghost">Guardar PIN</button>
      </fieldset>
      {mensaje && <p role="status">{mensaje}</p>}
      {error && <p role="alert" className="text-rose-700">{error}</p>}
    </form>
  </SectionCard>
}

export function PerfilesAcceso() {
  const { data, error: fallo, reload } = useApi<Perfiles>('/api/acceso/perfiles')
  const { ocupado, ejecutar, mensaje, avisar, error } = useAccion()
  const [id, elegir] = useState(0)
  const perfil = data?.perfiles.find(p => p.id_perfil === id)
  const asignados = data?.empleados.filter(e => e.id_perfil === id) ?? []
  return <SectionCard titulo="Perfiles de permisos"
    subtitulo="Cada perfil reemplaza los permisos individuales. Conserva el rol base y sus facultades de supervisión. Los empleados afectados deberán volver a iniciar sesión.">
    {fallo ? <ErrorState mensaje={fallo} onRetry={reload} /> : !data ? <LoadingState mensaje="Consultando perfiles…" /> :
      <div className="space-y-3 p-4 text-sm">
        <select className="input max-w-sm" value={id} disabled={ocupado} aria-label="Elegir perfil" onChange={e => elegir(Number(e.target.value))}>
          <option value="0">Crear perfil…</option>
          {data.perfiles.map(p => <option key={p.id_perfil} value={p.id_perfil}>{p.nombre}</option>)}
        </select>
        <form key={perfil?.id_perfil ?? 0} onSubmit={e => {
          e.preventDefault()
          const datos = new FormData(e.currentTarget)
          if (asignados.length && !window.confirm('Se actualizarán los accesos de ' + asignados.length + ' empleados. ¿Continuar?')) return
          void ejecutar(async () => {
            const res = await client.post('/api/acceso/perfiles', {
              nombre: datos.get('nombre'), id_perfil: perfil?.id_perfil, acciones: datos.getAll('acciones'),
            })
            elegir(res.data.id_perfil)
            avisar('Perfil guardado.')
            reload()
          })
        }}>
          <fieldset className="space-y-3" disabled={ocupado}>
            <label className="block max-w-sm">Nombre del perfil
              <input name="nombre" className="input" required maxLength={60} defaultValue={perfil?.nombre} />
            </label>
            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {PERMISOS.map(c => <label key={c.nombre}>
                <input type="checkbox" name="acciones" value={c.nombre} defaultChecked={perfil?.acciones.includes(c.nombre)} /> {c.etiqueta}
              </label>)}
            </div>
            <button className="btn btn-primary">Guardar perfil</button>
          </fieldset>
        </form>
        {perfil && <>
          <p>Personal asignado · {asignados.map(e => e.nombre).join(', ') || 'Sin asignaciones'}</p>
          <form className="flex flex-wrap items-end gap-3" onSubmit={e => {
            e.preventDefault()
            const empleado = Number(new FormData(e.currentTarget).get('empleado'))
            if (!window.confirm('¿Reemplazar los permisos del empleado por los de ' + perfil.nombre + '?')) return
            void ejecutar(async () => {
              await client.post('/api/acceso/asignar', { empleado, perfil: id })
              avisar('Perfil asignado.')
              reload()
            })
          }}>
            <label>Empleado<select className="input" name="empleado" required defaultValue="">
              <option value="">Elige una cuenta…</option>
              {data.empleados.filter(e => e.id_perfil !== id).map(e => <option key={e.id_empleado} value={e.id_empleado}>
                {e.nombre} · {e.usuario} · {e.rol}
              </option>)}
            </select></label>
            <button className="btn btn-ghost" disabled={ocupado}>Asignar perfil guardado</button>
          </form>
        </>}
        {mensaje && <p role="status">{mensaje}</p>}
        {error && <p role="alert" className="text-rose-700">{error}</p>}
      </div>}
  </SectionCard>
}

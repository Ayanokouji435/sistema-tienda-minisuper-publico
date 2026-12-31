import client from '../api/client'
import { useAccion } from '../api/useAccion'
import { useApi } from '../api/useApi'
import { SectionCard } from './ui/SectionCard'
import { ErrorState, LoadingState } from './ui/Status'

type Locales = { principal: boolean; habilitado: boolean; tiendas: { clave: string; nombre: string }[] }

export function TiendasLocales() {
  const ruta = '/api/sucursales'
  const { data, error: consulta, reload } = useApi<Locales>(ruta + '/locales')
  const { ocupado, ejecutar, mensaje, avisar, error } = useAccion()
  const abrir = (clave?: string) => ejecutar(async () => {
    await client.post(ruta + '/abrir', null, { params: { clave } })
    avisar('Se solicitó otra ventana. Inicia sesión con la cuenta del empleado de esa caja.')
  })
  if (consulta) return <ErrorState mensaje={consulta} onRetry={reload} />
  if (!data) return <LoadingState mensaje="Cargando sucursales…" />
  return <SectionCard titulo="Cajas en esta computadora"
    subtitulo="Cada empleado debe iniciar sesión con su propia cuenta y abrir su turno. Las cajas de la misma tienda comparten existencias.">
    <div className="space-y-4 p-4 text-sm">
      <button className="btn btn-primary" disabled={!data.habilitado || ocupado} onClick={() => abrir()}>Abrir otra caja de esta tienda</button>
      {!data.habilitado && <p>Para abrir otra ventana inicia MiniSuper desde el escritorio.</p>}
      {data.principal && <>
        <h3 className="font-semibold">Tiendas independientes</h3>
        <p>Cada una tiene su propio catálogo, usuarios, cobros y reportes. Programa sus respaldos por separado. Los traspasos de la matriz solo corresponden a los inventarios vinculados de abajo.</p>
        {data.tiendas.map(t => <div key={t.clave} className="flex flex-wrap items-center justify-between border-t border-slate-100 pt-2">
          <strong>{t.nombre}</strong>
          <button className="btn btn-ghost" disabled={!data.habilitado || ocupado} onClick={() => abrir(t.clave)}>Abrir tienda</button>
        </div>)}
        <details>
          <summary className="cursor-pointer font-semibold">Crear tienda independiente</summary>
          <form onSubmit={e => {
            e.preventDefault()
            const form = e.currentTarget
            const datos = Object.fromEntries(new FormData(form))
            if (!window.confirm('¿Crear una base vacía para ' + datos.nombre + ' en esta computadora?')) return
            void ejecutar(async () => {
              await client.post(ruta + '/locales', datos, { timeout: 0 })
              form.reset()
              avisar('Tienda creada. Ábrela e inicia sesión con el nuevo usuario.')
              reload()
            })
          }}>
            <fieldset disabled={ocupado || !data.habilitado} className="mt-4 grid items-end gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <label>Tienda<input name="nombre" className="input" required minLength={2} maxLength={70} /></label>
              <label>Nombre del titular<input name="titular" className="input" required maxLength={120} /></label>
              <label>Usuario del titular<input name="usuario" className="input" required minLength={3} maxLength={80} /></label>
              <label>Nueva contraseña del titular<input type="password" name="password" className="input" autoComplete="new-password" required minLength={10} /></label>
              <label>Tu contraseña de la matriz<input type="password" name="confirmar" className="input" autoComplete="current-password" required /></label>
              <button className="btn btn-primary">{ocupado ? 'Preparando…' : 'Crear tienda'}</button>
            </fieldset>
          </form>
        </details>
      </>}
      {error && <p role="alert" className="text-rose-700">{error}</p>}
      {mensaje && <p role="status">{mensaje}</p>}
    </div>
  </SectionCard>
}

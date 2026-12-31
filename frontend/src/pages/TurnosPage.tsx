import { useAccion } from '../api/useAccion'
import { Monto } from '../components/ui/Monto'
import { useState, type FormEvent } from 'react'
import { RefreshCw, Wallet } from 'lucide-react'
import { useAuth } from '../auth/AuthContext'
import client from '../api/client'
import { useApi } from '../api/useApi'
import { SectionCard } from '../components/ui/SectionCard'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { ErrorState, LoadingState } from '../components/ui/Status'
import { dinero } from '../utils/csv'

type Arqueo = Record<string, number>

interface Turno {
  revision?: string
  arqueo: Arqueo | null
  id_turno: number
  id_empleado: number
  cajero: string
  apertura: string
  cierre: string | null
  cerrado_por: string | null
  nota: string | null
  fondo: number
  efectivo: number
  tarjeta: number
  transferencia: number
  ventas: number
  entradas: number
  retiros: number
  gastos: number
  reembolsos: number
  esperado: number
  reservado: number
  disponible: number
  contado: number | null
  diferencia: number | null
}

interface Movimiento {
  id_movimiento: number
  tipo: string
  importe: number
  motivo: string
  empleado: string
  fecha: string
}

function fecha(valor: string) {
  return new Date(valor).toLocaleString('es-MX', { dateStyle: 'short', timeStyle: 'short' })
}

function Conteo({ monedas, confirmar, disabled }: {
  disabled: boolean
  monedas: number[]
  confirmar: (total: number, nota: string, arqueo?: Arqueo) => void
}) {
  const [detalle, cambiar] = useState(false)
  const [cantidades, contar] = useState<Arqueo>({})
  const total = monedas.reduce((s, d) => s + d * (cantidades[d] || 0), 0) / 100
  return <form className="flex flex-wrap items-end gap-3 border-t border-slate-100 pt-4" onSubmit={e => {
    e.preventDefault()
    const datos = new FormData(e.currentTarget)
    confirmar(detalle ? total : Number(datos.get('contado')), String(datos.get('nota')),
      detalle ? Object.fromEntries(monedas.map(d => [d, cantidades[d] || 0])) : undefined)
  }}>
    <label className="flex w-full items-center gap-2 text-sm">
      <input type="checkbox" checked={detalle} onChange={e => cambiar(e.target.checked)} />
      Contar por denominación
    </label>
    {detalle ? <fieldset className="w-full">
      <legend className="label">Piezas por denominación · incluye el fondo</legend>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
        {monedas.map(d => <label key={d} className="text-sm">
          <strong>{dinero(d / 100)}</strong>
          <input type="number" min="0" max="999999" placeholder="0" className="input"
            value={cantidades[d] ?? ''} onChange={e => contar({ ...cantidades, [d]: Number(e.target.value) })} />
          <span className="text-xs tabular-nums">{dinero(d * (cantidades[d] || 0) / 100)}</span>
        </label>)}
      </div>
      <p className="mt-3 text-lg font-semibold">Total contado · {dinero(total)}</p>
    </fieldset> : <Monto titulo="Efectivo contado con fondo" campo="contado" cero />}
    <label className="grow"><span className="label">Nota de cierre (opcional)</span>
      <input className="input" name="nota" maxLength={300} />
    </label>
    <button className="btn btn-ghost" disabled={disabled}>Cerrar turno</button>
  </form>
}

export function TurnosPage() {
  const { user, bdConectada } = useAuth()
  const politica = useApi<{ ciego: boolean; centavos: number[] }>('/api/turnos/politica')
  const turnos = useApi<Turno[]>('/api/turnos')
  const [seleccion, seleccionar] = useState<number | null>(null)
  const { ocupado: enCurso, error, mensaje: aviso, avisar, fallar, ejecutar: enviar } = useAccion()
  const [operacion, cambiarOperacion] = useState(() => crypto.randomUUID())
  const [cierre, confirmar] = useState<{ turno: Turno; contado: number; nota: string; arqueo?: Arqueo } | null>(null)
  const propio = turnos.data?.find(t => !t.cierre && t.id_empleado === user?.id_empleado)
  const t = turnos.data?.find(f => f.id_turno === seleccion) ?? propio ?? turnos.data?.[0]
  const ruta = '/api/turnos/' + t?.id_turno
  const movs = useApi<Movimiento[]>(t ? ruta + '/movimientos' : null)
  const bloqueado = enCurso || bdConectada === false

  async function ejecutar(url: string, datos: object, mensaje: string, formulario?: HTMLFormElement) {
    if (bloqueado) return
    await enviar(async () => {
      const res = await client.post(url, datos)
      if (res.data.id_turno) seleccionar(res.data.id_turno)
      if (url.endsWith('/politica')) politica.reload()
      formulario?.reset()
      cambiarOperacion(crypto.randomUUID())
      avisar(mensaje)
    })
    confirmar(null)
    turnos.reload()
    movs.reload()
  }

  function movimiento(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = e.currentTarget
    const datos = new FormData(form)
    void ejecutar(ruta + '/movimientos', {
      tipo: datos.get('tipo'), importe: datos.get('importe'), motivo: datos.get('motivo'), operacion,
    }, 'Movimiento registrado.', form)
  }

  if (turnos.loading) return <LoadingState mensaje="Cargando turnos…" />
  if (turnos.error) return <ErrorState mensaje={turnos.error} onRetry={turnos.reload} />
  return (
    <div className="space-y-4">
      <SectionCard titulo={propio ? 'Mi turno abierto · #' + propio.id_turno : 'Abrir mi turno'}
        subtitulo={propio ? 'Desde ' + fecha(propio.apertura) : 'Después de tu primera apertura necesitarás un turno abierto para vender.'}
        acciones={<button className="btn btn-ghost" onClick={() => { turnos.reload(); movs.reload() }}>
          <RefreshCw className="h-4 w-4" />Actualizar
        </button>}>
        <div className="p-4">
          {politica.error && <ErrorState mensaje={politica.error} onRetry={politica.reload} />}
          {user?.rol === 'DUENO' && politica.data && <label className="mb-4 flex items-center gap-2 text-sm">
            <input type="checkbox" disabled={bloqueado || politica.loading} checked={politica.data.ciego}
              onChange={e => void ejecutar('/api/turnos/politica', { ciego: e.target.checked }, 'Política de cierre actualizada.')} />
            Ocultar el saldo a los cajeros hasta confirmar el cierre · aplica a nuevos turnos
          </label>}
          {propio ? (
            <button className="btn btn-primary" onClick={() => seleccionar(propio.id_turno)}>
              <Wallet className="h-4 w-4" />Mi caja · {propio.revision ? 'Cierre ciego' : dinero(propio.disponible)}
            </button>
          ) : (
            <form className="flex flex-wrap items-end gap-3" onSubmit={e => {
              e.preventDefault()
              const fondo = new FormData(e.currentTarget).get('fondo')
              void ejecutar('/api/turnos', { fondo }, 'Turno abierto.', e.currentTarget)
            }}>
              <Monto titulo="Fondo inicial" campo="fondo" cero />
              <button className="btn btn-primary" disabled={bloqueado}>Abrir turno</button>
            </form>
          )}
          {aviso && <p role="status" className="mt-2 text-sm font-semibold text-emerald-700">{aviso}</p>}
          {error && <p role="alert" className="mt-2 text-sm font-semibold text-rose-700">{error}</p>}
        </div>
      </SectionCard>
      {t && <SectionCard titulo="Detalle del turno" acciones={
        <select className="input max-w-sm" aria-label="Consultar turno" value={t.id_turno} disabled={enCurso}
          onChange={e => { seleccionar(Number(e.target.value)); fallar(''); avisar(''); movs.refresh() }}>
          {turnos.data?.map(row => <option key={row.id_turno} value={row.id_turno}>
            #{row.id_turno} · {row.cajero} · {fecha(row.apertura)} · {row.cierre ? 'Cerrado' : 'Abierto'}
          </option>)}
        </select>
      }>
        <div key={t.id_turno} className="space-y-4 p-4">
          {t.revision ? <p className="rounded-xl bg-brand-50 p-4">
            Cierre ciego · Cuenta todo el efectivo, incluido el fondo. La diferencia aparecerá después del cierre.
            {t.reservado > 0 && ' Hay reembolsos pendientes en Ventas.'}
          </p> : <><div className="rounded-xl bg-brand-50 p-4">
            <p className="text-sm">{t.cajero} · {t.ventas} ventas · Efectivo esperado</p>
            <p className="text-2xl font-bold tabular-nums">{dinero(t.esperado)}</p>
            <p className="mt-1 text-xs">Fondo + ventas en efectivo + entradas − retiros − gastos − reembolsos en efectivo</p>
          </div>
          {t.reservado > 0 && <p className="rounded-xl bg-amber-50 p-3 text-sm text-amber-900">
            Hay {dinero(t.reservado)} reservados para reembolsos. Disponible para salidas · {dinero(t.disponible)}.
            El dueño debe resolver los reembolsos pendientes en Ventas antes de cerrar.
          </p>}
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {Object.entries({ Fondo: t.fondo, Efectivo: t.efectivo, Tarjeta: t.tarjeta, Transferencia: t.transferencia,
              Entradas: t.entradas, Retiros: t.retiros, Gastos: t.gastos, Reembolsos: t.reembolsos }).map(([concepto, valor]) =>
              <div key={concepto}><dt className="text-xs text-slate-500">{concepto}</dt>
                <dd className="font-semibold tabular-nums">{dinero(valor)}</dd></div>)}
          </dl></>}
          {t.id_turno === propio?.id_turno && <form onSubmit={movimiento}
            className="grid items-end gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2 xl:grid-cols-4">
            <label><span className="label">Movimiento</span>
              <select className="input" name="tipo">
                <option value="ENTRADA">Entrada</option><option value="RETIRO">Retiro</option><option value="GASTO">Gasto</option>
              </select>
            </label>
            <Monto titulo="Importe" campo="importe" />
            <label><span className="label">Motivo</span>
              <input className="input" name="motivo" minLength={3} maxLength={200} required />
            </label>
            <button disabled={bloqueado} className="btn btn-primary">Registrar movimiento</button>
          </form>}
          {t.cierre ? (
            <div className="space-y-1 border-t border-slate-100 pt-3 text-sm">
              <strong>Contado {dinero(t.contado)} · Diferencia {dinero(t.diferencia)}</strong>
              <p>Cerrado por {t.cerrado_por} · {fecha(t.cierre)}</p>
              {t.arqueo && <p>Arqueo · {Object.entries(t.arqueo).filter(([, n]) => n).reverse()
                .map(([d, n]) => n + ' × ' + dinero(Number(d) / 100)).join(' · ') || 'Sin efectivo'}</p>}
              {t.nota && <p className="break-words">{t.nota}</p>}
            </div>
          ) : (
            politica.data && <Conteo key={t.id_turno} monedas={politica.data.centavos} disabled={bloqueado || t.reservado > 0}
              confirmar={(contado, nota, arqueo) => confirmar({ turno: t, contado, nota, arqueo })} />
          )}
        </div>
      </SectionCard>}
      {t && <SectionCard titulo="Movimientos de caja">
        {movs.error ? <ErrorState mensaje={movs.error} onRetry={movs.reload} /> :
          movs.loading ? <LoadingState mensaje="Consultando movimientos…" /> :
            !movs.data?.length ? <p className="p-4 text-sm">Sin movimientos adicionales.</p> :
              movs.data.map(m => <div key={m.id_movimiento} className="flex items-center justify-between gap-4 border-b border-slate-100 p-4 text-sm">
                <div className="min-w-0"><p className="break-words">{m.tipo} · {m.motivo}</p>
                  <p className="text-xs text-slate-500">{m.empleado} · {fecha(m.fecha)}</p></div>
                <strong>{dinero(m.importe)}</strong>
              </div>)}
      </SectionCard>}
      {cierre && <ConfirmDialog abierto titulo={'Cerrar turno de ' + cierre.turno.cajero}
        mensaje={'Contado ' + dinero(cierre.contado) + (cierre.turno.revision ? '' : ' · Diferencia ' + dinero(cierre.contado - cierre.turno.esperado)) + '. El cierre quedará registrado.'}
        textoConfirmar="Confirmar cierre" onCancelar={() => confirmar(null)}
        onConfirmar={() => void ejecutar('/api/turnos/' + cierre.turno.id_turno + '/cierre',
          { contado: cierre.contado, revision: cierre.turno.revision, arqueo: cierre.arqueo, esperado: cierre.turno.esperado, nota: cierre.nota }, 'Turno cerrado.')} />}
    </div>
  )
}

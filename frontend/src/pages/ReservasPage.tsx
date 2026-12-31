import { unidadCorta } from '../utils/cantidades'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import client from '../api/client'
import { useAccion } from '../api/useAccion'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { ErrorState, LoadingState } from '../components/ui/Status'
import { SectionCard } from '../components/ui/SectionCard'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { TablaExportable } from '../components/ui/TablaExportable'
import { dinero } from '../utils/csv'

type Apartado = {
  folio: number; cliente: string; vence: string; vencido: number; total: number; pagado: number; saldo: number
  detalle: { nombre: string; cantidad: number; unidad: string }[]
}
type Envase = { folio: number; concepto: string; deposito: number; pendientes: number }
type Datos = { apartados: Apartado[]; pagos: Record<string, unknown>[]; envases: Envase[] }
type Accion = { ruta: string; datos: object; texto: string }

export function ReservasPage() {
  const { user, bdConectada } = useAuth()
  const { data, error: fallo, reload, loading } = useApi<Datos>('/api/reservas')
  const { ocupado, ejecutar, mensaje, avisar, error } = useAccion()
  const [pendiente, confirmar] = useState<Accion | null>(null)
  const [buscar, filtrar] = useState('')
  const [operacion, renovar] = useState(() => crypto.randomUUID())
  const bloqueado = ocupado || loading || bdConectada === false
  const coincide = (valor: string) => valor.toLowerCase().includes(buscar.toLowerCase().trim())
  function guardar() {
    if (!pendiente || bloqueado) return
    confirmar(null)
    void ejecutar(async () => {
      try {
        const res = await client.post('/api/reservas/' + pendiente.ruta, { ...pendiente.datos, operacion })
        avisar(res.data.venta ? 'Apartado entregado · Venta #' + res.data.venta :
          res.data.folio ? 'Depósito de envases registrado · Folio #' + res.data.folio : 'Movimiento registrado.')
        renovar(crypto.randomUUID())
      } finally {
        reload()
      }
    })
  }
  if (fallo) return <ErrorState mensaje={fallo} onRetry={reload} />
  if (!data) return <LoadingState mensaje="Cargando apartados y depósitos…" />
  return <div className="space-y-4">
    <SectionCard titulo="Apartados y envases" subtitulo="Para mover efectivo abre tu turno. Inicia los apartados en Nueva venta. Al vencer, siguen reservados hasta liquidarlos o devolver los anticipos."
      acciones={<Link className="btn btn-ghost" to="/ventas">Ir a ventas</Link>}>
      <div className="flex flex-wrap items-center gap-3 p-4 text-sm">
        <input className="input max-w-md" aria-label="Filtrar apartados y envases" value={buscar}
          onChange={e => filtrar(e.target.value)} placeholder="Folio, cliente o envase" />
        <button className="btn btn-ghost" onClick={reload}>Actualizar</button>
        {mensaje && <p role="status">{mensaje}</p>}
        {error && <p role="alert" className="text-rose-700">{error}</p>}
      </div>
    </SectionCard>
    <SectionCard titulo="Apartados activos">
      {!data.apartados.length && <p className="p-4 text-sm">Sin apartados pendientes.</p>}
      {data.apartados.filter(a => coincide('#' + a.folio + ' ' + a.cliente)).map(a =>
        <form key={a.folio + '-' + a.saldo} className="flex flex-wrap items-end gap-3 border-b border-slate-100 p-4 text-sm" onSubmit={e => {
          e.preventDefault()
          const importe = Number(new FormData(e.currentTarget).get('importe'))
          confirmar({ ruta: 'abonar', datos: { folio: a.folio, saldo: a.saldo, importe },
            texto: 'Cobrar ' + dinero(importe) + ' del apartado #' + a.folio + (importe === a.saldo ? ' y entregar los productos ahora.' : ' en efectivo.') })
        }}>
          <div className="min-w-48 flex-1">
            <strong>#{a.folio} · {a.cliente} · {a.vencido ? 'Vencido' : 'Entrega'} {a.vence}</strong>
            <p>{a.detalle.map(d => d.nombre + ' × ' + d.cantidad + ' ' + unidadCorta(d.unidad)).join(' · ')}</p>
            <p>Total {dinero(a.total)} · Pagado {dinero(a.pagado)} · Saldo <strong>{dinero(a.saldo)}</strong></p>
          </div>
          <label className="w-32">Efectivo<input name="importe" className="input" type="number" min="0.01" max={a.saldo} step="0.01" required defaultValue={a.saldo} /></label>
          <button disabled={bloqueado} className="btn btn-primary">Abonar o liquidar</button>
          {user?.rol === 'DUENO' && <button type="button" disabled={bloqueado} className="btn btn-ghost"
            onClick={() => confirmar({ ruta: 'cancelar', datos: { folio: a.folio, saldo: a.saldo },
              texto: 'Cancelar el apartado #' + a.folio + ' y devolver ' + dinero(a.pagado) + ' en efectivo.' })}>Cancelar apartado</button>}
        </form>)}
    </SectionCard>
    <SectionCard titulo="Depósitos por envases retornables">
      <form key={operacion} className="flex flex-wrap items-end gap-3 p-4 text-sm" onSubmit={e => {
        e.preventDefault()
        const form = new FormData(e.currentTarget)
        const cantidad = Number(form.get('cantidad'))
        const deposito = Number(form.get('deposito'))
        confirmar({ ruta: 'envases', datos: { cantidad, deposito, concepto: form.get('concepto') },
          texto: 'Recibir ' + dinero(cantidad * deposito) + ' en garantía por ' + cantidad + ' envases. Entrega el folio al cliente.' })
      }}>
        <label className="grow">Envase o referencia<input className="input" name="concepto" required minLength={2} maxLength={90} /></label>
        <label className="w-32">Cantidad<input className="input" type="number" name="cantidad" required min="1" max="99999" defaultValue={1} /></label>
        <label>Depósito unitario<input className="input" type="number" name="deposito" required min="0.01" step="0.01" /></label>
        <button className="btn btn-primary" disabled={bloqueado}>Recibir depósito</button>
      </form>
      {data.envases.filter(f => coincide('#' + f.folio + ' ' + f.concepto)).map(f =>
        <form key={f.folio + '-' + f.pendientes} className="flex flex-wrap items-center gap-3 border-t border-slate-100 p-4 text-sm" onSubmit={e => {
          e.preventDefault()
          const cantidad = Number(new FormData(e.currentTarget).get('cantidad'))
          confirmar({ ruta: 'retornar', datos: { folio: f.folio, pendientes: f.pendientes, cantidad },
            texto: 'Recibir ' + cantidad + ' envases del folio #' + f.folio + ' y devolver ' + dinero(cantidad * f.deposito) + ' en efectivo.' })
        }}>
          <span className="grow">#{f.folio} · {f.concepto} · {f.pendientes} pendientes a {dinero(f.deposito)}</span>
          <input aria-label="Envases devueltos" name="cantidad" className="input max-w-28" type="number" required min="1" max={f.pendientes} defaultValue={f.pendientes} />
          <button className="btn btn-ghost" disabled={bloqueado}>Devolver depósito</button>
        </form>)}
    </SectionCard>
    <SectionCard titulo="Últimos 300 movimientos de apartados">
      <TablaExportable filas={data.pagos} nombre="apartados" />
    </SectionCard>
    {pendiente && <ConfirmDialog abierto titulo="Confirmar movimiento de caja" mensaje={pendiente.texto}
      onCancelar={() => confirmar(null)} onConfirmar={guardar} />}
  </div>
}

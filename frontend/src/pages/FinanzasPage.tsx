import { useAccion } from '../api/useAccion'
import { descargarArchivo } from '../api/descargas'
import { Monto } from '../components/ui/Monto'
import { useState, type FormEvent } from 'react'
import { CreditCard, FileSpreadsheet, Truck, Wallet } from 'lucide-react'
import client, { objectsToTable } from '../api/client'
import { useApi } from '../api/useApi'
import { ConfirmDialog } from '../components/ui/ConfirmDialog'
import { Autorizaciones } from '../components/Autorizaciones'
import { SectionCard } from '../components/ui/SectionCard'
import { KpiCard } from '../components/ui/KpiCard'
import { DataTable } from '../components/ui/DataTable'
import { ErrorState, LoadingState } from '../components/ui/Status'
import { dinero } from '../utils/csv'
import { hoy } from '../utils/fechas'

type Cuenta = { tipo: string; documento: number; nombre: string; saldo: number }
type Cobro = { venta: number; canal: string; folio: string; importe: number; conciliado: string | null }
type Datos = {
  resumen: Record<string, number>
  clientes: { id: number; nombre: string; saldo: number; limite: number; porcentaje: number; puntos: number }[]
  puntos: Record<string, unknown>[]
  cuentas: Cuenta[]
  cobros: Cobro[]
  movimientos: Record<string, unknown>[]
}
type Turno = { id_turno: number; cajero: string; cierre: string | null; disponible: number }
type Solicitud = { ruta: string; datos: object; texto: string }

function Referencia() {
  return <label><span className="label">Folio bancario</span>
    <input className="input" name="referencia" required minLength={3} maxLength={64} placeholder="Sin datos de tarjeta" />
  </label>
}

export function FinanzasPage() {
  const [desde, inicio] = useState(() => hoy().slice(0, 8) + '01')
  const [hasta, fin] = useState(hoy)
  const periodo = '?desde=' + desde + '&hasta=' + hasta
  const consulta = useApi<Datos>('/api/finanzas' + periodo)
  const turnos = useApi<Turno[]>('/api/turnos')
  const [clienteId, cliente] = useState('')
  const [tipo, elegir] = useState('GASTO')
  const [medio, cambiarMedio] = useState('')
  const [operacion, nueva] = useState(() => crypto.randomUUID())
  const [solicitud, confirmar] = useState<Solicitud | null>(null)
  const { ocupado, error, mensaje: aviso, avisar: informar, ejecutar } = useAccion()
  const datos = consulta.data
  if (consulta.loading) return <LoadingState />

  const seleccionado = datos?.clientes.find(c => String(c.id) === clienteId)
  const r = datos?.resumen
  const cuentas = datos?.cuentas.filter(c => c.tipo === tipo) ?? []
  const pendientes = datos?.cobros.filter(c => !c.conciliado) ?? []
  const deuda = (clase: string) => datos?.cuentas.filter(c => c.tipo === clase).reduce((s, c) => s + c.saldo, 0)
  const titulo = tipo === 'GASTO' ? 'Gasto' : tipo === 'ABONO' ? 'Abono de cliente' : 'Pago a proveedor'

  async function enviar() {
    if (!solicitud || ocupado) return
    await ejecutar(async () => {
      await client.post('/api/finanzas/' + solicitud.ruta, solicitud.datos)
      nueva(crypto.randomUUID())
      informar('Registro guardado.')
      turnos.reload()
    }, ' Consulta el historial antes de volver a registrar.')
    consulta.reload()
    confirmar(null)
  }

  function exportar() {
    return ejecutar(() => descargarArchivo('/api/finanzas/excel' + periodo, 'Finanzas-' + desde + '-' + hasta + '.xlsx'))
  }

  function registrar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const importe = Number(f.get('importe'))
    const documento = Number(f.get('documento')) || null
    const cuenta = cuentas.find(c => c.documento === documento)
    const destino = cuenta ? ' · ' + cuenta.nombre + ' #' + documento : ''
    const pago = medio ? 'Turno #' + medio : 'Banco · ' + f.get('referencia')
    confirmar({ ruta: 'movimientos', texto: titulo + destino + ' por ' + dinero(importe) + '. ' + pago +
      '. Confirma que el dinero ya se entregó o recibió.', datos: {
        operacion, tipo, documento, importe, concepto: f.get('concepto'), turno: Number(medio) || null,
        referencia: f.get('referencia'),
      } })
  }

  return <div className="space-y-5">
    <div className="flex flex-wrap items-end gap-3">
      <label><span className="label">Desde</span><input className="input" type="date" value={desde} onChange={e => inicio(e.target.value)} /></label>
      <label><span className="label">Hasta</span><input className="input" type="date" value={hasta} onChange={e => fin(e.target.value)} /></label>
      <button className="btn btn-ghost" onClick={() => { consulta.reload(); turnos.reload() }}>Actualizar</button>
      <button className="btn btn-primary" disabled={ocupado || !datos || !!consulta.error} onClick={exportar}><FileSpreadsheet className="h-4 w-4" />Excel de finanzas</button>
    </div>
    {consulta.error && <ErrorState mensaje={consulta.error} onRetry={consulta.reload} />}
    {error && <p className="rounded-xl bg-rose-50 p-3 text-rose-700" role="alert">{error}</p>}
    {aviso && <p className="rounded-xl bg-emerald-50 p-3 text-emerald-800" role="status">{aviso}</p>}
    {!consulta.error && datos && r && <>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard titulo="Utilidad neta estimada" valor={dinero(r.utilidad)} icono={Wallet} tono={r.utilidad < 0 ? 'rose' : 'emerald'} pie="Del período · antes de impuestos" />
        <KpiCard titulo="Flujo operativo" valor={dinero(r.flujo)} icono={Wallet} pie="Cobros y pagos del período" />
        <KpiCard titulo="Por cobrar" valor={dinero(deuda('ABONO'))} icono={CreditCard} tono="amber" pie="Saldo actual de clientes" />
        <KpiCard titulo="Por pagar" valor={dinero(deuda('PROVEEDOR'))} icono={Truck} tono="sky" pie="Saldo actual con proveedores" />
      </div>
      <SectionCard titulo="Resultado del período" subtitulo="El flujo incluye los cobros electrónicos en la fecha de venta y las comisiones al conciliar. Excluye traspasos internos de efectivo.">
        <dl className="grid grid-cols-2 gap-4 p-5 text-sm md:grid-cols-3 xl:grid-cols-5">
          {Object.entries({ ventas: 'Ventas netas', costo: 'Costo de lo vendido', mermas: 'Mermas', gastos: 'Gastos', comisiones: 'Comisiones pagadas', comisiones_recargas: 'Comisiones por recargas',
            cobrado: 'Ventas cobradas netas', abonos: 'Abonos recibidos', compras_contado: 'Compras de contado', pagos_proveedor: 'Pagos a proveedores',
          }).map(([k, etiqueta]) => <div key={k}><dt className="text-xs text-slate-500">{etiqueta}</dt><dd className="font-semibold">{dinero(r[k])}</dd></div>)}
        </dl>
        {!!(r.estimadas || r.compras_sin_datos) && <p className="bg-amber-50 p-3 text-sm text-amber-900">
          Hay {r.estimadas} partidas con costo histórico estimado o sin costo y {r.compras_sin_datos} compras sin condición de pago excluidas del flujo.
        </p>}
      </SectionCard>
      <div className="grid items-start gap-4 xl:grid-cols-2">
        <SectionCard titulo="Registrar movimiento" subtitulo="Registra operaciones ya realizadas. El efectivo se refleja en el turno elegido.">
          <form key={operacion} onSubmit={registrar}>
            <fieldset disabled={ocupado} className="grid gap-3 p-4 text-sm sm:grid-cols-2">
              <label><span className="label">Operación</span><select className="input" value={tipo} onChange={e => elegir(e.target.value)}>
                <option value="GASTO">Gasto</option><option value="ABONO">Abono de cliente</option><option value="PROVEEDOR">Pago a proveedor</option>
              </select></label>
              <Monto titulo="Importe" campo="importe" />
              {tipo !== 'GASTO' && <label className="sm:col-span-2"><span className="label">Cuenta pendiente</span>
                <select key={tipo} className="input" name="documento" defaultValue="" required>
                  <option value="">{cuentas.length ? 'Seleccionar cuenta' : 'Sin cuentas pendientes'}</option>
                  {cuentas.map(c => <option key={c.documento} value={c.documento}>#{c.documento} · {c.nombre} · {dinero(c.saldo)}</option>)}
                </select></label>}
              <label><span className="label">Medio de pago</span><select className="input" value={medio} onChange={e => cambiarMedio(e.target.value)}>
                <option value="">Banco</option>
                {turnos.data?.filter(t => !t.cierre).map(t => <option key={t.id_turno} value={t.id_turno}>Efectivo #{t.id_turno} · {t.cajero} · {dinero(t.disponible)}</option>)}
              </select></label>
              {!medio && <Referencia />}
              {turnos.error && <ErrorState mensaje={turnos.error} onRetry={turnos.reload} />}
              <label className="sm:col-span-2"><span className="label">Concepto</span><input className="input" required name="concepto" minLength={3} maxLength={120} /></label>
              <button className="btn btn-primary">Registrar movimiento</button>
            </fieldset>
          </form>
        </SectionCard>
        <SectionCard titulo="Crédito y monedero" subtitulo="Elige cero para suspender nuevas ventas a crédito o la acumulación de puntos. Los saldos se conservan.">
          <form onSubmit={e => {
            e.preventDefault()
            if (!seleccionado) return
            const limite = Number(new FormData(e.currentTarget).get('limite'))
            confirmar({ ruta: 'limite', datos: { cliente: seleccionado.id, limite, anterior: seleccionado.limite },
              texto: 'Cambiar el límite de ' + seleccionado.nombre + ' de ' + dinero(seleccionado.limite) + ' a ' + dinero(limite) + '.' })
          }}>
            <fieldset className="grid gap-3 p-4 text-sm" disabled={ocupado}>
              <label><span className="label">Cliente</span><select className="input" required value={clienteId} onChange={e => cliente(e.target.value)}>
                <option value="">Seleccionar cliente</option>
                {datos.clientes.map(c => <option key={c.id} value={c.id}>{c.nombre} · #{c.id}</option>)}
              </select></label>
              {seleccionado && <p>Saldo {dinero(seleccionado.saldo)} · Límite actual {dinero(seleccionado.limite)}</p>}
              <Monto key={clienteId + operacion} titulo="Nuevo límite" campo="limite" cero />
              <button className="btn btn-primary">Guardar límite</button>
            </fieldset>
          </form>
          {seleccionado && <form key={clienteId + operacion} onSubmit={e => {
            e.preventDefault()
            const porcentaje = Number(new FormData(e.currentTarget).get('porcentaje'))
            confirmar({ ruta: 'monedero', datos: { cliente: seleccionado.id, porcentaje, anterior: seleccionado.porcentaje },
              texto: 'Asignar a ' + seleccionado.nombre + ' el ' + porcentaje + '% de sus compras pagadas en puntos.' })
          }}>
            <fieldset className="grid gap-3 border-t border-slate-100 p-4 text-sm" disabled={ocupado}>
              <p>{seleccionado.puntos} puntos · {dinero(seleccionado.puntos / 100)} · Acumula {seleccionado.porcentaje}%</p>
              <p>100 puntos equivalen a $1 de descuento. El dueño y los supervisores pueden canjearlos en ventas en efectivo.</p>
              <label><span className="label">Porcentaje para el monedero</span>
                <input name="porcentaje" type="number" min="0" max="100" step="0.01" className="input" required /></label>
              <button className="btn btn-primary">Guardar porcentaje</button>
            </fieldset>
          </form>}
        </SectionCard>
      </div>
      <SectionCard titulo="Cuentas pendientes" subtitulo="Saldos actuales de todos los períodos">
        <DataTable data={objectsToTable(datos.cuentas)} pageSize={6} />
      </SectionCard>
      <SectionCard titulo="Conciliación bancaria" subtitulo="Compara cada cobro electrónico original con el depósito del banco. Registra las devoluciones por separado desde Ventas.">
        {pendientes.length > 0 && <form key={operacion} onSubmit={e => {
          e.preventDefault()
          const f = new FormData(e.currentTarget)
          const venta = Number(f.get('venta')), deposito = Number(f.get('deposito')), comision = Number(f.get('comision'))
          confirmar({ ruta: 'conciliar', datos: { venta, deposito, comision, referencia: f.get('referencia') },
            texto: 'Conciliar venta #' + venta + ' con depósito de ' + dinero(deposito) + ' y comisión de ' + dinero(comision) + '.' })
        }}>
          <fieldset disabled={ocupado} className="grid items-end gap-3 p-4 text-sm md:grid-cols-2 xl:grid-cols-4">
            <label className="md:col-span-2"><span className="label">Cobro pendiente</span>
              <select className="input" name="venta" required defaultValue="">
                <option value="">Seleccionar cobro</option>
                {pendientes.map(p => <option key={p.venta} value={p.venta}>#{p.venta} · {p.canal} · {p.folio} · {dinero(p.importe)}</option>)}
              </select></label>
            <Monto campo="deposito" titulo="Depósito neto" /><Monto campo="comision" titulo="Comisión" cero />
            <Referencia />
            <button className="btn btn-primary">Conciliar cobro</button>
          </fieldset>
        </form>}
        <DataTable data={objectsToTable(datos.cobros)} pageSize={6} />
      </SectionCard>
      <SectionCard titulo="Movimientos del período">
        <DataTable data={objectsToTable(datos.movimientos)} pageSize={8} />
      </SectionCard>
      <Autorizaciones />
      <SectionCard titulo="Movimientos del monedero" subtitulo="Los valores negativos corresponden a devoluciones o cancelaciones.">
        <DataTable data={objectsToTable(datos.puntos)} pageSize={6} />
      </SectionCard>
    </>}
    <ConfirmDialog abierto={!!solicitud} titulo="Confirmar registro" mensaje={solicitud?.texto ?? ''}
      textoConfirmar="Confirmar registro" onCancelar={() => { if (!ocupado) confirmar(null) }} onConfirmar={enviar} />
  </div>
}

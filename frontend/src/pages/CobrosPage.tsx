import { useState, type FormEvent } from 'react'
import { CreditCard, Landmark } from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { useApi } from '../api/useApi'
import { ErrorState, LoadingState } from '../components/ui/Status'
import { SectionCard } from '../components/ui/SectionCard'
import { type Cobros, Canales, EnlaceCobro } from '../components/ventas/Cobros'

export function CobrosPage() {
  const consulta = useApi<Cobros>('/api/ventas/cobros')
  if (consulta.error) return <ErrorState mensaje={consulta.error} />
  if (!consulta.data) return <LoadingState />
  return <Formulario inicial={consulta.data} />
}

function Formulario({ inicial }: { inicial: Cobros }) {
  const [datos, setDatos] = useState(inicial)
  const [guardando, setGuardando] = useState(false)
  const [error, setError] = useState('')
  const [guardado, setGuardado] = useState(false)
  const [prueba, setPrueba] = useState('')
  const [probando, setProbando] = useState(false)
  const [pendiente, setPendiente] = useState(false)
  const usaClip = datos.tarjeta_automatica && datos.tarjeta === 'CLIP'
  const usaMercado = datos.spei_automatico || (datos.tarjeta_automatica && ['MERCADO_PAGO', 'POINT'].includes(datos.tarjeta))

  function cambiar(cambios: Partial<Cobros>) {
    setDatos(anterior => ({ ...anterior, ...cambios }))
    setGuardado(false)
    setError('')
  }

  async function comprobar(proveedor: string) {
    setProbando(true)
    setError('')
    setPrueba('')
    try {
      const { data } = await client.post('/api/config/cobros/comprobar?proveedor=' + proveedor)
      setPrueba(data.mensaje)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setProbando(false)
    }
  }

  async function guardar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault()
    if (guardando || probando) return
    const formulario = evento.currentTarget
    const claves = new FormData(formulario)
    setGuardando(true)
    setError('')
    setGuardado(false)
    try {
      const { tarjeta, enlace, terminal, transferencia, banco, titular, clabe } = datos
      const respuesta = await client.put<Cobros>('/api/config/cobros/ajustes', {
        tarjeta, enlace, terminal, transferencia, banco, titular, clabe,
        tarjeta_automatica: datos.tarjeta_automatica,
        spei_automatico: datos.spei_automatico,
        mp_token: claves.get('mp_token'),
        clip_key: claves.get('clip_key'),
        clip_secret: claves.get('clip_secret'),
      })
      formulario.querySelectorAll<HTMLInputElement>('input[type=password]').forEach(campo => { campo.value = '' })
      setDatos(respuesta.data)
      setPendiente(false)
      setGuardado(true)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setGuardando(false)
    }
  }

  return (
    <form className="max-w-5xl space-y-4" onSubmit={guardar} onChange={() => {
      setPendiente(true); setPrueba(''); setGuardado(false); setError('')
    }}>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        El efectivo siempre está disponible. Elige cómo aceptar otros pagos en todas las cajas de la tienda.
        En modo manual, el cajero verifica el abono. En automático, la caja consulta al proveedor por internet.
      </p>
      <fieldset disabled={guardando || probando} className="grid gap-4 md:grid-cols-2">
        <SectionCard titulo="Tarjeta" acciones={<CreditCard className="h-5 w-5 text-brand-600" />}>
          <div className="space-y-4 p-5">
            <label className="block">
              <span className="label">Confirmación de tarjeta</span>
              <select className="input" value={!datos.tarjeta ? '' : datos.tarjeta_automatica ? 'auto' : 'manual'}
                onChange={e => cambiar({
                  tarjeta: e.target.value === 'auto' ? 'MERCADO_PAGO' : e.target.value ? 'TERMINAL' : '',
                  tarjeta_automatica: e.target.value === 'auto', enlace: '', qr: '', terminal: '',
                })}>
                <option value="">Desactivada</option>
                <option value="manual">Manual</option>
                <option value="auto">Automática</option>
              </select>
            </label>
            {datos.tarjeta && <label className="block">
              <span className="label">Proveedor de tarjeta</span>
              <select className="input" value={datos.tarjeta}
                onChange={e => cambiar({ tarjeta: e.target.value as Cobros['tarjeta'], enlace: '', qr: '', terminal: '' })}>
                {datos.tarjeta_automatica ? <>
                  <option value="MERCADO_PAGO">Mercado Pago · Checkout Pro</option>
                  <option value="POINT">Mercado Pago · Terminal Point</option>
                  <option value="CLIP">Clip · Checkout Redireccionado</option>
                </> : Object.entries(Canales).map(([valor, nombre]) => <option key={valor} value={valor}>{nombre}</option>)}
              </select>
            </label>}
            {datos.tarjeta === 'POINT' ? (
              <label className="block">
                <span className="label">ID de terminal Point</span>
                <input className="input" maxLength={120} required value={datos.terminal}
                  onChange={e => cambiar({ terminal: e.target.value })} placeholder="MODELO__SERIE" />
                <span className="mt-2 block text-sm">Usa el ID completo de tu terminal en modo PDV. Guarda y pulsa Comprobar Mercado Pago antes de cobrar.</span>
              </label>
            ) : datos.tarjeta_automatica ? (
              <p className="text-sm">Cada venta genera un QR con el importe exacto. El cliente paga desde su teléfono en la página del proveedor.</p>
            ) : datos.tarjeta === 'TERMINAL' ? (
              <label className="block">
                <span className="label">Nombre de la terminal o banco</span>
                <input className="input" placeholder="Ej. Terminal del mostrador" maxLength={60} required
                  value={datos.terminal} onChange={e => cambiar({ terminal: e.target.value })} />
              </label>
            ) : datos.tarjeta ? (
              <>
                <label className="block">
                  <span className="label">Enlace de cobro</span>
                  <input className="input" type="url" required maxLength={400} placeholder="https://…"
                    value={datos.enlace} onChange={e => cambiar({ enlace: e.target.value, qr: '' })} />
                </label>
                <p className="text-sm">Pega un enlace reutilizable de monto abierto de tu cuenta. Guarda y escanea el QR para revisar el destinatario antes de usarlo en caja.</p>
                {datos.qr && <EnlaceCobro datos={datos} />}
              </>
            ) : <p className="text-sm">Si no tienes terminal, puedes elegir un enlace de cobro de Clip o Mercado Pago. Necesitas una cuenta del proveedor elegido.</p>}
            <p className="text-xs text-slate-500">Nunca captures el número, NIP o CVV de una tarjeta.</p>
          </div>
        </SectionCard>
        <SectionCard titulo="Transferencia bancaria" acciones={<Landmark className="h-5 w-5 text-brand-600" />}>
          <div className="space-y-4 p-5">
            <label className="block">
              <span className="label">Confirmación de transferencia</span>
              <select className="input" value={!datos.transferencia ? '' : datos.spei_automatico ? 'auto' : 'manual'}
                onChange={e => cambiar({ transferencia: Boolean(e.target.value), spei_automatico: e.target.value === 'auto' })}>
                <option value="">Desactivada</option>
                <option value="manual">Manual · CLABE del negocio</option>
                <option value="auto">Automática · Mercado Pago</option>
              </select>
            </label>
            {datos.spei_automatico ? (
              <p className="text-sm">Necesitas una cuenta de Mercado Pago con transferencia bancaria habilitada. El cliente debe seguir las instrucciones del QR. Los depósitos directos a tu CLABE se verifican en modo manual.</p>
            ) : datos.transferencia && <>
              <label className="block">
                <span className="label">Banco</span>
                <input className="input" maxLength={60} required value={datos.banco} onChange={e => cambiar({ banco: e.target.value })} />
              </label>
              <label className="block">
                <span className="label">Titular de la cuenta</span>
                <input className="input" maxLength={100} required value={datos.titular} onChange={e => cambiar({ titular: e.target.value })} />
              </label>
              <label className="block">
                <span className="label">CLABE de 18 dígitos</span>
                <input className="input tabular-nums" inputMode="numeric" maxLength={24} required value={datos.clabe}
                  onChange={e => cambiar({ clabe: e.target.value })} />
              </label>
              <p className="text-sm">El cajero podrá mostrar estos datos al cliente. La validación de la CLABE comprueba su formato y dígito verificador. Revisa que pertenezca a tu cuenta.</p>
            </>}
          </div>
        </SectionCard>
      </fieldset>
      {(usaMercado || usaClip) && (
        <SectionCard titulo="Credenciales de producción" subtitulo="Deja los campos vacíos para conservar las claves guardadas en este equipo.">
          <fieldset disabled={guardando || probando} className="grid gap-4 p-5 sm:grid-cols-2">
            {usaMercado && <label className="block sm:col-span-2">
              <span className="label">Mercado Pago · Access Token</span>
              <input className="input" type="password" name="mp_token" autoComplete="new-password" maxLength={500} />
            </label>}
            {usaClip && <>
              <label className="block">
                <span className="label">Clip · API Key</span>
                <input className="input" type="password" name="clip_key" autoComplete="new-password" maxLength={500} />
              </label>
              <label className="block">
                <span className="label">Clip · API Secret</span>
                <input className="input" type="password" name="clip_secret" autoComplete="new-password" maxLength={500} />
              </label>
            </>}
            <p className="text-xs text-slate-600 dark:text-slate-300 sm:col-span-2">Las claves se guardan cifradas. Guarda los cambios antes de comprobar la conexión. La prueba no genera cargos.</p>
            {usaMercado && <button type="button" disabled={pendiente || probando || guardando} className="btn btn-ghost" onClick={() => void comprobar('MERCADO_PAGO')}>Comprobar Mercado Pago</button>}
            {usaClip && <button type="button" disabled={pendiente || probando || guardando} className="btn btn-ghost" onClick={() => void comprobar('CLIP')}>Comprobar Clip</button>}
            {(prueba || probando) && <p role="status" className="sm:col-span-2 text-sm">{probando ? 'Comprobando…' : prueba}</p>}
          </fieldset>
        </SectionCard>
      )}
      <div className="flex flex-wrap items-center gap-4">
        <button className="btn btn-primary" disabled={guardando || probando}>{guardando ? 'Guardando…' : 'Guardar métodos de pago'}</button>
        {guardado && <p role="status" className="text-sm text-emerald-700">Cambios guardados. Se aplicarán al abrir una nueva venta.</p>}
        {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
      </div>
    </form>
  )
}

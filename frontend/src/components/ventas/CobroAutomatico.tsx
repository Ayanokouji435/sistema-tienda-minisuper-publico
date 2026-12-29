import { useEffect, useRef, useState } from 'react'
import client, { errorMessage } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { dinero } from '../../utils/csv'

export interface Orden {
  efectivo_mixto: number
  orden: string
  total: number
  metodo: 'TARJETA' | 'TRANSFERENCIA'
  proveedor: 'CLIP' | 'MERCADO_PAGO'
  qr?: string
  terminal_point?: string | null
  requiere_id?: boolean
  creada?: string
}

interface Estado {
  estado: 'PENDIENTE' | 'PAGADA' | 'VENCIDA'
  id_venta?: number
  qr?: string
  enlace_vencido?: boolean
}

export function nombreProveedor(orden: Orden) {
  if (orden.terminal_point) return 'Mercado Pago Point'
  return orden.proveedor === 'CLIP' ? 'Clip' : 'Mercado Pago'
}

export function CobroAutomatico({ orden, alPagar, alCerrar }: {
  orden: Orden
  alPagar: (id: number) => void
  alCerrar: () => void
}) {
  const [qr, setQr] = useState(orden.qr)
  const [error, setError] = useState('')
  const [vencida, setVencida] = useState(false)
  const [caducado, setCaducado] = useState(false)
  const [intento, setIntento] = useState(0)
  const [idPoint, vincular] = useState('')
  const { user } = useAuth()
  const [aclarando, aclarar] = useState(false)
  const finalizado = useRef(false)
  const pagar = useRef(alPagar)
  useEffect(() => { pagar.current = alPagar }, [alPagar])

  useEffect(() => {
    let vigente = true
    let temporizador: number
    let mostrarQr = !orden.qr
    async function consultar() {
      try {
        const { data } = await client.post<Estado>(
          '/api/ventas/cobros/' + orden.orden + '/verificar', null, { params: { mostrar_qr: mostrarQr, id_point: idPoint || undefined } },
        )
        if (!vigente || finalizado.current) return
        if (data.estado === 'PAGADA' && data.id_venta) {
          finalizado.current = true
          pagar.current(data.id_venta)
          return
        }
        if (data.estado === 'VENCIDA') {
          setVencida(true)
          return
        }
        if (data.qr) setQr(data.qr)
        mostrarQr = false
        setCaducado(Boolean(data.enlace_vencido))
        temporizador = window.setTimeout(consultar, data.enlace_vencido ? 15000 : 5000)
      } catch (err) {
        if (vigente) setError(errorMessage(err))
      }
    }
    void consultar()
    return () => {
      vigente = false
      window.clearTimeout(temporizador)
    }
  }, [orden, intento, idPoint])

  return (
    <div className="space-y-4 p-5 text-center">
      <p className="text-sm">{nombreProveedor(orden)} · {orden.metodo === 'TARJETA' ? 'Tarjeta' : 'Transferencia SPEI'} · {orden.orden.slice(-8)}</p>
      <p className="text-3xl font-bold tabular-nums">{dinero(orden.total)} MXN</p>
      {orden.terminal_point && <div className="space-y-1 break-words text-sm">
        <p>Terminal · {orden.terminal_point}</p>
        <p className="select-all">Referencia · {orden.orden}</p>
        <p>Confirma en el dispositivo que el importe sea correcto antes de presentar la tarjeta.</p>
      </div>}
      {orden.efectivo_mixto > 0 && (
        <p className="rounded-xl bg-brand-50 p-3 text-sm font-semibold">
          Total {dinero(orden.total + orden.efectivo_mixto)} · Efectivo separado {dinero(orden.efectivo_mixto)}.
          {' '}{vencida ? 'Revisa el pago y devuelve el efectivo si no se completó la compra.' :
            'Mantén el efectivo separado hasta confirmar la venta.'}
        </p>
      )}
      {vencida ? <p role="status">La orden se cerró sin pago confirmado. Si retomaste una venta suspendida, vuelve a encontrarla en Mis ventas suspendidas.</p>
        : error ? (
          <div className="space-y-3">
            <p role="alert" className="text-sm text-rose-700">{error}</p>
            <p className="text-sm">Si el cliente ya pagó, consulta esta misma orden para evitar un segundo cobro.</p>
            {orden.terminal_point && orden.requiere_id && <form className="space-y-2" onSubmit={evento => {
              evento.preventDefault()
              vincular(String(new FormData(evento.currentTarget).get('id_point')).trim())
              setError('')
              setIntento(i => i + 1)
            }}>
              <label className="block text-sm">ID de orden en Mercado Pago
                <input name="id_point" className="input" required maxLength={103} placeholder="ORD…" />
              </label>
              <button className="btn btn-ghost">Verificar orden de terminal</button>
            </form>}
            {orden.requiere_id && user?.rol === 'DUENO' && <details className="text-left text-sm">
              <summary className="cursor-pointer">Mercado Pago confirmó que no se creó la orden</summary>
              <p className="my-2">Solo después de 30 minutos y con confirmación del proveedor. Si hay dudas, deja el intento pendiente.</p>
              <form className="space-y-2" onSubmit={async e => {
                e.preventDefault()
                if (aclarando) return
                const f = new FormData(e.currentTarget)
                aclarar(true)
                try {
                  await client.post('/api/ventas/cobros/' + orden.orden + '/aclarar-point', {
                    password: f.get('password'), folio: f.get('folio'), sin_cargo: f.has('sin_cargo'),
                  })
                  setVencida(true)
                } catch (err) { setError(errorMessage(err)) }
                finally { aclarar(false) }
              }}>
                <label>Folio de aclaración<input name="folio" className="input" minLength={3} maxLength={64} required /></label>
                <label>Contraseña del dueño<input type="password" name="password" className="input" autoComplete="current-password" required /></label>
                <label className="block"><input name="sin_cargo" type="checkbox" required /> Confirmé con el proveedor que no hubo cargo.</label>
                <button disabled={aclarando} className="btn btn-ghost">Cerrar intento sin cargo</button>
              </form>
            </details>}
            <button className="btn btn-primary" onClick={() => { setError(''); setIntento(i => i + 1) }}>
              Reintentar consulta
            </button>
          </div>
        ) : (
          <>
            {caducado ? <p>El QR venció. Seguimos consultando si se acreditó el pago.</p> : qr && (
              <>
                <img src={qr} alt="QR de pago de esta venta" className="mx-auto w-64 max-w-full rounded-xl bg-[#fff]" />
                <p className="text-sm">Escanea el QR y completa el pago con {orden.metodo === 'TARJETA' ? 'tarjeta' : 'transferencia'}.</p>
              </>
            )}
            <p role="status" className="rounded-xl bg-brand-50 px-3 py-2 text-sm font-semibold text-brand-700">
              Esperando confirmación del proveedor…
            </p>
          </>
        )}
      {!vencida && <p className="text-xs text-slate-500">La caja seguirá verificando el cobro mientras el sistema esté abierto. Puedes retomarlo desde Cobros pendientes.</p>}
      <button className="btn btn-ghost" onClick={alCerrar}>{vencida ? 'Cerrar' : 'Dejar pendiente'}</button>
    </div>
  )
}

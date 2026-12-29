import { dinero } from '../../utils/csv'

export const Canales = {
  TERMINAL: 'Terminal externa',
  CLIP: 'Clip · enlace de negocio',
  MERCADO_PAGO: 'Mercado Pago · enlace de cobro',
}

export interface Cobros {
  turno_cerrado?: boolean
  tarjeta: '' | 'POINT' | keyof typeof Canales
  terminal: string
  enlace: string
  qr?: string
  transferencia: boolean
  tarjeta_automatica: boolean
  spei_automatico: boolean
  banco: string
  titular: string
  clabe: string
  version: string
}

export function EnlaceCobro({ datos }: { datos: Cobros }) {
  return (
    <div className="max-w-full text-center">
      <img className="mx-auto h-52 w-52 rounded-xl bg-[#fff]" src={datos.qr} alt="QR del enlace de cobro" />
      <p className="mt-1 break-all text-xs text-slate-500">{datos.enlace}</p>
    </div>
  )
}

interface Props {
  datos: Cobros
  transferencia: boolean
  total: number
  vacio: boolean
  listo: boolean
}

export function VerificarCobro({ datos, transferencia, total, vacio, listo }: Props) {
  const monto = dinero(total)
  if (!listo) {
    return <p className="text-sm text-slate-500 sm:col-span-2" role="status">
      {vacio ? 'Agrega productos para ver los datos del cobro.' : total <= 0
        ? 'El importe debe ser mayor que cero.' : 'Verificando el total de la venta…'}
    </p>
  }
  return (
    <div className="space-y-4 rounded-xl border border-brand-100 bg-brand-50/70 p-4 sm:col-span-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <strong>{transferencia ? 'Transferencia SPEI' : datos.tarjeta === 'POINT' ? 'Mercado Pago Point' : datos.tarjeta && Canales[datos.tarjeta]}</strong>
        <span className="text-xl font-bold tabular-nums">{monto}</span>
      </div>
      <div className="space-y-4">
        {transferencia ? (
          <div className="space-y-1 break-words text-sm">
            <p>{datos.banco} · {datos.titular}</p>
            <p className="select-all text-lg font-bold tabular-nums">CLABE {datos.clabe}</p>
          </div>
        ) : datos.tarjeta === 'TERMINAL' ? (
          <p className="text-sm">Cobra {monto} en {datos.terminal} y espera la aprobación.</p>
        ) : (
          <div className="grid items-center gap-4 sm:grid-cols-2">
            <EnlaceCobro datos={datos} />
            <p className="text-sm">El cliente escanea el QR e ingresa {monto} en la página del proveedor. Comprueba el importe y el estado del pago en la cuenta del negocio.</p>
          </div>
        )}
        <label className="block">
          <span className="label">{transferencia ? 'Clave de rastreo o referencia bancaria' : 'Folio de autorización o de operación'}</span>
          <input className="input" name="referencia_pago" autoComplete="off" required minLength={3} maxLength={64}
            placeholder={transferencia ? 'Referencia del abono' : 'Folio del cobro, nunca el número de tarjeta'} />
        </label>
        <label className="flex items-start gap-2 text-sm font-semibold">
          <input className="mt-1" type="checkbox" name="pago_verificado" required />
          {transferencia ? 'Verifiqué el abono en la cuenta del negocio por ' : 'Verifiqué la aprobación del cobro con tarjeta por '}{monto}.
        </label>
      </div>
    </div>
  )
}

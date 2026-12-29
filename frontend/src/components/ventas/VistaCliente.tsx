import { useEffect, useRef, useState } from 'react'
import { tituloMarca, useIdentidad } from '../../Identidad'
import { dinero } from '../../utils/csv'
import { formatearCantidad, importeLinea, type ItemCarrito } from './model'

type Pantalla = (texto: string, abrir: boolean) => Promise<boolean>
type Escritorio = Window & { pywebview?: { api?: { pantalla_cliente?: Pantalla } } }

// Las llamadas al escritorio se ejecutan en hilos separados. Conserva el orden
// de los cambios, incluido el cierre al salir de una venta.
let cola = Promise.resolve(true)
function enviar(api: Pantalla, texto: string, abrir = false) {
  cola = cola.then(() => api(texto, abrir)).catch(() => false)
  return cola
}

interface Props {
  items: ItemCarrito[]
  total: number
  puntos: number
  borrador: string
  requierePin: boolean
}

export function VistaCliente({ items, total, puntos, borrador, requierePin }: Props) {
  const { marca } = useIdentidad()
  const [aviso, avisar] = useState('')
  const pantalla = useRef<Window | null>(null)
  const nativa = useRef<Pantalla | null>(null)
  const folio = borrador.slice(0, 8).toUpperCase()
  const listo = items.every(i => i.promoLista && i.cantidad > 0) && total > 0 && Number.isInteger(puntos) && puntos >= 0
  const lineas = items.map(i => {
    const cantidad = formatearCantidad(i.cantidad, i.unidadMedida, i.esGranel)
    const importe = importeLinea(i.cantidad, i.unidadMedida, i.precio, i.descuentoAplicado, i.esGranel)
    return cantidad + ' × ' + i.nombre + ' · ' + dinero(importe)
  })
  const texto = [tituloMarca(marca), 'Pedido #' + folio, ...lineas,
    ...(puntos ? ['Canje solicitado · −' + dinero(puntos / 100)] : []),
    'Total estimado · ' + dinero(total),
    ...(requierePin ? ['Precio pendiente de autorización.'] : []),
    'Sujeto a disponibilidad y confirmación en caja. Sin cobro ni reserva.'].join('\n')
  const contenido = listo ? texto : 'Revisando pedido…'

  function mostrar() {
    avisar('')
    const api = (window as Escritorio).pywebview?.api?.pantalla_cliente
    if (api) {
      nativa.current = api
      void enviar(api, contenido, true).then(ok => {
        if (!ok) avisar('No se pudo abrir la pantalla del cliente. Vuelve a intentarlo.')
      })
      return
    }
    let ventana = pantalla.current
    if (!ventana || ventana.closed) {
      ventana = window.open('', '_blank', 'width=680,height=800')
      if (!ventana) {
        avisar('La ventana adicional no está disponible. Puedes mostrar el resumen de esta sección.')
        return
      }
      ventana.opener = null
      ventana.document.title = 'Resumen del pedido'
      ventana.document.body.style.cssText = 'margin:0;padding:6vw;background:#102640;color:white;font:600 24px/1.7 Segoe UI,sans-serif;white-space:pre-line;overflow-wrap:anywhere'
      pantalla.current = ventana
    }
    ventana.document.body.textContent = contenido
    ventana.focus()
  }

  useEffect(() => {
    if (nativa.current) void enviar(nativa.current, contenido)
    const ventana = pantalla.current
    if (ventana && !ventana.closed) ventana.document.body.textContent = contenido
  }, [contenido])

  useEffect(() => {
    const cerrar = () => {
      if (nativa.current) void enviar(nativa.current, '')
      nativa.current = null
      pantalla.current?.close()
      pantalla.current = null
    }
    window.addEventListener('pagehide', cerrar)
    return () => { window.removeEventListener('pagehide', cerrar); cerrar() }
  }, [borrador])

  return <details className="card p-4 text-sm">
    <summary className="cursor-pointer font-semibold">Pedido y pantalla del cliente</summary>
    <p className="my-3">Usa Suspender venta para guardar el pedido en esta caja. Al retomarlo se recalculan los precios.</p>
    <p className="whitespace-pre-line break-words rounded-lg bg-slate-100 p-4 text-base leading-7 dark:bg-slate-900 dark:text-slate-100">{contenido}</p>
    <div className="mt-3 flex flex-wrap gap-2">
      <button type="button" className="btn btn-ghost" onClick={mostrar}>Abrir pantalla del cliente</button>
      <button type="button" className="btn btn-ghost" disabled={!listo} onClick={async () => {
        try {
          await navigator.clipboard.writeText(texto)
          avisar('Resumen copiado. Revisa el pedido antes de compartirlo.')
        } catch { avisar('Selecciona y copia el resumen manualmente.') }
      }}>Copiar pedido</button>
    </div>
    {aviso && <p role="status" className="mt-2">{aviso}</p>}
  </details>
}

import { useMemo, useRef, useState } from 'react'
import { Printer, Receipt } from 'lucide-react'
import client from '../api/client'
import { useApi } from '../api/useApi'
import { ErrorState, LoadingState } from './ui/Status'

const SELECTOR_PELIGROSO =
  'script, iframe, object, embed, form, input, button, textarea, select, link, meta, base'

const NOMBRE_TIENDA_TICKET = 'Sistema Tienda MiniSuper'

interface RespuestaImpresionDirecta {
  ok: boolean
  mensaje?: string
  impresora?: string
}

/** Pide al backend que envíe el ticket a la térmica configurada (200 con ok=false si no hay impresora). */
export async function imprimirTicketDirecto(idVenta: number): Promise<RespuestaImpresionDirecta> {
  const { data } = await client.post<RespuestaImpresionDirecta>(`/api/impresion/ticket/${idVenta}`)
  return data
}

/**
 * El backend devuelve el HTML del ticket (con sus propios estilos). Se sanea antes
 * de inyectarlo: se eliminan scripts, elementos activos, manejadores de eventos
 * y URL con esquemas peligrosos. Las reglas <style> del ticket se conservan.
 */
export function sanitizarHtmlTicket(html: string): string {
  if (typeof DOMParser === 'undefined') {
    return html
      .replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, '')
      .replace(/\son\w+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)/gi, '')
  }

  const doc = new DOMParser().parseFromString(html, 'text/html')
  doc.querySelectorAll(SELECTOR_PELIGROSO).forEach((nodo) => nodo.remove())

  doc.querySelectorAll('*').forEach((elemento) => {
    Array.from(elemento.attributes).forEach((atributo) => {
      const nombre = atributo.name.toLowerCase()
      const valor = atributo.value.trim().toLowerCase()
      const urlPeligrosa =
        (nombre === 'href' ||
          nombre === 'src' ||
          nombre === 'xlink:href' ||
          nombre === 'formaction') &&
        (valor.startsWith('javascript:') || valor.startsWith('data:text/html'))
      if (nombre.startsWith('on') || nombre === 'srcdoc' || urlPeligrosa) {
        elemento.removeAttribute(atributo.name)
      }
    })
  })

  const estilos = Array.from(doc.head.querySelectorAll('style'))
    .map((estilo) => estilo.outerHTML)
    .join('')
  return estilos + doc.body.innerHTML
}

/**
 * Si el logo no carga, oculta la imagen y muestra el nombre de la
 * tienda en su lugar. Funciona tanto en el visor React como en la ventana de
 * impresión (cada una tiene su propio `document`).
 */
export function instalarFallbackLogo(root: ParentNode): void {
  const nombreTienda = root.querySelector('.store')?.textContent?.trim() || NOMBRE_TIENDA_TICKET
  root.querySelectorAll<HTMLImageElement>('.logo img').forEach((img) => {
    if (img.dataset.logoFallback === 'instalado') return
    img.dataset.logoFallback = 'instalado'
    if (!img.alt) img.alt = nombreTienda

    const doc = img.ownerDocument
    const etiqueta = doc.createElement('span')
    etiqueta.className = 'receipt-logo-fallback'
    etiqueta.textContent = nombreTienda
    etiqueta.style.display = 'none'
    etiqueta.style.textAlign = 'center'
    etiqueta.style.fontWeight = 'bold'
    etiqueta.style.fontSize = '8pt'
    img.insertAdjacentElement('afterend', etiqueta)

    const mostrarFallback = () => {
      img.style.display = 'none'
      etiqueta.style.display = 'block'
    }
    img.addEventListener('error', mostrarFallback, { once: true })
    // La imagen pudo fallar antes de enganchar el listener (caché del WebView).
    if (img.complete && img.naturalWidth === 0) mostrarFallback()
  })
}

/** WebView2 redirige las ventanas emergentes al navegador externo. Imprime solo el ticket. */
async function imprimirEnVisor(idVenta: number): Promise<void> {
  const { data } = await client.get<{ html: string }>(`/api/ventas/${idVenta}/ticket`)
  const contenido = sanitizarHtmlTicket(data?.html ?? '')
  if (!contenido.trim()) throw new Error('No se recibió el contenido del ticket.')
  await new Promise<void>((resolve, reject) => {
    const visor = document.createElement('iframe')
    visor.title = 'Impresión del ticket #' + idVenta
    visor.setAttribute('sandbox', 'allow-same-origin allow-modals')
    visor.setAttribute('aria-hidden', 'true')
    visor.style.cssText = 'position:fixed;left:-10000px;top:0;width:80mm;height:1px;border:0'
    const fallo = () => {
      window.clearTimeout(limite)
      visor.remove()
      reject(new Error('No se pudo abrir la impresión del ticket.'))
    }
    const limite = window.setTimeout(fallo, 15000)
    visor.onerror = fallo
    visor.onload = () => {
      window.clearTimeout(limite)
      const ventana = visor.contentWindow
      if (!ventana || !visor.contentDocument?.body.textContent?.trim()) return fallo()
      try {
        instalarFallbackLogo(ventana.document)
        const retirar = window.setTimeout(() => visor.remove(), 120000)
        ventana.onafterprint = () => {
          window.clearTimeout(retirar)
          visor.remove()
        }
        ventana.print()
        resolve()
      } catch { fallo() }
    }
    visor.srcdoc = '<!doctype html><html><head><meta charset="utf-8"><title>Ticket de venta</title>' +
      '<style>@page{margin:0}html,body{margin:0;padding:0;width:80mm;background:#fff}</style>' +
      '</head><body>' + contenido + '</body></html>'
    document.body.appendChild(visor)
  })
}

/**
 * Impresión automática tras guardar una venta: primero se intenta la térmica
 * directa y, si no hay impresora, se cae a la ventana de impresión del navegador.
 */
export async function imprimirTicket(idVenta: number): Promise<void> {
  try {
    const respuesta = await imprimirTicketDirecto(idVenta)
    if (respuesta.ok) return
  } catch {
    // Si el endpoint no responde, se mantiene el flujo de impresión anterior.
  }
  await imprimirEnVisor(idVenta)
}

interface ReceiptPrintProps {
  idVenta: number
}

function TicketQR({ idVenta }: ReceiptPrintProps) {
  const [parte, elegir] = useState(0)
  const { data, error, loading, reload } = useApi<{ qr: string; total: number }>(
    parte ? `/api/ventas/${idVenta}/ticket/qr?parte=${parte}` : null)
  if (!parte) return <button type="button" className="btn btn-ghost mt-2" onClick={() => elegir(1)}>Mostrar QR del ticket</button>
  return <div className="my-2">
    <button type="button" className="btn btn-ghost" onClick={() => elegir(0)}>Ocultar QR</button>
    {error ? <ErrorState mensaje={error} onRetry={reload} /> : loading || !data ? <LoadingState mensaje="Preparando QR…" /> : <>
      <img className="mx-auto w-full max-w-sm bg-white" alt={'Ticket digital parte ' + parte} src={data.qr} />
      {data.total > 1 && <div className="flex items-center justify-center gap-2">
        <button type="button" className="btn btn-ghost" disabled={parte <= 1} onClick={() => elegir(parte - 1)}>Anterior</button>
        Escanea cada parte · {parte} de {data.total}
        <button type="button" className="btn btn-ghost" disabled={parte >= data.total} onClick={() => elegir(parte + 1)}>Siguiente</button>
      </div>}
    </>}
  </div>
}

export function TicketHistorial({ idVenta }: ReceiptPrintProps) {
  const [visible, setVisible] = useState(false)
  return (
    <div className="space-y-3 border-t border-slate-100 p-4">
      <button type="button" className="btn btn-ghost" aria-expanded={visible} onClick={() => setVisible(!visible)}>
        <Receipt className="h-4 w-4" />
        {visible ? 'Ocultar ticket' : 'Ver e imprimir ticket'}
      </button>
      {visible && <ReceiptPrint idVenta={idVenta} />}
    </div>
  )
}

/** Ticket térmico de una venta: se obtiene del backend y se muestra listo para imprimir. */
export function ReceiptPrint({ idVenta }: ReceiptPrintProps) {
  const url = Number.isFinite(idVenta) && idVenta > 0 ? `/api/ventas/${idVenta}/ticket` : null
  const { data, error, loading, reload } = useApi<{ html: string; resumen: string }>(url)
  const [imprimiendo, setImprimiendo] = useState(false)
  const [aviso, setAviso] = useState('')
  const visor = useRef<HTMLIFrameElement>(null)
  const htmlTicket = useMemo(() => (data?.html ? sanitizarHtmlTicket(data.html) : ''), [data?.html])

  if (!url) return null
  if (loading) return <LoadingState mensaje="Generando ticket…" />
  if (error) return <ErrorState mensaje={error} onRetry={reload} />

  const imprimir = async () => {
    if (imprimiendo) return
    setImprimiendo(true)
    setAviso('')
    try {
      const respuesta = await imprimirTicketDirecto(idVenta)
      if (respuesta.ok) {
        setAviso(respuesta.mensaje ?? 'Ticket enviado a la impresora.')
        return
      }
      setAviso(respuesta.mensaje ?? 'No hay impresora térmica; se abre la impresión del navegador.')
    } catch {
      setAviso('No se pudo conectar con la impresora térmica; se abre la impresión del navegador.')
    } finally {
      setImprimiendo(false)
    }
    visor.current?.contentWindow?.print()
  }

  return (
    <section
      role="region"
      aria-label="Ticket de venta"
      className="card mx-auto max-w-sm overflow-hidden p-4"
    >
      <div className="mb-3 flex justify-end">
        <button type="button" className="btn btn-primary" disabled={imprimiendo} onClick={imprimir}>
          <Printer className="h-4 w-4" aria-hidden="true" />
          {imprimiendo ? 'Imprimiendo…' : 'Imprimir ticket'}
        </button>
      </div>
      {aviso && <p className="no-print mb-3 text-xs text-slate-500">{aviso}</p>}
      {data?.resumen && <details className="no-print mb-3 text-sm">
        <summary className="cursor-pointer font-semibold">Compartir ticket</summary>
        <TicketQR key={idVenta} idVenta={idVenta} />
        <textarea aria-label="Resumen para compartir" className="input my-2" rows={6} readOnly value={data.resumen} />
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-ghost" onClick={async () => {
            try {
              await navigator.clipboard.writeText(data.resumen)
              setAviso('Resumen copiado.')
            } catch { setAviso('Selecciona el contenido del resumen y cópialo manualmente.') }
          }}>Copiar</button>
          {encodeURIComponent(data.resumen).length < 1750 && <>
            <a className="btn btn-ghost" target="_blank" rel="noopener noreferrer"
              href={'https://wa.me/?text=' + encodeURIComponent(data.resumen)}>WhatsApp</a>
            <a className="btn btn-ghost" target="_blank" rel="noopener noreferrer"
              href={'mailto:?subject=Ticket%20' + idVenta + '&body=' + encodeURIComponent(data.resumen)}>Correo</a>
          </>}
        </div>
        <p className="mt-2 text-xs">Revisa el resumen antes de abrir otra aplicación. Elige el destinatario y confirma allí el envío. Para tickets largos usa Copiar.</p>
      </details>}
      <iframe
        ref={visor}
        title={`Ticket de venta #${idVenta}`}
        className="block w-full rounded-lg bg-white"
        sandbox="allow-same-origin allow-modals"
        srcDoc={`<!doctype html><html><head><meta charset="utf-8"></head><body>${htmlTicket}
          <style>@media screen {
            html {width:100%} body {width:100%; max-width:320px; padding:12px; line-height:1.35}
            body,.item-name,.meta td,.item-row td,.section,.badge,.thanks,.foot {font-size:12px; line-height:1.4}
            .store,.total {font-size:15px} .meta .label {width:32%} .meta .value {width:68%}
          }</style></body></html>`}
        onLoad={(e) => {
          const frame = e.currentTarget
          const doc = frame.contentDocument
          if (!doc) return
          instalarFallbackLogo(doc)
          frame.style.height = `${Math.ceil(doc.body.getBoundingClientRect().height) + 4}px`
        }}
      />
    </section>
  )
}

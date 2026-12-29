import { useMemo, useRef, useState } from 'react'
import { Printer, Receipt } from 'lucide-react'
import client from '../api/client'
import { useApi } from '../api/useApi'
import { ErrorState, LoadingState } from './ui/Status'

const SELECTOR_PELIGROSO =
  'script, iframe, object, embed, form, input, button, textarea, select, link, meta, base'

/** Recurso servido por la propia API (frontend/dist/public); lo usan también Login y AppShell. */
export const RUTA_LOGO_TICKET = '/icono.svg'
export const NOMBRE_TIENDA_TICKET = 'Mini Super Doña Delfi Y Don Martin'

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
 * La imagen del logo (/icono.svg) NO es javascript: ni data:text/html, así que
 * se conserva explícitamente.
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
      // El logo del ticket es un recurso local servido por la API. Blindamos
      // que el saneado no lo quite: no usa un esquema peligroso.
      const esLogoLocal = (nombre === 'src' || nombre === 'href') && valor === RUTA_LOGO_TICKET
      const urlPeligrosa =
        (nombre === 'href' ||
          nombre === 'src' ||
          nombre === 'xlink:href' ||
          nombre === 'formaction') &&
        (valor.startsWith('javascript:') || valor.startsWith('data:text/html'))
      if (!esLogoLocal && (nombre.startsWith('on') || nombre === 'srcdoc' || urlPeligrosa)) {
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
 * Si el SVG del logo no carga, oculta la imagen y muestra el nombre de la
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

/** Abre el ticket en una ventana aparte y dispara la impresión (papel de 80 mm). */
async function abrirTicketEnVentana(idVenta: number): Promise<void> {
  // Se abre antes del await para no perder la activación del usuario (bloqueo de pop-ups).
  const ventana = window.open('', '_blank', 'width=420,height=900')
  if (!ventana) {
    throw new Error('Permite ventanas emergentes para imprimir el ticket.')
  }
  try {
    const { data } = await client.get<{ html: string }>(`/api/ventas/${idVenta}/ticket`)
    ventana.document.open()
    ventana.document.write(
      '<!doctype html><html><head><meta charset="utf-8"><title>Ticket de venta</title>' +
        '<style>@page{size:80mm auto;margin:0}html,body{margin:0;padding:0;width:80mm;background:#fff}' +
        'body{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}</style></head><body></body></html>',
    )
    ventana.document.close()
    ventana.document.body.innerHTML = sanitizarHtmlTicket(data?.html ?? '')
    instalarFallbackLogo(ventana.document.body)
    ventana.focus()
    ventana.print()
  } catch (error) {
    ventana.close()
    throw error
  }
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
  await abrirTicketEnVentana(idVenta)
}

interface ReceiptPrintProps {
  idVenta: number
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
  const { data, error, loading, reload } = useApi<{ html: string }>(url)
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

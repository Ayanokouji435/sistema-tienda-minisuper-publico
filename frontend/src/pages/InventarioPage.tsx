import { useEffect, useId, useMemo, useState, type FormEvent, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  ArrowLeftRight,
  CheckCircle2,
  ClipboardList,
  Download,
  FileSpreadsheet,
  Package,
  Plus,
  RefreshCw,
  SlidersHorizontal,
  X,
  type LucideIcon,
} from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { tienePermiso } from '../components/layout/AppShell'
import { useApi } from '../api/useApi'
import { DataTable } from '../components/ui/DataTable'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { AuthUser, CellValue, TableData } from '../types'
import { descargarBlob, descargarCsv, numero } from '../utils/csv'

type Tab = 'productos' | 'movimientos' | 'ajustes' | 'consulta'

const TABS: { clave: Tab; texto: string; icono: LucideIcon }[] = [
  { clave: 'productos', texto: 'Productos', icono: Package },
  { clave: 'movimientos', texto: 'Movimientos', icono: ArrowLeftRight },
  { clave: 'ajustes', texto: 'Ajustes', icono: SlidersHorizontal },
  // La pestaña de consulta se rotula "consulta de empleados" pero consulta
  // productos. Se expone sin requerir una nueva ruta.
  { clave: 'consulta', texto: 'Consulta de productos', icono: ClipboardList },
]

interface TipoAjuste {
  valor: string
  etiqueta: string
  descripcion: string
  color: string
}

// Textos y reglas de los tipos de ajuste de inventario.
const TIPOS_AJUSTE: TipoAjuste[] = [
  {
    valor: 'ENTRADA',
    etiqueta: 'Entrada manual',
    descripcion:
      'Recibiste mercancía sin compra formal (donación, corrección de conteo, préstamo de proveedor). Suma al stock.',
    color: 'border-sky-400 bg-sky-50 text-sky-800',
  },
  {
    valor: 'SALIDA',
    etiqueta: 'Salida manual',
    descripcion:
      'Retiraste producto sin registrarlo como venta (uso interno, muestra, préstamo). Resta al stock.',
    color: 'border-orange-400 bg-orange-50 text-orange-800',
  },
  {
    valor: 'MERMA',
    etiqueta: 'Merma',
    descripcion:
      'Producto dañado, vencido, derramado o perdido que ya no puede venderse. Resta al stock y queda registrado como pérdida.',
    color: 'border-rose-400 bg-rose-50 text-rose-800',
  },
  {
    valor: 'AJUSTE_POS',
    etiqueta: 'Ajuste positivo',
    descripcion:
      'Al hacer conteo físico encontraste MÁS unidades de las que tiene el sistema. Se suma la diferencia para cuadrar el inventario.',
    color: 'border-emerald-400 bg-emerald-50 text-emerald-800',
  },
  {
    valor: 'AJUSTE_NEG',
    etiqueta: 'Ajuste negativo',
    descripcion:
      'Al hacer conteo físico encontraste MENOS unidades de las que tiene el sistema. Se resta la diferencia para cuadrar el inventario.',
    color: 'border-rose-400 bg-rose-50 text-rose-800',
  },
]

const TIPOS_POSITIVOS = new Set(['ENTRADA', 'AJUSTE_POS'])
const TIPOS_CON_NOTA = new Set(['SALIDA', 'MERMA', 'AJUSTE_NEG'])

interface Filtros {
  texto: string
  stock: string
  desde: string
  hasta: string
  tipo: string
  referencia: string
}

interface ProductoOpcion {
  id: number
  nombre: string
  stock: number
  unidad: string
  esGranel: boolean
}

interface RespuestaAjuste {
  ok: boolean
  id_ajuste: number
  stock_final: number
}

function fechaISO(fecha: Date): string {
  const anio = fecha.getFullYear()
  const mes = String(fecha.getMonth() + 1).padStart(2, '0')
  const dia = String(fecha.getDate()).padStart(2, '0')
  return `${anio}-${mes}-${dia}`
}

const TAB_VALIDAS: Tab[] = ['productos', 'movimientos', 'ajustes', 'consulta']
const STOCKS_URL = new Set(['LOW', 'OUT'])

/** Los enlaces del sidebar llegan como /inventario?tab=ajustes. */
function tabDesdeUrl(valor: string | null): Tab {
  return TAB_VALIDAS.includes(valor as Tab) ? (valor as Tab) : 'productos'
}

/** El dashboard enlaza a /inventario?tab=productos&stock=LOW|OUT. */
function stockDesdeUrl(valor: string | null): string {
  const normalizado = String(valor ?? '').trim().toUpperCase()
  return STOCKS_URL.has(normalizado) ? normalizado : 'ALL'
}

function filtrosIniciales(stock: string = 'ALL'): Filtros {
  const hoy = new Date()
  const haceUnMes = new Date(hoy)
  haceUnMes.setMonth(haceUnMes.getMonth() - 1)
  return {
    texto: '',
    stock: stockDesdeUrl(stock),
    desde: fechaISO(haceUnMes),
    hasta: fechaISO(hoy),
    tipo: '',
    referencia: '',
  }
}

function formatoCantidad(valor: number, unidad: string, granel: boolean): string {
  const numero = Number(valor) || 0
  if (granel || unidad.trim().toLowerCase() === 'granel') {
    if (numero >= 1000 && numero % 1000 === 0) return `${numero / 1000} kg`
    return `${Math.round(numero).toLocaleString('es-MX')} g`
  }
  return numero.toLocaleString('es-MX', { maximumFractionDigits: 2 })
}

interface ModalProps {
  titulo: string
  onCerrar: () => void
  children: ReactNode
}

function Modal({ titulo, onCerrar, children }: ModalProps) {
  const tituloId = useId()

  useEffect(() => {
    const alPresionar = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape') onCerrar()
    }
    window.addEventListener('keydown', alPresionar)
    return () => window.removeEventListener('keydown', alPresionar)
  }, [onCerrar])

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-ink-900/50 p-4 backdrop-blur-sm"
      onClick={onCerrar}
    >
      <div
        className="card flex max-h-[90vh] w-full max-w-xl flex-col overflow-hidden"
        role="dialog"
        aria-modal="true"
        aria-labelledby={tituloId}
        onClick={(evento) => evento.stopPropagation()}
      >
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <h2 id={tituloId} className="text-sm font-bold text-ink-900">{titulo}</h2>
          <button
            type="button"
            className="rounded-lg p-1.5 hover:bg-slate-100"
            onClick={onCerrar}
            aria-label="Cerrar"
          >
            <X className="h-5 w-5 text-slate-500" />
          </button>
        </header>
        <div className="scroll-thin min-h-0 overflow-y-auto">{children}</div>
      </div>
    </div>
  )
}

/** Formato de celda según el tipo de columna. */
function formatearCelda(columna: string, valor: CellValue, unidad: string): string {
  if (valor === null || valor === undefined || valor === '') return ''
  const nombre = columna.trim().toLowerCase()
  if (nombre === 'stock' || nombre === 'cantidad') {
    return formatoCantidad(Number(valor) || 0, unidad, unidad.trim().toLowerCase() === 'granel')
  }
  if (nombre === 'precio_venta' || nombre === 'precio_compra') return numero(valor)
  if (typeof valor === 'boolean') return valor ? 'Sí' : 'No'
  return String(valor)
}

/**
 * Tabla de inventario con alerta visual: fila roja si stock <= 0,
 * amarilla si está entre 1 y 5, con tooltip explicativo.
 */
function TablaStock({ data }: { data: TableData }) {
  const indiceStock = data.columns.indexOf('stock')
  const indiceUnidad = data.columns.indexOf('unidad_medida')

  return (
    <div className="table-wrap scroll-thin">
      <table className="data-table">
        <thead>
          <tr>
            {data.columns.map((columna) => (
              <th key={columna} scope="col">{columna.replace(/_/g, ' ')}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.length === 0 ? (
            <tr>
              <td colSpan={data.columns.length} className="py-12 text-center text-sm text-slate-500">
                No hay registros para mostrar.
              </td>
            </tr>
          ) : (
            data.rows.map((fila, filaIdx) => {
              const unidad = String(fila[indiceUnidad] ?? '')
              const stock = Number(fila[indiceStock] ?? 0)
              const agotado = indiceStock >= 0 && stock <= 0
              const bajo = indiceStock >= 0 && stock > 0 && stock <= 5
              return (
                <tr
                  key={filaIdx}
                  style={
                    agotado
                      ? { backgroundColor: '#d13438', color: '#fff' }
                      : bajo
                        ? { backgroundColor: '#fbbc05', color: '#000' }
                        : undefined
                  }
                  title={
                    agotado
                      ? 'Producto agotado'
                      : bajo
                        ? 'Stock bajo: entre 1 y 5 unidades'
                        : undefined
                  }
                >
                  {fila.map((valor, colIdx) => (
                    <td key={colIdx}>
                      {formatearCelda(data.columns[colIdx] ?? '', valor, unidad)}
                    </td>
                  ))}
                </tr>
              )
            })
          )}
        </tbody>
      </table>
    </div>
  )
}

export function puedeAbrirInventario(user: AuthUser | null, valor: string | null) {
  const tab = tabDesdeUrl(valor)
  if (tab === 'movimientos') return user?.rol === 'DUENO'
  if (tab === 'ajustes') return tienePermiso(user, 'puede_ajustar_inventario') || tienePermiso(user, 'puede_editar_inventario')
  return tienePermiso(user, tab === 'consulta' ? 'puede_ver_productos' : 'puede_ver_stock')
}

export function InventarioPage() {
  const { user } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const [tab, setTab] = useState<Tab>(() => tabDesdeUrl(searchParams.get('tab')))
  const stockInicial = stockDesdeUrl(searchParams.get('stock'))
  const [filtros, setFiltros] = useState<Filtros>(() => filtrosIniciales(stockInicial))
  const [borrador, setBorrador] = useState<Filtros>(() => filtrosIniciales(stockInicial))

  const [modalAbierto, setModalAbierto] = useState(false)
  const [idProducto, setIdProducto] = useState('')
  const [tipoAjuste, setTipoAjuste] = useState('ENTRADA')
  const [cantidad, setCantidad] = useState('')
  const [nota, setNota] = useState('')
  const [errorAjuste, setErrorAjuste] = useState('')
  const [guardando, setGuardando] = useState(false)
  const [mensaje, setMensaje] = useState('')
  const [exportando, setExportando] = useState(false)

  const consulta = useMemo(() => {
    const params = new URLSearchParams()
    if (tab === 'productos') {
      if (filtros.texto.trim()) params.set('q', filtros.texto.trim())
      if (filtros.stock !== 'ALL') params.set('stock', filtros.stock)
    } else if (tab === 'movimientos') {
      if (filtros.desde) params.set('desde', filtros.desde)
      if (filtros.hasta) params.set('hasta', filtros.hasta)
      if (filtros.texto.trim()) params.set('producto', filtros.texto.trim())
      if (filtros.tipo) params.set('tipo', filtros.tipo)
      if (filtros.referencia) params.set('referencia', filtros.referencia)
    } else if (tab === 'ajustes') {
      if (filtros.desde) params.set('desde', filtros.desde)
      if (filtros.hasta) params.set('hasta', filtros.hasta)
    } else {
      // La consulta solo busca por nombre / marca / código.
      if (filtros.texto.trim()) params.set('q', filtros.texto.trim())
    }
    return params.toString()
  }, [tab, filtros])

  const url = useMemo(() => {
    const ruta = tab === 'consulta' ? '/api/inventario/consulta-productos' : `/api/inventario/${tab}`
    return `${ruta}${consulta ? `?${consulta}` : ''}`
  }, [tab, consulta])

  const { data, error, loading, reload } = useApi<TableData>(url)
  // Stock en vivo para el modal: el propio router expone la unidad y es_granel.
  const opciones = useApi<TableData>(modalAbierto ? '/api/inventario/productos-para-ajuste' : null)

  const productos = useMemo<ProductoOpcion[]>(() => {
    if (!opciones.data) return []
    const columnas = opciones.data.columns
    const indice = (nombre: string) => columnas.indexOf(nombre)
    const iId = indice('id_producto')
    const iNombre = indice('nombre')
    const iStock = indice('stock')
    const iUnidad = indice('unidad_medida')
    const iGranel = indice('es_granel')
    return opciones.data.rows
      .map((fila) => {
        const unidad = String(fila[iUnidad] ?? '')
        return {
          id: Number(fila[iId] ?? 0),
          nombre: String(fila[iNombre] ?? ''),
          stock: Number(fila[iStock] ?? 0),
          unidad,
          esGranel: Number(fila[iGranel] ?? 0) === 1 || unidad.trim().toLowerCase() === 'granel',
        }
      })
      .filter((producto) => producto.id > 0 && producto.nombre)
  }, [opciones.data])

  const seleccionado = productos.find((producto) => producto.id === Number(idProducto)) ?? null
  const esGranel = seleccionado?.esGranel ?? false
  const unidad = seleccionado?.unidad ?? ''
  const infoTipo = TIPOS_AJUSTE.find((tipo) => tipo.valor === tipoAjuste)
  const requiereNota = TIPOS_CON_NOTA.has(tipoAjuste)

  const stockFinalVista = useMemo(() => {
    if (!seleccionado || !cantidad.trim()) return '—'
    const valor = Number(cantidad)
    if (!Number.isFinite(valor)) return '—'
    const signo = TIPOS_POSITIVOS.has(tipoAjuste) ? 1 : -1
    return formatoCantidad(seleccionado.stock + signo * valor, unidad, esGranel)
  }, [seleccionado, cantidad, tipoAjuste, unidad, esGranel])

  const resumenStock = useMemo(() => {
    if (tab !== 'productos' || !data) return { bajo: 0, agotados: 0 }
    const indice = data.columns.indexOf('stock')
    if (indice < 0) return { bajo: 0, agotados: 0 }
    let bajo = 0
    let agotados = 0
    for (const fila of data.rows) {
      const stock = Number(fila[indice] ?? 0)
      if (stock <= 0) agotados += 1
      else if (stock <= 5) bajo += 1
    }
    return { bajo, agotados }
  }, [data, tab])

  // La consulta formatea existencias y precios antes de mostrarlos.
  const datosConsulta = useMemo<TableData | null>(() => {
    if (tab !== 'consulta' || !data) return data
    const indiceUnidad = data.columns.indexOf('unidad_medida')
    return {
      ...data,
      rows: data.rows.map((fila) =>
        fila.map((valor, indice) =>
          formatearCelda(data.columns[indice] ?? '', valor, String(fila[indiceUnidad] ?? '')),
        ),
      ),
    }
  }, [data, tab])

  // Las vistas de inventario se refrescan 300 ms después de escribir.
  useEffect(() => {
    if (borrador.texto === filtros.texto) return
    const temporizador = window.setTimeout(() => setFiltros({ ...borrador }), 300)
    return () => window.clearTimeout(temporizador)
  }, [borrador, filtros.texto])

  // El sidebar/dashboard navegan con ?tab=... y ?stock=...; sincroniza también
  // si ya estábamos en la página, sin perder el resto de filtros capturados.
  useEffect(() => {
    setTab(tabDesdeUrl(searchParams.get('tab')))
    const stockUrl = stockDesdeUrl(searchParams.get('stock'))
    setFiltros((actual) => ({ ...actual, stock: stockUrl }))
    setBorrador((actual) => ({ ...actual, stock: stockUrl }))
  }, [searchParams])

  function cambiarTab(nueva: Tab) {
    if (nueva === tab) return
    const iniciales = filtrosIniciales()
    setTab(nueva)
    setFiltros(iniciales)
    setBorrador(iniciales)
    setMensaje('')
    const parametros = new URLSearchParams(searchParams)
    if (nueva === 'productos') parametros.delete('tab')
    else parametros.set('tab', nueva)
    setSearchParams(parametros, { replace: true })
  }

  function aplicarFiltros() {
    setFiltros({ ...borrador })
    // El botón "Actualizar" recarga siempre, aunque no cambiara
    // ningún filtro; useApi sólo refetcha cuando cambia la URL.
    reload()
  }

  async function exportarExcel() {
    setExportando(true)
    try {
      const respuesta = await client.get<Blob>(
        `/api/inventario/exportar-xlsx?vista=${tab}${consulta ? `&${consulta}` : ''}`,
        { responseType: 'blob' },
      )
      descargarBlob(
        new Blob([respuesta.data], {
          type: (respuesta.headers['content-type'] as string) || 'application/octet-stream',
        }),
        `inventario_${tab}_${fechaISO(new Date())}.xlsx`,
      )
    } finally {
      setExportando(false)
    }
  }

  function abrirModal() {
    setIdProducto('')
    setTipoAjuste('ENTRADA')
    setCantidad('')
    setNota('')
    setErrorAjuste('')
    setModalAbierto(true)
  }

  function cambiarProducto(valor: string) {
    setIdProducto(valor)
    setErrorAjuste('')
    const producto = productos.find((item) => item.id === Number(valor))
    if (producto?.esGranel && Number(cantidad || 0) < 50) setCantidad('50')
  }

  async function enviarAjuste(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault()
    setErrorAjuste('')
    if (!seleccionado || !infoTipo) {
      setErrorAjuste('Selecciona un producto y un tipo de ajuste.')
      return
    }
    const valor = Number(cantidad)
    if (!cantidad.trim() || !Number.isFinite(valor) || valor <= 0) {
      setErrorAjuste('La cantidad debe ser un número mayor a cero.')
      return
    }
    if (!Number.isInteger(valor)) {
      setErrorAjuste('La cantidad debe ser entera (piezas o gramos).')
      return
    }
    if (valor > 100000) {
      setErrorAjuste('La cantidad no puede superar 100000 (piezas o gramos).')
      return
    }
    if (requiereNota && !nota.trim()) {
      setErrorAjuste(`La nota o motivo es obligatorio para ${infoTipo.etiqueta}.`)
      return
    }

    const positivo = TIPOS_POSITIVOS.has(tipoAjuste)
    const stockFinal = seleccionado.stock + (positivo ? valor : -valor)
    if (stockFinal < 0) {
      setErrorAjuste(
        `No hay existencias suficientes: el stock actual de ${seleccionado.nombre} es ` +
          `${formatoCantidad(seleccionado.stock, unidad, esGranel)}.`,
      )
      return
    }
    if (positivo && valor > Math.max(seleccionado.stock * 3, 500)) {
      const confirmado = window.confirm(
        `Estás sumando ${formatoCantidad(valor, unidad, esGranel)} a ${seleccionado.nombre}.\n` +
          `Stock actual: ${formatoCantidad(seleccionado.stock, unidad, esGranel)}\n` +
          `Stock resultante: ${formatoCantidad(stockFinal, unidad, esGranel)}\n\n` +
          '¿La cantidad es correcta?',
      )
      if (!confirmado) return
    }
    if (!positivo) {
      const confirmado = window.confirm(
        `Confirma ${infoTipo.etiqueta} en ${seleccionado.nombre}:\n` +
          `Stock actual: ${formatoCantidad(seleccionado.stock, unidad, esGranel)}\n` +
          `Cantidad restada: ${formatoCantidad(valor, unidad, esGranel)}\n` +
          `Stock resultante: ${formatoCantidad(stockFinal, unidad, esGranel)}`,
      )
      if (!confirmado) return
    }

    setGuardando(true)
    try {
      const respuesta = await client.post<RespuestaAjuste>('/api/inventario/ajustes', {
        id_producto: seleccionado.id,
        tipo: tipoAjuste,
        cantidad: valor,
        nota: nota.trim() || null,
      })
      setMensaje(
        `Ajuste aplicado a ${seleccionado.nombre}: ` +
          `${formatoCantidad(seleccionado.stock, unidad, esGranel)} → ` +
          `${formatoCantidad(respuesta.data.stock_final, unidad, esGranel)}.`,
      )
      setModalAbierto(false)
      reload()
    } catch (err: unknown) {
      setErrorAjuste(errorMessage(err))
    } finally {
      setGuardando(false)
    }
  }

  return (
    <>
      <SectionCard
        titulo="Inventario"
        subtitulo="Consulta existencias, movimientos y ajustes"
        acciones={
          <div className="flex flex-wrap items-center gap-2">
            {puedeAbrirInventario(user, 'ajustes') && (
              <button type="button" className="btn btn-primary whitespace-nowrap" onClick={abrirModal}>
                <Plus className="h-4 w-4" /> Nuevo ajuste
              </button>
            )}
            {tienePermiso(user, 'puede_ver_stock') && (
              <button
                type="button"
                className="btn btn-ghost whitespace-nowrap"
                disabled={exportando}
                onClick={() => void exportarExcel()}
              >
                <FileSpreadsheet className="h-4 w-4" />{' '}
                {exportando ? 'Exportando…' : 'Exportar Excel'}
              </button>
            )}
            {data && (
              <button
                type="button"
                className="btn btn-ghost whitespace-nowrap"
                onClick={() => descargarCsv(data, `inventario_${tab}`)}
              >
                <Download className="h-4 w-4" /> Exportar CSV
              </button>
            )}
          </div>
        }
      >
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 pt-3 sm:px-5">
          {TABS.filter(({ clave }) => puedeAbrirInventario(user, clave)).map(({ clave, texto, icono: Icono }) => (
            <button
              key={clave}
              type="button"
              onClick={() => cambiarTab(clave)}
              className={`flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-semibold transition-colors ${
                tab === clave
                  ? 'border-brand-600 text-brand-600'
                  : 'border-transparent text-slate-500 hover:text-slate-800'
              }`}
            >
              <Icono className="h-4 w-4" /> {texto}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-4 py-3 sm:px-5">
          {tab !== 'ajustes' && (
            <label className="flex min-w-[180px] flex-1 flex-col gap-1">
              <span className="text-xs font-semibold text-slate-500">
                {tab === 'movimientos' ? 'Producto' : 'Buscar'}
              </span>
              <input
                type="search"
                className="input"
                placeholder={
                  tab === 'movimientos'
                    ? 'Buscar por nombre…'
                    : 'nombre / marca / código de barras'
                }
                value={borrador.texto}
                onChange={(evento) => setBorrador({ ...borrador, texto: evento.target.value })}
                onKeyDown={(evento) => {
                  if (evento.key === 'Enter') aplicarFiltros()
                }}
              />
            </label>
          )}

          {tab === 'productos' && (
            <label className="flex flex-col gap-1">
              <span className="text-xs font-semibold text-slate-500">Filtro</span>
              <select
                className="input"
                value={borrador.stock}
                onChange={(evento) => setBorrador({ ...borrador, stock: evento.target.value })}
              >
                <option value="ALL">Todos</option>
                <option value="LOW">Stock bajo (1-5)</option>
                <option value="OUT">Agotados (0)</option>
              </select>
            </label>
          )}

          {(tab === 'movimientos' || tab === 'ajustes') && (
            <>
              <label className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-slate-500">Desde</span>
                <input
                  type="date"
                  className="input"
                  value={borrador.desde}
                  onChange={(evento) => setBorrador({ ...borrador, desde: evento.target.value })}
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-slate-500">Hasta</span>
                <input
                  type="date"
                  className="input"
                  value={borrador.hasta}
                  onChange={(evento) => setBorrador({ ...borrador, hasta: evento.target.value })}
                />
              </label>
            </>
          )}

          {tab === 'movimientos' && (
            <>
              <label className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-slate-500">Tipo</span>
                <select
                  className="input"
                  value={borrador.tipo}
                  onChange={(evento) => setBorrador({ ...borrador, tipo: evento.target.value })}
                >
                  <option value="">Todos</option>
                  <option value="E">E – Entrada</option>
                  <option value="S">S – Salida</option>
                  <option value="A">A – Ajuste</option>
                </select>
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-xs font-semibold text-slate-500">Referencia</span>
                <select
                  className="input"
                  value={borrador.referencia}
                  onChange={(evento) => setBorrador({ ...borrador, referencia: evento.target.value })}
                >
                  <option value="">Todos</option>
                  <option value="VENTA">VENTA</option>
                  <option value="COMPRA">COMPRA</option>
                  <option value="AJUSTE">AJUSTE</option>
                </select>
              </label>
            </>
          )}

          <button type="button" className="btn btn-primary whitespace-nowrap" onClick={aplicarFiltros}>
            <RefreshCw className="h-4 w-4" /> Actualizar
          </button>
        </div>

        {tab === 'productos' && data && (
          <div className="flex flex-wrap items-center gap-2 px-4 pt-3 text-xs sm:px-5" aria-live="polite">
            <span className="pill whitespace-nowrap bg-amber-50 text-amber-700">
              <AlertCircle className="h-3.5 w-3.5 shrink-0" />
              {resumenStock.bajo.toLocaleString('es-MX')} con stock bajo (1-5)
            </span>
            <span className="pill whitespace-nowrap bg-rose-50 text-rose-700">
              <X className="h-3.5 w-3.5 shrink-0" />
              {resumenStock.agotados.toLocaleString('es-MX')} agotados
            </span>
          </div>
        )}

        {mensaje && (
          <div
            className="mx-4 mt-3 flex items-start gap-2 rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700 sm:mx-5"
            role="status"
          >
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
            <span className="flex-1">{mensaje}</span>
            <button
              type="button"
              className="rounded p-0.5 hover:bg-emerald-100"
              onClick={() => setMensaje('')}
              aria-label="Cerrar aviso"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        )}

        {loading ? (
          <LoadingState />
        ) : error ? (
          <ErrorState mensaje={error} onRetry={reload} />
        ) : data ? (
          tab === 'productos' ? (
            <TablaStock data={data} />
          ) : (
            <DataTable data={datosConsulta ?? data} pageSize={12} />
          )
        ) : null}
      </SectionCard>

      {modalAbierto && (
        <Modal
          titulo="Ajuste manual de inventario"
          onCerrar={() => {
            if (!guardando) setModalAbierto(false)
          }}
        >
          <form onSubmit={enviarAjuste} className="space-y-4 px-5 py-5" noValidate>
            {opciones.loading && <p className="text-xs text-slate-500">Cargando productos…</p>}
            {opciones.error && (
              <div
                className="flex items-start gap-2 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700"
                role="alert"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> {opciones.error}
              </div>
            )}

            <div>
              <label className="label" htmlFor="ajuste-producto">
                Producto <span className="text-rose-500">*</span>
              </label>
              <select
                id="ajuste-producto"
                className="input"
                value={idProducto}
                onChange={(evento) => cambiarProducto(evento.target.value)}
              >
                <option value="">Seleccione un producto…</option>
                {productos.map((producto) => (
                  <option key={producto.id} value={producto.id}>
                    {producto.nombre} ({producto.unidad || 'pieza'})
                  </option>
                ))}
              </select>
            </div>

            <div className="rounded-xl bg-slate-50 px-3 py-2 text-sm text-slate-700">
              Stock actual:{' '}
              <strong className="tabular-nums">
                {seleccionado
                  ? formatoCantidad(seleccionado.stock, unidad, esGranel)
                  : '—'}
              </strong>
            </div>

            <div>
              <label className="label" htmlFor="ajuste-tipo">
                Tipo de ajuste <span className="text-rose-500">*</span>
              </label>
              <select
                id="ajuste-tipo"
                className="input"
                value={tipoAjuste}
                onChange={(evento) => {
                  setTipoAjuste(evento.target.value)
                  setErrorAjuste('')
                }}
              >
                {TIPOS_AJUSTE.map((tipo) => (
                  <option key={tipo.valor} value={tipo.valor}>
                    {tipo.etiqueta}
                  </option>
                ))}
              </select>
              {infoTipo && (
                <p className={`mt-2 rounded-lg border-l-4 px-3 py-2 text-xs ${infoTipo.color}`}>
                  {infoTipo.descripcion}
                </p>
              )}
            </div>

            <div>
              <label className="label" htmlFor="ajuste-cantidad">
                Cantidad <span className="text-rose-500">*</span>
              </label>
              <div className="flex items-center gap-2">
                <input
                  id="ajuste-cantidad"
                  type="number"
                  className="input"
                  min={1}
                  step={esGranel ? 50 : 1}
                  placeholder={esGranel ? '50' : '1'}
                  value={cantidad}
                  onChange={(evento) => {
                    setCantidad(evento.target.value)
                    setErrorAjuste('')
                  }}
                />
                {esGranel && <span className="text-sm font-semibold text-slate-600">g</span>}
              </div>
              <p className="mt-1 text-xs text-slate-500">Stock resultante: {stockFinalVista}</p>
            </div>

            <div>
              <label className="label" htmlFor="ajuste-nota">
                Nota / motivo {requiereNota && <span className="text-rose-500">*</span>}
              </label>
              <input
                id="ajuste-nota"
                type="text"
                className="input"
                maxLength={255}
                placeholder="Ej: producto caducado, conteo físico, muestra para cliente…"
                value={nota}
                onChange={(evento) => {
                  setNota(evento.target.value)
                  setErrorAjuste('')
                }}
              />
            </div>

            {errorAjuste && (
              <div
                className="flex items-start gap-2 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700"
                role="alert"
              >
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> {errorAjuste}
              </div>
            )}

            <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-slate-100 pt-4">
              <button
                type="button"
                className="btn btn-ghost whitespace-nowrap"
                onClick={() => setModalAbierto(false)}
                disabled={guardando}
              >
                Cancelar
              </button>
              <button
                type="submit"
                className="btn btn-primary whitespace-nowrap"
                disabled={guardando || opciones.loading}
              >
                {guardando ? 'Aplicando…' : 'Aplicar ajuste'}
              </button>
            </footer>
          </form>
        </Modal>
      )}
    </>
  )
}

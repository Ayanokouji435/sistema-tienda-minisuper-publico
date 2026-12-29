import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Download, Pencil, Plus, Receipt, RefreshCcw, Search, Trash2, X } from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { tienePermiso } from '../components/layout/AppShell'
import { ReceiptPrint } from '../components/ReceiptPrint'
import { DataTable } from '../components/ui/DataTable'
import {
  ConfirmModal,
  FormModal,
  RecordPickerModal,
  type CampoForm,
  type OpcionCampo,
  type ValoresForm,
} from '../components/ui/FormModal'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { CellValue, TableData } from '../types'
import { descargarCsv } from '../utils/csv'

const ENTIDADES = [
  { valor: 'productos', texto: 'Productos' },
  { valor: 'categorias', texto: 'Categorías' },
  { valor: 'clientes', texto: 'Clientes' },
  { valor: 'proveedores', texto: 'Proveedores' },
  { valor: 'promociones', texto: 'Promociones' },
  { valor: 'empleados', texto: 'Empleados' },
]

const SINGULARES: Record<string, string> = {
  productos: 'producto',
  categorias: 'categoría',
  clientes: 'cliente',
  proveedores: 'proveedor',
  promociones: 'promoción',
  empleados: 'empleado',
}

// Espejo de backend/routers/catalogos_router.py: null = sólo DUENO.
const PERMISO_LECTURA: Record<string, string | null> = {
  productos: 'puede_ver_productos',
  categorias: 'puede_gestionar_categorias',
  clientes: null,
  proveedores: null,
  promociones: 'puede_gestionar_promociones',
  empleados: 'puede_gestionar_empleados',
}

const PERMISO_ESCRITURA: Record<string, string | null> = {
  productos: null,
  categorias: 'puede_gestionar_categorias',
  clientes: null,
  proveedores: null,
  promociones: 'puede_gestionar_promociones',
  empleados: 'puede_gestionar_empleados',
}

const PERMISOS: { nombre: string; etiqueta: string }[] = [
  { nombre: 'puede_ver_productos', etiqueta: 'Ver productos' },
  { nombre: 'puede_ver_stock', etiqueta: 'Ver stock' },
  { nombre: 'puede_ver_ventas', etiqueta: 'Ver ventas' },
  { nombre: 'puede_crear_ventas', etiqueta: 'Crear ventas' },
  { nombre: 'puede_crear_compras', etiqueta: 'Crear compras' },
  { nombre: 'puede_editar_inventario', etiqueta: 'Editar inventario' },
  { nombre: 'puede_gestionar_promociones', etiqueta: 'Gestionar promociones' },
  { nombre: 'puede_gestionar_empleados', etiqueta: 'Gestionar empleados' },
  { nombre: 'puede_gestionar_categorias', etiqueta: 'Gestionar categorías' },
  { nombre: 'puede_ajustar_inventario', etiqueta: 'Ajustar inventario' },
  { nombre: 'puede_exportar_reportes', etiqueta: 'Exportar reportes' },
]

// Las columnas que empiezan por "_" se ocultan. Estas otras columnas
// solo alimentan el formulario.
const COLUMNAS_OCULTAS: Record<string, string[]> = {
  categorias: ['id'],
  clientes: ['id'],
  proveedores: ['id'],
  promociones: ['id', 'aplica_todos', 'id_producto', 'cantidad_min'],
  empleados: ['id'],
  productos: [
    'id_categoria', 'stock_minimo', 'stock_maximo', 'ubicacion',
    'contenido_neto', 'costo_promedio', 'fecha_caducidad',
    'id_proveedor_principal',
  ],
  historial: [],
}

const ETIQUETAS: Record<string, string> = {
  folio: 'Folio',
  id: 'ID',
  id_producto: 'ID producto',
  nombre: 'Nombre',
  categoria: 'Categoría',
  unidad_medida: 'Unidad de medida',
  codigo_barras: 'Código de barras',
  marca: 'Marca',
  precio_compra: 'Precio compra',
  precio_venta: 'Precio venta',
  stock: 'Stock',
  stock_minimo: 'Stock mínimo',
  stock_maximo: 'Stock máximo',
  activo: 'Activo',
  activa: 'Activa',
  telefono: 'Teléfono',
  creado_en: 'Creado',
  actualizado_en: 'Actualizado',
  estatus: 'Estatus',
  tipo: 'Tipo',
  valor: 'Valor',
  fecha_inicio: 'Fecha inicio',
  fecha_fin: 'Fecha fin',
  fecha_caducidad: 'Caducidad',
  ubicacion: 'Ubicación',
  contenido_neto: 'Contenido neto',
  costo_promedio: 'Costo promedio',
  id_proveedor_principal: 'Proveedor principal',
  usuario: 'Usuario',
  rol: 'Rol',
  N: 'N',
  fecha: 'Fecha',
  hora: 'Hora',
  total: 'Total',
  metodo_pago: 'Método de pago',
  pago_recibido: 'Pago recibido',
  cambio: 'Cambio',
  empleado: 'Empleado',
}

const COLUMNAS_FECHA = new Set([
  'creado_en', 'actualizado_en', 'fecha_inicio', 'fecha_fin',
  'fecha_caducidad', 'fecha',
])

type ModoModal =
  | { tipo: 'crear'; clave: string }
  | { tipo: 'editar'; clave: string; id: number; fila: CellValue[] }

type AccionPicker = 'editar' | 'eliminar' | 'historial' | 'reactivar'

type FilaVisible = CellValue[] & { _filaCompleta?: CellValue[] }

function etiquetaColumna(columna: string): string {
  const permiso = PERMISOS.find((item) => item.nombre === columna)
  if (permiso) return permiso.etiqueta
  return ETIQUETAS[columna] ?? columna.replace(/_/g, ' ').replace(/^./, (letra) => letra.toUpperCase())
}

/** Fechas ISO -> dd/MM/yyyy [HH:mm]. */
function formatearCelda(columna: string, valor: CellValue): CellValue {
  const booleano = typeof valor === 'boolean' || typeof valor === 'number'
  if (columna.startsWith('puede_') && booleano) {
    return esVerdadero(valor) ? '✅' : '❌'
  }
  if ((columna === 'activo' || columna === 'activa') && booleano) {
    return esVerdadero(valor) ? 'Activo' : 'Desactivado'
  }
  if (typeof valor !== 'string' || !COLUMNAS_FECHA.has(columna)) return valor
  const coincidencia = /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?/.exec(valor.trim())
  if (!coincidencia) return valor
  const base = `${coincidencia[3]}/${coincidencia[2]}/${coincidencia[1]}`
  return coincidencia[4] ? `${base} ${coincidencia[4]}` : base
}

/** Prepara la tabla: oculta columnas internas, bonita encabezados y guarda la fila completa. */
function prepararTabla(datos: TableData, entidad: string): TableData {
  const ocultas = COLUMNAS_OCULTAS[entidad] ?? []
  const visibles = datos.columns
    .map((columna, indice) => ({ columna, indice }))
    .filter(({ columna }) => !columna.startsWith('_') && !ocultas.includes(columna))
  const filas = datos.rows.map((fila) => {
    const visible = visibles.map(({ columna, indice }) =>
      formatearCelda(columna, fila[indice]),
    ) as FilaVisible
    visible._filaCompleta = fila
    return visible
  })
  return {
    columns: visibles.map(({ columna }) => etiquetaColumna(columna)),
    rows: filas,
    total: datos.total,
  }
}

function fechaLegacy(diasDesdeHoy = 0): string {
  const fecha = new Date()
  fecha.setDate(fecha.getDate() + diasDesdeHoy)
  const dia = String(fecha.getDate()).padStart(2, '0')
  const mes = String(fecha.getMonth() + 1).padStart(2, '0')
  return `${dia}/${mes}/${fecha.getFullYear()}`
}

function camposParaEntidad(
  entidad: string,
  esCrear: boolean,
  opcionesCategoria: OpcionCampo[],
  opcionesProducto: OpcionCampo[],
  opcionesProveedor: OpcionCampo[],
): CampoForm[] {
  switch (entidad) {
    case 'categorias':
      return [
        { nombre: 'nombre', etiqueta: 'Nombre', tipo: 'texto', requerido: true, anchoCompleto: true, placeholder: 'Ej. Bebidas' },
      ]
    case 'clientes':
    case 'proveedores':
      return [
        { nombre: 'nombre', etiqueta: 'Nombre', tipo: 'texto', requerido: esCrear, anchoCompleto: true, readOnly: !esCrear },
        { nombre: 'telefono', etiqueta: 'Teléfono', tipo: 'texto', placeholder: 'Solo números (10 dígitos)' },
      ]
    case 'productos':
      return [
        { nombre: 'nombre', etiqueta: 'Nombre', tipo: 'texto', requerido: true, anchoCompleto: true },
        { nombre: 'codigo_barras', etiqueta: 'Código de barras', tipo: 'texto' },
        { nombre: 'marca', etiqueta: 'Marca', tipo: 'texto' },
        { nombre: 'id_categoria', etiqueta: 'Categoría', tipo: 'select', requerido: true, opciones: opcionesCategoria },
        {
          nombre: 'unidad_medida',
          etiqueta: 'Unidad de medida',
          tipo: 'select',
          opciones: [
            { valor: 'pieza', texto: 'Pieza' },
            { valor: 'granel', texto: 'Granel' },
          ],
        },
        { nombre: 'precio_compra', etiqueta: 'Precio de compra', tipo: 'numero', paso: '0.01', placeholder: '0.00' },
        { nombre: 'precio_venta', etiqueta: 'Precio de venta', tipo: 'numero', paso: '0.01', placeholder: '0.00' },
        { nombre: 'stock', etiqueta: 'Stock', tipo: 'numero', paso: '1', placeholder: '0' },
        { nombre: 'stock_minimo', etiqueta: 'Stock mínimo', tipo: 'numero', paso: '1', placeholder: '0' },
        { nombre: 'stock_maximo', etiqueta: 'Stock máximo', tipo: 'numero', paso: '1', placeholder: '0' },
        { nombre: 'ubicacion', etiqueta: 'Ubicación', tipo: 'texto' },
        { nombre: 'contenido_neto', etiqueta: 'Contenido neto', tipo: 'texto' },
        { nombre: 'costo_promedio', etiqueta: 'Costo promedio', tipo: 'numero', paso: '0.01', placeholder: '0.00' },
        { nombre: 'fecha_caducidad', etiqueta: 'Caducidad', tipo: 'fecha' },
        { nombre: 'id_proveedor_principal', etiqueta: 'Proveedor principal', tipo: 'select', opciones: opcionesProveedor },
        { nombre: 'activo', etiqueta: 'Activo', tipo: 'checkbox' },
      ]
    case 'promociones':
      return [
        { nombre: 'nombre', etiqueta: 'Nombre', tipo: 'texto', requerido: esCrear, anchoCompleto: true, readOnly: !esCrear },
        {
          nombre: 'tipo',
          etiqueta: 'Tipo',
          tipo: 'select',
          requerido: true,
          opciones: [
            { valor: 'PORCENTAJE', texto: 'Porcentaje' },
            { valor: 'FIJO', texto: 'Monto fijo' },
          ],
        },
        { nombre: 'valor', etiqueta: 'Valor', tipo: 'numero', requerido: true, paso: '0.01', placeholder: '0.00' },
        { nombre: 'fecha_inicio', etiqueta: 'Fecha de inicio', tipo: 'fecha' },
        { nombre: 'fecha_fin', etiqueta: 'Fecha de fin', tipo: 'fecha' },
        { nombre: 'activa', etiqueta: 'Promoción activa', tipo: 'checkbox', anchoCompleto: true },
        {
          nombre: 'aplica_todos',
          etiqueta: 'Aplicar a todos los productos',
          tipo: 'checkbox',
          anchoCompleto: true,
        },
        {
          nombre: 'id_producto',
          etiqueta: 'Producto (si no aplica a todos)',
          tipo: 'select',
          opciones: opcionesProducto,
        },
        {
          nombre: 'cantidad_min',
          etiqueta: 'Cantidad mínima',
          tipo: 'numero',
          requerido: true,
          paso: '1',
          placeholder: '1',
        },
      ]
    case 'empleados':
      return [
        { nombre: 'nombre', etiqueta: 'Nombre', tipo: 'texto', requerido: esCrear, anchoCompleto: true, readOnly: !esCrear },
        { nombre: 'usuario', etiqueta: 'Usuario', tipo: 'texto', requerido: true },
        {
          nombre: 'password',
          etiqueta: 'Contraseña',
          tipo: 'password',
          requerido: esCrear,
          placeholder: esCrear ? 'Mínimo 8 caracteres, con letras y números' : 'Deja vacío para conservar',
        },
        {
          nombre: 'rol',
          etiqueta: 'Rol',
          tipo: 'select',
          requerido: true,
          opciones: [
            { valor: 'SUPERVISOR', texto: 'Supervisor' },
            { valor: 'CAJERO', texto: 'Cajero' },
            { valor: 'BODEGUERO', texto: 'Bodeguero' },
            { valor: 'PROMOTOR', texto: 'Promotor' },
          ],
        },
        ...PERMISOS.map((permiso) => ({
          nombre: permiso.nombre,
          etiqueta: permiso.etiqueta,
          tipo: 'checkbox' as const,
        })),
      ]
    default:
      return []
  }
}

function esVerdadero(valor: CellValue): boolean {
  if (typeof valor === 'boolean') return valor
  if (typeof valor === 'number') return valor !== 0
  if (typeof valor === 'string') return ['1', 'true', 'sí', 'si'].includes(valor.trim().toLowerCase())
  return false
}

interface ModalProps {
  titulo: ReactNode
  onCerrar: () => void
  children: ReactNode
  ancho?: string
}

function Modal({ titulo, onCerrar, children, ancho = 'max-w-4xl' }: ModalProps) {
  useEffect(() => {
    const alPresionar = (evento: KeyboardEvent) => {
      if (evento.key === 'Escape') onCerrar()
    }
    window.addEventListener('keydown', alPresionar)
    return () => window.removeEventListener('keydown', alPresionar)
  }, [onCerrar])

  return (
    <div
      className="fixed inset-0 z-50 grid place-items-center bg-ink-900/50 p-4"
      onClick={onCerrar}
    >
      <div
        className={`card flex max-h-[90vh] w-full ${ancho} flex-col overflow-hidden`}
        role="dialog"
        aria-modal="true"
        aria-label={typeof titulo === 'string' ? titulo : 'Detalle'}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <h2 className="flex items-center gap-2 text-sm font-bold text-ink-900">{titulo}</h2>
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

/** Historial de ventas de un cliente, con acceso al ticket de cada venta. */
function HistorialClienteModal({
  idCliente,
  nombreCliente,
  onCerrar,
}: {
  idCliente: number
  nombreCliente: string
  onCerrar: () => void
}) {
  const historial = useApi<TableData>(`/api/clientes/${idCliente}/historial`)
  const [idVenta, setIdVenta] = useState<number | null>(null)
  const [ticketAbierto, setTicketAbierto] = useState(false)

  const datosTabla = useMemo(
    () => (historial.data ? prepararTabla(historial.data, 'historial') : null),
    [historial.data],
  )

  return (
    <Modal
      titulo={`Historial de ventas — ${nombreCliente}`}
      onCerrar={ticketAbierto ? () => setTicketAbierto(false) : onCerrar}
    >
      {historial.loading ? (
        <LoadingState mensaje="Cargando historial…" />
      ) : historial.error ? (
        <ErrorState mensaje={historial.error} onRetry={historial.reload} />
      ) : datosTabla && historial.data ? (
        <>
          <DataTable
            data={datosTabla}
            pageSize={10}
            emptyMessage={`${nombreCliente} no tiene ventas registradas.`}
            onRowClick={(fila) => {
              const completa = (fila as FilaVisible)._filaCompleta ?? fila
              const indice = historial.data!.columns.indexOf('_id_venta_real')
              const id = Number(indice >= 0 ? completa[indice] : completa[1])
              setIdVenta(Number.isFinite(id) && id > 0 ? id : null)
            }}
          />
          {/* Acción configurable: "Ver ticket". */}
          <div className="flex justify-end border-t border-slate-100 px-5 py-3">
            <button
              type="button"
              className="btn btn-ghost whitespace-nowrap"
              disabled={idVenta === null}
              onClick={() => setTicketAbierto(true)}
            >
              <Receipt className="h-4 w-4" /> Ver ticket
            </button>
          </div>
        </>
      ) : null}

      {ticketAbierto && idVenta !== null && (
        <Modal
          titulo={`Ticket de ${nombreCliente} — venta #${idVenta}`}
          onCerrar={() => setTicketAbierto(false)}
          ancho="max-w-lg"
        >
          <div className="p-4">
            <ReceiptPrint idVenta={idVenta} />
          </div>
        </Modal>
      )}
    </Modal>
  )
}

interface AccionTabla {
  texto: string
  deshabilitado?: boolean
  alEjecutar: () => void
}

export function CatalogosPage() {
  const { user, logout } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const entidadValida = (valor: string | null): valor is string =>
    valor !== null && ENTIDADES.some((opcion) => opcion.valor === valor)

  const esDueno = String(user?.rol ?? '').toUpperCase() === 'DUENO'
  const puedeEntidad = (nombre: string, escritura = false): boolean => {
    if (esDueno) return true
    const permiso = (escritura ? PERMISO_ESCRITURA : PERMISO_LECTURA)[nombre]
    return Boolean(permiso) && tienePermiso(user, permiso as string)
  }
  const entidadesVisibles = useMemo(
    () => ENTIDADES.filter((opcion) => puedeEntidad(opcion.valor)),
    [user],
  )
  const [entidad, setEntidad] = useState<string>(() => {
    const tab = searchParams.get('tab')
    if (entidadValida(tab) && puedeEntidad(tab)) return tab
    return entidadesVisibles[0]?.valor ?? 'productos'
  })
  const [inactivos, setInactivos] = useState(false)
  const [busquedaNombre, setBusquedaNombre] = useState('')
  const [seleccion, setSeleccion] = useState<CellValue[] | null>(null)
  const [mensaje, setMensaje] = useState('')
  const [error, setError] = useState('')
  const [modal, setModal] = useState<ModoModal | null>(null)
  const [confirmarId, setConfirmarId] = useState<number | null>(null)
  const [confirmarReactivarId, setConfirmarReactivarId] = useState<number | null>(null)
  const [historialCliente, setHistorialCliente] = useState<{ id: number; nombre: string } | null>(null)
  const [picker, setPicker] = useState<AccionPicker | null>(null)

  // Los enlaces del sidebar (y las rutas dedicadas) navegan con ?tab=.
  useEffect(() => {
    const tab = searchParams.get('tab')
    if (!entidadValida(tab) || !puedeEntidad(tab) || tab === entidad) return
    setEntidad(tab)
    setInactivos(false)
    setSeleccion(null)
    setBusquedaNombre('')
    setMensaje('')
    setError('')
    setModal(null)
    setConfirmarId(null)
    setConfirmarReactivarId(null)
    setHistorialCliente(null)
    setPicker(null)
  }, [searchParams, entidad])

  const { data, loading, error: errorApi, reload } = useApi<TableData>(
    `/api/catalogos/${entidad}?inactivos=${inactivos}`,
  )
  const { data: categoriasData } = useApi<TableData>(
    entidad === 'productos' && esDueno ? '/api/catalogos/categorias' : null,
  )
  const { data: productosData } = useApi<TableData>(
    entidad === 'promociones' && puedeEntidad('promociones', true) ? '/api/catalogos/productos' : null,
  )
  const { data: proveedoresData } = useApi<TableData>(
    entidad === 'productos' && esDueno ? '/api/catalogos/proveedores' : null,
  )
  const { data: datosPicker } = useApi<TableData>(
    picker ? `/api/catalogos/${entidad}?inactivos=${picker === 'reactivar'}` : null,
  )

  const opcionesCategoria = useMemo<OpcionCampo[]>(() => {
    if (!categoriasData) return []
    const indiceId = categoriasData.columns.indexOf('id')
    const indiceNombre = categoriasData.columns.indexOf('nombre')
    return categoriasData.rows
      .map((fila) => ({
        valor: Number(indiceId >= 0 ? fila[indiceId] : fila[0]),
        texto: String(indiceNombre >= 0 ? fila[indiceNombre] : fila[1] ?? ''),
      }))
      .filter((opcion) => Number.isFinite(opcion.valor) && opcion.valor > 0 && opcion.texto.trim() !== '')
  }, [categoriasData])

  const opcionesProducto = useMemo<OpcionCampo[]>(() => {
    if (!productosData) return []
    const indiceId = productosData.columns.indexOf('id')
    const indiceNombre = productosData.columns.indexOf('nombre')
    return productosData.rows
      .map((fila) => ({
        valor: Number(indiceId >= 0 ? fila[indiceId] : fila[0]),
        texto: String(indiceNombre >= 0 ? fila[indiceNombre] : fila[1] ?? ''),
      }))
      .filter((opcion) => Number.isFinite(opcion.valor) && opcion.valor > 0 && opcion.texto.trim() !== '')
  }, [productosData])

  const opcionesProveedor = useMemo<OpcionCampo[]>(() => {
    if (!proveedoresData) return []
    const indiceId = proveedoresData.columns.indexOf('id')
    const indiceNombre = proveedoresData.columns.indexOf('nombre')
    return proveedoresData.rows
      .map((fila) => ({
        valor: Number(indiceId >= 0 ? fila[indiceId] : fila[0]),
        texto: String(indiceNombre >= 0 ? fila[indiceNombre] : fila[1] ?? ''),
      }))
      .filter((opcion) => Number.isFinite(opcion.valor) && opcion.valor > 0 && opcion.texto.trim() !== '')
  }, [proveedoresData])

  const idCategoriaPorNombre = useMemo(
    () => new Map(opcionesCategoria.map((opcion) => [opcion.texto.trim().toLowerCase(), opcion.valor])),
    [opcionesCategoria],
  )

  const cambiaClaveDueno = entidad === 'empleados' && esDueno && modal?.tipo === 'editar' && modal.id === user?.id_empleado
  const campos = useMemo<CampoForm[]>(() => {
    if (cambiaClaveDueno) {
      return [
        { nombre: 'password_actual', etiqueta: 'Contraseña actual', tipo: 'password', requerido: true },
        { nombre: 'password_nueva', etiqueta: 'Nueva contraseña', tipo: 'password', requerido: true },
        { nombre: 'confirmar', etiqueta: 'Confirmar contraseña', tipo: 'password', requerido: true },
      ]
    }
    const campos = camposParaEntidad(entidad, modal?.tipo === 'crear', opcionesCategoria, opcionesProducto, opcionesProveedor)
    if (entidad !== 'empleados' || esDueno) return campos
    return campos
      .filter(({ nombre }) => !nombre.startsWith('puede_') || (nombre !== 'puede_gestionar_empleados' && tienePermiso(user, nombre)))
      .map((campo) => campo.nombre === 'rol' && user?.rol !== 'SUPERVISOR'
        ? { ...campo, opciones: campo.opciones?.filter(({ valor }) => valor !== 'SUPERVISOR') }
        : campo)
  }, [entidad, modal?.tipo, opcionesCategoria, opcionesProducto, opcionesProveedor, cambiaClaveDueno, esDueno, user])

  const valoresIniciales = useMemo<ValoresForm>(() => {
    const base: ValoresForm = {}
    for (const campo of campos) base[campo.nombre] = campo.tipo === 'checkbox' ? false : ''
    if (modal?.tipo === 'crear') {
      // Valores por defecto al crear.
      if (entidad === 'productos') {
        Object.assign(base, {
          unidad_medida: 'pieza',
          precio_compra: 0,
          precio_venta: 0,
          stock: 0,
          stock_minimo: 0,
          costo_promedio: 0,
          fecha_caducidad: fechaLegacy(),
          activo: true,
        })
      }
      if (entidad === 'promociones') {
        Object.assign(base, {
          tipo: 'PORCENTAJE',
          valor: 1,
          fecha_inicio: fechaLegacy(),
          fecha_fin: fechaLegacy(7),
          activa: false,
          aplica_todos: false,
          cantidad_min: 1,
        })
      }
      if (entidad === 'empleados') base.rol = 'CAJERO'
    }
    if (modal?.tipo !== 'editar' || !data || cambiaClaveDueno) return base

    const registro: Record<string, CellValue> = {}
    data.columns.forEach((columna, indice) => {
      registro[columna] = modal.fila[indice]
    })

    for (const campo of campos) {
      if (campo.nombre === 'password') continue
      if (campo.nombre === 'id_categoria' && registro[campo.nombre] === undefined) {
        base[campo.nombre] = idCategoriaPorNombre.get(String(registro.categoria ?? '').trim().toLowerCase()) ?? ''
        continue
      }
      const valor = registro[campo.nombre]
      if (campo.tipo === 'checkbox') {
        base[campo.nombre] = esVerdadero(valor)
      } else if (campo.tipo === 'fecha' && typeof valor === 'string') {
        base[campo.nombre] = valor.slice(0, 10)
      } else {
        base[campo.nombre] = valor === null || valor === undefined ? '' : String(valor)
      }
      if (campo.nombre === 'cantidad_min' && base[campo.nombre] === '') base[campo.nombre] = 1
    }
    return base
  }, [campos, data, modal, idCategoriaPorNombre, entidad, cambiaClaveDueno])

  const idDeFila = (fila: CellValue[] | null, datos: TableData | null = data): number | null => {
    if (!fila || !datos) return null
    const indice = datos.columns.indexOf('id')
    const id = Number(indice >= 0 ? fila[indice] : fila[0])
    return Number.isFinite(id) && id > 0 ? id : null
  }

  const idSeleccion = idDeFila(seleccion)

  const indiceNombre = data?.columns.indexOf('nombre') ?? -1
  const dataFiltrada = useMemo<TableData | null>(() => {
    if (!data) return null
    const busqueda = busquedaNombre.trim().toLowerCase()
    if (!busqueda || indiceNombre < 0) return data
    const filas = data.rows.filter((fila) =>
      String(fila[indiceNombre] ?? '').toLowerCase().includes(busqueda),
    )
    return { ...data, rows: filas, total: filas.length }
  }, [data, busquedaNombre, indiceNombre])

  const datosTabla = useMemo(
    () => (dataFiltrada ? prepararTabla(dataFiltrada, entidad) : null),
    [dataFiltrada, entidad],
  )

  const limpiarEstados = () => {
    setSeleccion(null)
    setBusquedaNombre('')
    setMensaje('')
    setError('')
    setModal(null)
    setConfirmarId(null)
    setConfirmarReactivarId(null)
    setHistorialCliente(null)
    setPicker(null)
  }

  const cambiarEntidad = (valor: string) => {
    if (!puedeEntidad(valor)) return
    setEntidad(valor)
    limpiarEstados()
    setInactivos(false)
    setSearchParams({ tab: valor })
  }

  const reactivarConfirmado = async () => {
    const id = confirmarReactivarId
    if (id === null) return
    setError('')
    setMensaje('')
    try {
      await client.post(`/api/catalogos/${entidad}/reactivar`, { id })
      setMensaje(`Registro #${id} reactivado correctamente.`)
      setSeleccion(null)
      setConfirmarReactivarId(null)
      reload()
    } catch (err: unknown) {
      setError(errorMessage(err))
    }
  }

  const abrirNuevo = () => {
    if (!puedeEntidad(entidad, true)) return
    setError('')
    setMensaje('')
    setModal({ tipo: 'crear', clave: `nuevo-${entidad}` })
  }

  const abrirEditarDesde = (fila: CellValue[]) => {
    if (!puedeEntidad(entidad, true)) return
    const id = idDeFila(fila)
    if (id === null) return
    setSeleccion(fila)
    setPicker(null)
    setError('')
    setMensaje('')
    setModal({ tipo: 'editar', clave: `${entidad}-${id}`, id, fila })
  }

  const abrirHistorialDesde = (fila: CellValue[]) => {
    if (entidad !== 'clientes' || !data) return
    const id = idDeFila(fila)
    if (id === null) return
    const indice = data.columns.indexOf('nombre')
    const nombre = indice >= 0 ? String(fila[indice] ?? '').trim() : ''
    setSeleccion(fila)
    setPicker(null)
    setHistorialCliente({ id, nombre: nombre || `Cliente #${id}` })
  }

  const aceptarPicker = (fila: CellValue[]) => {
    const id = idDeFila(fila)
    if (id === null) return
    if (entidad === 'empleados' && data) {
      const esTitular = fila[data.columns.indexOf('rol')] === 'DUENO'
      const propio = id === user?.id_empleado
      if ((esTitular || propio) && !(propio && esDueno && picker === 'editar')) {
        setPicker(null)
        setError('Esta cuenta está protegida.')
        return
      }
    }
    switch (picker) {
      case 'editar':
        abrirEditarDesde(fila)
        break
      case 'eliminar':
        setSeleccion(fila)
        setConfirmarId(id)
        setPicker(null)
        break
      case 'historial':
        abrirHistorialDesde(fila)
        break
      case 'reactivar':
        setSeleccion(fila)
        setConfirmarReactivarId(id)
        setPicker(null)
        break
      default:
        break
    }
  }

  const guardar = async (valores: ValoresForm) => {
    if (!modal) return
    setError('')
    setMensaje('')
    if (cambiaClaveDueno) {
      await client.post('/api/auth/password-reset', { usuario: user?.usuario, ...valores })
      await logout()
      return
    }
    if (entidad === 'empleados') {
      const pwd = String(valores.password ?? '')
      const usuario = String(valores.usuario ?? '').trim()
      if (pwd) {
        if (pwd.length < 8) {
          setError('La contraseña debe tener al menos 8 caracteres.')
          return
        }
        if (!/[A-Za-z]/.test(pwd) || !/\d/.test(pwd)) {
          setError('La contraseña debe combinar letras y números.')
          return
        }
        if (usuario && pwd.trim().toLowerCase() === usuario.toLowerCase()) {
          setError('La contraseña no puede ser igual al usuario.')
          return
        }
      }
    }
    if (modal.tipo === 'crear') {
      await client.post(`/api/catalogos/${entidad}`, valores)
      setMensaje('Registro creado correctamente.')
    } else {
      await client.patch(`/api/catalogos/${entidad}/${modal.id}`, valores)
      setMensaje(`Registro #${modal.id} actualizado correctamente.`)
    }
    setSeleccion(null)
    reload()
  }

  const eliminar = async () => {
    if (confirmarId === null) return
    setError('')
    setMensaje('')
    await client.delete(`/api/catalogos/${entidad}/${confirmarId}`)
    setMensaje(`Registro #${confirmarId} eliminado correctamente.`)
    setSeleccion(null)
    reload()
  }

  // TableView.configure_action: botón contextual según el estado de la tabla.
  const accion = useMemo<AccionTabla | null>(() => {
    if (!inactivos || !puedeEntidad(entidad, true)) return null
    return {
      texto: 'Reactivar seleccionado',
      deshabilitado: idSeleccion === null,
      alEjecutar: () => {
        if (idSeleccion !== null) setConfirmarReactivarId(idSeleccion)
      },
    }
  }, [inactivos, entidad, user, idSeleccion])

  const pickerDatos = datosPicker ?? data
  const pickerTitulo = `Seleccionar ${SINGULARES[entidad] ?? 'registro'}`
  const hayFilas = Boolean(data && data.rows.length > 0)

  return (
    <SectionCard
      titulo="Catálogos"
      subtitulo="Administra la información base de la tienda"
      acciones={
        <div className="flex flex-wrap items-center gap-2">
          {datosTabla && (
            <button type="button" className="btn btn-ghost whitespace-nowrap" onClick={() => descargarCsv(datosTabla, `catalogo_${entidad}`)}>
              <Download className="h-4 w-4" /> Exportar CSV
            </button>
          )}
          {puedeEntidad(entidad, true) && (
            <button type="button" className="btn btn-primary whitespace-nowrap" onClick={abrirNuevo}>
              <Plus className="h-4 w-4" /> Nuevo
            </button>
          )}
        </div>
      }
    >
      <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-5 py-4">
        <div className="min-w-[200px] flex-1">
          <label className="label" htmlFor="entidad">Catálogo</label>
          <select id="entidad" className="input" value={entidad} onChange={(event) => cambiarEntidad(event.target.value)}>
            {entidadesVisibles.map((opcion) => <option key={opcion.valor} value={opcion.valor}>{opcion.texto}</option>)}
          </select>
        </div>
        <div className="min-w-[180px]">
          <label className="label" htmlFor="buscar-nombre">Buscar por nombre</label>
          <div className="relative">
            <Search className="pointer-events-none input-icono absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              id="buscar-nombre"
              type="search"
              className="input input--icono pl-9"
              placeholder="Escribe un nombre"
              value={busquedaNombre}
              onChange={(event) => setBusquedaNombre(event.target.value)}
            />
          </div>
        </div>
        <label className="flex cursor-pointer items-center gap-2 pb-2 text-sm text-slate-600">
          <input
            type="checkbox"
            className="h-4 w-4 accent-indigo-600"
            checked={inactivos}
            onChange={(event) => { setInactivos(event.target.checked); limpiarEstados() }}
          />
          Mostrar inactivos
        </label>
        <div className="flex flex-wrap items-center gap-2">
          {accion && (
            <button type="button" className="btn btn-primary whitespace-nowrap" disabled={accion.deshabilitado} onClick={accion.alEjecutar}>
              <RefreshCcw className="h-4 w-4" /> {accion.texto}
            </button>
          )}
          {/* Menú para reactivar productos, clientes, etc. */}
          {inactivos && puedeEntidad(entidad, true) && picker === null && (
            <button type="button" className="btn btn-ghost whitespace-nowrap" disabled={!hayFilas} onClick={() => setPicker('reactivar')}>
              <RefreshCcw className="h-4 w-4" /> Reactivar…
            </button>
          )}
          {esDueno && entidad === 'clientes' && (
            <button type="button" className="btn btn-ghost whitespace-nowrap" disabled={!hayFilas} onClick={() => setPicker('historial')}>
              <Receipt className="h-4 w-4" /> Historial
            </button>
          )}
          {puedeEntidad(entidad, true) && (
            <>
              <button type="button" className="btn btn-ghost whitespace-nowrap" disabled={!hayFilas} onClick={() => setPicker('editar')}>
                <Pencil className="h-4 w-4" /> Editar
              </button>
              <button type="button" className="btn btn-ghost whitespace-nowrap" disabled={!hayFilas} onClick={() => setPicker('eliminar')}>
                <Trash2 className="h-4 w-4" /> Eliminar
              </button>
            </>
          )}
        </div>
      </div>

      {mensaje && <p className="mx-5 mt-3 rounded-xl bg-emerald-50 px-3 py-2 text-sm text-emerald-700">{mensaje}</p>}
      {error && <p className="mx-5 mt-3 rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</p>}

      {loading ? <LoadingState /> : errorApi ? <ErrorState mensaje={errorApi} onRetry={reload} /> : datosTabla ? (
        <DataTable
          data={datosTabla}
          pageSize={12}
          onRowClick={(fila) => setSeleccion((fila as FilaVisible)._filaCompleta ?? fila)}
        />
      ) : null}

      {modal && (
        <FormModal
          key={modal.clave}
          titulo={cambiaClaveDueno ? 'Cambiar mi contraseña' : modal.tipo === 'crear' ? `Nuevo registro de ${ENTIDADES.find((opcion) => opcion.valor === entidad)?.texto.toLowerCase() ?? entidad}` : `Editar registro #${modal.id}`}
          descripcion={cambiaClaveDueno ? 'Vuelve a iniciar sesión después del cambio.' : modal.tipo === 'crear' ? 'Completa los datos y guarda para dar de alta el registro.' : 'Modifica los campos necesarios y guarda los cambios.'}
          campos={campos}
          valoresIniciales={valoresIniciales}
          textoGuardar={modal.tipo === 'crear' ? 'Crear' : 'Guardar cambios'}
          onGuardar={guardar}
          onCerrar={() => setModal(null)}
        />
      )}

      {confirmarId !== null && (
        <ConfirmModal
          titulo="Eliminar registro"
          mensaje={`¿Estás seguro de eliminar el registro #${confirmarId}? Esta acción no se puede deshacer.`}
          onConfirmar={eliminar}
          onCerrar={() => setConfirmarId(null)}
        />
      )}

      {confirmarReactivarId !== null && (
        <ConfirmModal
          titulo="Confirmar reactivación"
          mensaje={`¿Seguro que deseas reactivar este ${SINGULARES[entidad] ?? 'registro'}?`}
          textoConfirmar="Reactivar"
          onConfirmar={reactivarConfirmado}
          onCerrar={() => setConfirmarReactivarId(null)}
        />
      )}

      {picker && (
        <RecordPickerModal
          titulo={pickerTitulo}
          columnas={pickerDatos?.columns ?? []}
          filas={pickerDatos?.rows ?? []}
          onSeleccionar={aceptarPicker}
          onCerrar={() => setPicker(null)}
        />
      )}

      {historialCliente && (
        <HistorialClienteModal
          idCliente={historialCliente.id}
          nombreCliente={historialCliente.nombre}
          onCerrar={() => setHistorialCliente(null)}
        />
      )}
    </SectionCard>
  )
}

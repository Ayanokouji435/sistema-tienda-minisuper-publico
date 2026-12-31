import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  AlertTriangle,
  BarChart3,
  CalendarDays,
  Clock3,
  ClipboardList,
  CreditCard,
  DatabaseBackup,
  LayoutDashboard,
  LogOut,
  Menu,
  Package,
  Paintbrush,
  ShoppingCart,
  Receipt,
  RefreshCcw,
  SlidersHorizontal,
  Tags,
  Truck,
  Users,
  Wallet,
  X,
  type LucideIcon,
} from 'lucide-react'
import { useApi } from '../../api/useApi'
import { useAuth } from '../../auth/AuthContext'
import { inactividadExpirada, marcarActividad } from '../../auth/actividad'
import type { AuthUser } from '../../types'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Actualizacion } from '../Actualizacion'
import { ThemeToggle } from '../ui/ThemeToggle'
import { rutaLogo, useIdentidad } from '../../Identidad'

interface NavItem {
  to: string
  label: string
  icon: LucideIcon
  adminOnly?: boolean
  /** Se muestra si el usuario tiene AL MENOS UNO de estos permisos. */
  permisos?: string[]
  /** Pestaña de la página que debe quedar resaltada al seguir el enlace. */
  tab?: string
}

const NAV: { titulo: string; items: NavItem[] }[] = [
  {
    titulo: 'General',
    items: [
      { to: '/', label: 'Panel principal', icon: LayoutDashboard },
      { to: '/reportes', label: 'Reportes', icon: BarChart3, adminOnly: true },
      { to: '/finanzas', label: 'Finanzas', icon: Wallet, adminOnly: true },
      { to: '/sucursales', label: 'Sucursales', icon: Truck, adminOnly: true },
      { to: '/corte', label: 'Corte de caja', icon: Wallet, adminOnly: true },
    ],
  },
  {
    titulo: 'Operación',
    items: [
      { to: '/ventas', label: 'Ventas', icon: ShoppingCart, permisos: ['puede_crear_ventas', 'puede_ver_ventas'] },
      { to: '/servicios', label: 'Servicios y CFDI', icon: Receipt, permisos: ['puede_crear_ventas'] },
      { to: '/reservas', label: 'Apartados y envases', icon: Package, permisos: ['puede_crear_ventas'] },
      { to: '/control', label: 'Asistencia y control', icon: ClipboardList },
      { to: '/turnos', label: 'Turnos de caja', icon: Clock3, permisos: ['puede_crear_ventas'] },
      { to: '/compras', label: 'Compras', icon: Truck, permisos: ['puede_crear_compras'] },
      { to: '/inventario?tab=productos', label: 'Inventario', icon: Package, permisos: ['puede_ver_stock'], tab: 'productos' },
      { to: '/conteo', label: 'Conteo físico', icon: ClipboardList, permisos: ['puede_editar_inventario', 'puede_ajustar_inventario'] },
      { to: '/precios', label: 'Precios y rotación', icon: Tags, adminOnly: true },
      { to: '/abasto', label: 'Lotes y reposición', icon: CalendarDays, permisos: ['puede_ver_stock'] },
      {
        to: '/inventario?tab=ajustes',
        label: 'Ajuste de inventario',
        icon: SlidersHorizontal,
        permisos: ['puede_editar_inventario', 'puede_ajustar_inventario'],
        tab: 'ajustes',
      },
      { to: '/inventario?tab=movimientos', label: 'Mov. Inventario', icon: RefreshCcw, adminOnly: true, tab: 'movimientos' },
    ],
  },
  {
    titulo: 'Catálogos y sistema',
    items: [
      { to: '/catalogos?tab=productos', label: 'Productos', icon: Tags, permisos: ['puede_ver_productos'], tab: 'productos' },
      { to: '/catalogos?tab=categorias', label: 'Categorías', icon: Tags, permisos: ['puede_gestionar_categorias'], tab: 'categorias' },
      { to: '/catalogos?tab=promociones', label: 'Promociones', icon: Tags, permisos: ['puede_gestionar_promociones'], tab: 'promociones' },
      { to: '/catalogos?tab=empleados', label: 'Empleados', icon: Tags, permisos: ['puede_gestionar_empleados'], tab: 'empleados' },
      { to: '/catalogos?tab=clientes', label: 'Clientes', icon: Users, adminOnly: true, tab: 'clientes' },
      { to: '/catalogos?tab=proveedores', label: 'Proveedores', icon: Truck, adminOnly: true, tab: 'proveedores' },
      { to: '/respaldos', label: 'Respaldos BD', icon: DatabaseBackup, adminOnly: true },
      { to: '/identidad', label: 'Identidad de la tienda', icon: Paintbrush, adminOnly: true },
      { to: '/cobros', label: 'Métodos de pago', icon: CreditCard, adminOnly: true },
    ],
  },
]

/** Los enlaces con `tab` deben resaltarse solo cuando su pestaña está activa. */
function navItemActivo(item: NavItem, ruta: string, busqueda: string, isActive: boolean): boolean {
  if (!item.tab) return isActive
  const [path] = item.to.split('?')
  if (ruta !== path) return false
  const tabActivo = new URLSearchParams(busqueda).get('tab') ?? 'productos'
  return tabActivo === item.tab
}

/**
 * El DUENO ve todo; los demas solo ven las secciones autorizadas por sus flags.
 * Se aceptan tanto los permisos anidados (respuesta /auth/me) como los planos
 * (respuesta /auth/login).
 */
export function tienePermiso(user: AuthUser | null, permiso: string): boolean {
  if (!user) return false
  if (String(user.rol ?? '').toUpperCase() === 'DUENO') return true
  const permisos = user.permisos
  if (permisos && typeof permisos === 'object') {
    const valor = (permisos as Record<string, unknown>)[permiso]
    if (valor) return true
  }
  return Boolean(user[permiso])
}

const TITULOS: Record<string, string> = {
  '/': 'Panel principal',
  '/reportes': 'Reportes',
  '/corte': 'Corte de caja',
  '/conteo': 'Conteo físico',
  '/precios': 'Precios y rotación',
  '/reservas': 'Apartados y envases',
  '/servicios': 'Servicios y CFDI',
  '/control': 'Asistencia y control',
  '/turnos': 'Turnos de caja',
  '/finanzas': 'Finanzas',
  '/sucursales': 'Sucursales',
  '/abasto': 'Lotes y reposición',
  '/ventas': 'Ventas',
  '/compras': 'Compras',
  '/inventario': 'Inventario',
  '/catalogos': 'Catálogos',
  '/respaldos': 'Respaldos de base de datos',
  '/identidad': 'Identidad de la tienda',
  '/cobros': 'Métodos de pago',
}

export function AppShell() {
  const { user, logout, bloquear, bdConectada } = useAuth()
  const { marca } = useIdentidad()
  const navigate = useNavigate()
  const location = useLocation()
  const [abierto, setAbierto] = useState(false)
  const [confirmandoSalida, setConfirmandoSalida] = useState(false)
  const [errorSalida, setErrorSalida] = useState('')
  const expirando = useRef(false)
  const esAdmin = String(user?.rol ?? '').toUpperCase() === 'DUENO'

  // Cierre por inactividad compartido entre pestañas. El intervalo compara la
  // marca de localStorage para no cerrar una pestaña mientras otra sigue activa.
  useEffect(() => {
    const revisar = () => {
      if (expirando.current || !inactividadExpirada()) return
      expirando.current = true
      void bloquear()
    }
    const tocar = () => {
      revisar()
      if (!expirando.current) marcarActividad()
    }
    const eventos = ['pointerdown', 'keydown', 'mousemove', 'touchstart', 'scroll', 'focus'] as const
    eventos.forEach((evento) => window.addEventListener(evento, tocar, { passive: true }))
    const id = window.setInterval(revisar, 15_000)
    return () => {
      window.clearInterval(id)
      eventos.forEach((evento) => window.removeEventListener(evento, tocar))
    }
  }, [bloquear])

  const estadoBd = bdConectada === null ? 'Verificando…' : bdConectada ? 'BD conectada' : 'Reconectando…'
  const migracionGranel = useApi<{
    pendiente: boolean
    aplicada: boolean
    mensaje: string
  }>('/api/salud/migracion-granel')
  const granelPendiente = migracionGranel.data?.pendiente === true

  const cerrarSesion = () => setConfirmandoSalida(true)

  const confirmarSalida = async () => {
    setConfirmandoSalida(false)
    setErrorSalida('')
    try {
      await logout()
      navigate('/login', { replace: true })
    } catch {
      // Si el servidor no pudo borrar la cookie, no se debe simular una salida
      // exitosa: la sesión reaparecería al recargar.
      setErrorSalida('No se pudo cerrar la sesión. Revisa la conexión e inténtalo de nuevo.')
    }
  }

  return (
    <div className="min-h-screen lg:flex">
      {abierto && (
        <button
          type="button"
          aria-label="Cerrar menú"
          className="fixed inset-0 z-20 bg-ink-900/50 lg:hidden"
          onClick={() => setAbierto(false)}
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-30 flex w-[268px] flex-col bg-gradient-to-b from-ink-900 via-[#111c33] to-[#0b1223] text-slate-300 transition-transform duration-200 lg:sticky lg:top-0 lg:h-screen lg:translate-x-0 ${
          abierto ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="flex items-center gap-3 px-5 py-6">
          {marca.logo_principal && <img src={rutaLogo(marca.logo_principal)} alt="" className="h-11 w-11 shrink-0 object-contain" />}
          <div className="min-w-0">
            <p className="truncate text-sm font-bold text-white">{marca.nombre}</p>
            {marca.subtitulo && <p className="truncate text-[11px] text-slate-400">{marca.subtitulo}</p>}
          </div>
          <button
            type="button"
            className="ml-auto rounded-lg p-1 text-slate-400 hover:bg-white/10 lg:hidden"
            onClick={() => setAbierto(false)}
            aria-label="Cerrar menú lateral"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav aria-label="Navegación principal" className="scroll-thin flex-1 space-y-6 overflow-y-auto px-3 pb-4">
          {NAV.map((grupo) => {
            const items = grupo.items.filter((item) => {
              if (item.adminOnly && !esAdmin) return false
              if (!item.permisos?.length) return true
              return item.permisos.some((permiso) => tienePermiso(user, permiso))
            })
            if (!items.length) return null
            return (
              <div key={grupo.titulo}>
                <p className="mb-2 px-3 text-[10px] font-bold uppercase tracking-[0.15em] text-slate-500">
                  {grupo.titulo}
                </p>
                <div className="space-y-1">
                  {items.map(({ to, label, icon: Icono, ...opciones }) => (
                    <NavLink
                      key={to}
                      to={to}
                      end={to === '/'}
                      onClick={() => setAbierto(false)}
                      className={({ isActive }) =>
                        `flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-colors ${
                          navItemActivo({ to, label, icon: Icono, ...opciones }, location.pathname, location.search, isActive)
                            ? 'bg-brand-600/20 text-white shadow-[inset_3px_0_0_0_#818cf8]'
                            : 'text-slate-400 hover:bg-white/5 hover:text-white'
                        }`
                      }
                    >
                      <Icono className="h-[18px] w-[18px]" />
                      {label}
                    </NavLink>
                  ))}
                </div>
              </div>
            )
          })}
        </nav>

        <div className="border-t border-white/10 p-4">
          <div className="mb-3 flex items-center gap-3 rounded-xl bg-white/5 p-3">
            <div className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand-500/20 text-sm font-bold text-brand-200">
              {user?.nombre?.charAt(0).toUpperCase() ?? 'U'}
            </div>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-white">{user?.nombre}</p>
              <p className="truncate text-[11px] text-slate-400">{user?.rol}</p>
            </div>
          </div>
          <button className="w-full rounded-xl px-3 py-2 text-left text-sm text-slate-200 hover:bg-white/10"
            type="button" onClick={() => void bloquear()}>Bloquear pantalla</button>
          <button
            type="button"
            onClick={cerrarSesion}
            aria-label="Cerrar sesión"
            className="flex w-full items-center gap-2 rounded-xl px-3 py-2 text-sm text-slate-400 transition-colors hover:bg-rose-500/10 hover:text-rose-300"
          >
            <LogOut className="h-4 w-4" /> Cerrar sesión
          </button>
        </div>
      </aside>

      <div className="min-w-0 flex-1">
        {granelPendiente && (
          <div
            role="alert"
            className="flex items-start gap-3 border-b border-amber-300 bg-amber-50 px-4 py-3 text-amber-900 sm:px-7"
          >
            <AlertTriangle
              className="mt-0.5 h-5 w-5 shrink-0 text-amber-600"
              aria-hidden="true"
            />
            <div className="min-w-0">
              <p className="text-sm font-bold">Migración pendiente de granel</p>
              <p className="whitespace-pre-line text-sm text-amber-800">
                {migracionGranel.data?.mensaje}
              </p>
            </div>
          </div>
        )}
        <div role="status" aria-live="polite" className="sr-only">
          {TITULOS[location.pathname] ?? 'Sistema de gestión'}
        </div>
        <header className="sticky top-0 z-10 flex items-center gap-3 border-b border-slate-200/80 bg-white/85 px-4 py-3 backdrop-blur sm:px-7">
          <button
            type="button"
            className="rounded-lg p-2 text-ink-600 hover:bg-slate-100 lg:hidden"
            onClick={() => setAbierto(true)}
            aria-label="Abrir menú lateral"
          >
            <Menu className="h-5 w-5" />
          </button>
          {marca.logo_secundario && <img src={rutaLogo(marca.logo_secundario)} alt="" className="h-10 w-10 lg:hidden shrink-0 object-contain" />}
          <div className="min-w-0">
            <h1 className="truncate text-base font-bold text-ink-900 sm:text-lg">
              {TITULOS[location.pathname] ?? 'Sistema de gestión'}
            </h1>
            <p className="hidden truncate text-xs text-slate-400 sm:block">
              {new Date().toLocaleDateString('es-MX', {
                weekday: 'long',
                day: 'numeric',
                month: 'long',
                year: 'numeric',
              })}
            </p>
          </div>
          <div className="ml-auto flex shrink-0 items-center gap-2">
            <span
              role="status"
              aria-live="polite"
              aria-label={bdConectada ? 'Base de datos conectada' : estadoBd}
              className={`pill shrink-0 ${
                bdConectada ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'
              }`}
              title={estadoBd}
            >
              <span className={`h-2 w-2 rounded-full ${bdConectada ? 'bg-emerald-500' : 'bg-amber-500'}`} />
              <span className="hidden sm:inline">{estadoBd}</span>
            </span>
            <span className="pill shrink-0 bg-brand-50 text-brand-700">
              <ClipboardList className="h-3 w-3 shrink-0" />
              <span className="hidden max-w-[7rem] truncate sm:inline">{user?.rol}</span>
            </span>
            <ThemeToggle compact />
            <CalendarDays className="hidden h-4 w-4 text-slate-400 sm:block" />
          </div>
        </header>

        <main className="animar-entrada mx-auto max-w-[1500px] space-y-5 p-4 sm:p-7">
          {esAdmin && <Actualizacion />}
          <Outlet />
        </main>
      </div>

      <ConfirmDialog
        abierto={confirmandoSalida}
        titulo="¿Cerrar sesión?"
        mensaje="Se guardará tu trabajo y volverás a la pantalla de inicio de sesión."
        textoConfirmar="Cerrar sesión"
        onConfirmar={confirmarSalida}
        onCancelar={() => setConfirmandoSalida(false)}
      />

      {errorSalida && (
        <div
          role="alert"
          className="fixed bottom-4 left-1/2 z-50 flex w-[min(92vw,32rem)] -translate-x-1/2 items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 shadow-lg"
        >
          <span className="flex-1">{errorSalida}</span>
          <button
            type="button"
            aria-label="Cerrar aviso"
            className="rounded p-1 hover:bg-rose-100"
            onClick={() => setErrorSalida('')}
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}
    </div>
  )
}

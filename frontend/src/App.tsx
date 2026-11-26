import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { LoaderCircle } from 'lucide-react'
import type { ReactNode } from 'react'
import { useAuth } from './auth/AuthContext'
import { AppShell, tienePermiso } from './components/layout/AppShell'
import { CatalogosPage } from './pages/CatalogosPage'
import { ComprasPage, VentasPage } from './pages/OperacionesPage'
import { CortePage } from './pages/CortePage'
import { DashboardPage } from './pages/DashboardPage'
import { InventarioPage } from './pages/InventarioPage'
import { LoginPage } from './pages/LoginPage'
import { RegisterPage } from './pages/RegisterPage'
import { ReportesPage } from './pages/ReportesPage'
import { RespaldosPage } from './pages/RespaldosPage'
import { IdentidadPage } from './pages/IdentidadPage'

interface RequirePermissionProps {
  children: ReactNode
  /** El usuario debe tener al menos uno de estos permisos. */
  permisos?: string[]
  /** Secciones exclusivas del DUENO. */
  adminOnly?: boolean
}

/** Evita que una ruta se abra por URL directa sin el permiso correspondiente. */
export function RequirePermission({ children, permisos = [], adminOnly = false }: RequirePermissionProps) {
  const { user } = useAuth()
  if (!user) return <Navigate to="/login" replace />
  if (adminOnly && String(user.rol ?? '').toUpperCase() !== 'DUENO') {
    return <Navigate to="/" replace />
  }
  if (!adminOnly && permisos.length > 0 && !permisos.some((permiso) => tienePermiso(user, permiso))) {
    return <Navigate to="/" replace />
  }
  return <>{children}</>
}

/**
 * "Consulta de productos" se abre para cualquier empleado con
 * `puede_ver_productos`, sin exigir permisos de stock.
 * Solo esa pestaña de /inventario se abre con ese flag; las demás mantienen
 * sus permisos de inventario/ajuste. DUENO pasa siempre.
 */
function GuardiaInventario({ children }: { children: ReactNode }) {
  const { search } = useLocation()
  const tab = new URLSearchParams(search).get('tab')
  const permisos = tab === 'consulta'
    ? ['puede_ver_productos']
    : ['puede_ver_stock', 'puede_editar_inventario', 'puede_ajustar_inventario']
  return <RequirePermission permisos={permisos}>{children}</RequirePermission>
}

export default function App() {
  const { user, loading } = useAuth()

  if (loading) {
    return (
      <div className="grid min-h-screen place-items-center">
        <LoaderCircle className="h-8 w-8 animate-spin text-brand-500" />
      </div>
    )
  }

  return (
    <Routes>
      <Route path="/login" element={user ? <Navigate to="/" replace /> : <LoginPage />} />
      <Route
        path="/registro"
        element={user ? <Navigate to="/" replace /> : <RegisterPage />}
      />
      <Route element={user ? <AppShell /> : <Navigate to="/login" replace />}>
        <Route index element={<DashboardPage />} />
        <Route path="identidad" element={<RequirePermission adminOnly><IdentidadPage /></RequirePermission>} />
        <Route
          path="reportes"
          element={
            <RequirePermission adminOnly>
              <ReportesPage />
            </RequirePermission>
          }
        />
        <Route
          path="corte"
          element={
            <RequirePermission adminOnly>
              <CortePage />
            </RequirePermission>
          }
        />
        <Route
          path="ventas"
          element={
            <RequirePermission permisos={['puede_crear_ventas', 'puede_ver_ventas']}>
              <VentasPage />
            </RequirePermission>
          }
        />
        <Route
          path="compras"
          element={
            <RequirePermission permisos={['puede_crear_compras']}>
              <ComprasPage />
            </RequirePermission>
          }
        />
        {/* El inventario exige puede_ver_stock para consultarlo y
            puede_editar_inventario o puede_ajustar_inventario para ajustarlo.
            "Consulta de productos" solo exige puede_ver_productos; la guardia
            distingue la pestaña por ?tab=consulta. */}
        <Route
          path="inventario"
          element={
            <GuardiaInventario>
              <InventarioPage />
            </GuardiaInventario>
          }
        />
        {/* Catálogos: consulta con puede_ver_productos, además de categorías y
            promociones; la sección Empleados exige puede_gestionar_empleados. */}
        <Route
          path="catalogos"
          element={
            <RequirePermission
              permisos={[
                'puede_ver_productos',
                'puede_gestionar_categorias',
                'puede_gestionar_promociones',
                'puede_gestionar_empleados',
              ]}
            >
              <CatalogosPage />
            </RequirePermission>
          }
        />
        <Route
          path="respaldos"
          element={
            <RequirePermission adminOnly>
              <RespaldosPage />
            </RequirePermission>
          }
        />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

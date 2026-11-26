import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import client from '../api/client'
import { inactividadExpirada, limpiarActividad, marcarActividad } from './actividad'
import type { AuthUser } from '../types'

interface AuthContextValue {
  user: AuthUser | null
  loading: boolean
  login: (usuario: string, password: string) => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let activo = true
    // La cookie de sesion es HttpOnly: el navegador no puede leerla, asi que
    // se pregunta al servidor por la sesion vigente al arrancar la app.
    client
      .get<AuthUser>('/api/auth/me')
      .then((response) => {
        if (!activo) return
        if (inactividadExpirada()) {
          // No se reanuda una sesión que quedó abierta más allá del límite.
          limpiarActividad()
          void client.post('/api/auth/logout').catch(() => {})
          setUser(null)
          return
        }
        marcarActividad()
        setUser(response.data)
      })
      .catch(() => {
        if (activo) setUser(null)
      })
      .finally(() => {
        if (activo) setLoading(false)
      })
    return () => {
      activo = false
    }
  }, [])

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      login: async (usuario, password) => {
        const response = await client.post<{ user: AuthUser }>('/api/auth/login', {
          usuario,
          password,
        })
        marcarActividad(true)
        setUser(response.data.user)
      },
      logout: async () => {
        // Esperar la respuesta evita que una navegación cancele el borrado de
        // la cookie HttpOnly y la sesión reaparezca al reiniciar la app.
        await client.post('/api/auth/logout')
        limpiarActividad()
        setUser(null)
      },
    }),
    [user, loading],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth debe usarse dentro de AuthProvider')
  return context
}

/** Variante para componentes que también se prueban de forma aislada. */
export function useAuthOpcional(): AuthContextValue | null {
  return useContext(AuthContext)
}

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import client from '../api/client'
import { useConexion } from '../api/conexion'
import { inactividadExpirada, limpiarActividad, marcarActividad } from './actividad'
import type { AuthUser } from '../types'

interface AuthContextValue {
  bdConectada: boolean | null
  user: AuthUser | null
  loading: boolean
  login: (usuario: string, password: string) => Promise<void>
  logout: () => Promise<void>
  bloquear: () => Promise<void>
  conPin: boolean
  desbloquear: (pin: string) => Promise<void>
}

const AuthContext = createContext<AuthContextValue | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const bdConectada = useConexion()
  const sinConexion = bdConectada === false
  const [conPin, permitirPin] = useState(false)
  const [user, setUser] = useState<AuthUser | null>(null)
  const [loading, setLoading] = useState(true)

  async function bloquear() {
    setUser(null)
    permitirPin(false)
    try {
      const res = await client.post('/api/acceso/bloquear')
      permitirPin(res.data.pin)
      limpiarActividad()
    } catch {
      // La sesión local queda oculta aunque la base no responda.
    }
  }

  useEffect(() => {
    function cerrada() {
      setUser(null)
      permitirPin(true)
    }
    window.addEventListener('sesion-bloqueada', cerrada)
    return () => window.removeEventListener('sesion-bloqueada', cerrada)
  }, [])

  useEffect(() => {
    if (sinConexion || !loading) return
    let activo = true
    // La cookie de sesion es HttpOnly: el navegador no puede leerla, asi que
    // se pregunta al servidor por la sesion vigente al arrancar la app.
    client
      .get<AuthUser>('/api/auth/me')
      .then((response) => {
        if (!activo) return
        if (inactividadExpirada()) {
          // No se reanuda una sesión que quedó abierta más allá del límite.
          void bloquear()
          return
        }
        marcarActividad()
        setUser(response.data)
      })
      .catch((error) => {
        if (error.response?.status === 503) {
          // La sesión sigue vigente. Consultarla cuando vuelva SQL Server.
          activo = false
          return
        }
        if (activo) {
          permitirPin(error.response?.status === 423)
          setUser(null)
        }
      })
      .finally(() => {
        if (activo) setLoading(false)
      })
    return () => {
      activo = false
    }
  }, [loading, sinConexion])

  const value = useMemo<AuthContextValue>(
    () => ({
      bdConectada,
      user,
      loading,
      bloquear, conPin,
      desbloquear: async pin => {
        const response = await client.post<AuthUser>('/api/acceso/desbloquear', { pin })
        marcarActividad(true)
        permitirPin(false)
        setUser(response.data)
      },
      login: async (usuario, password) => {
        const response = await client.post<{ user: AuthUser }>('/api/auth/login', {
          usuario,
          password,
        })
        marcarActividad(true)
        permitirPin(false)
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
    [user, loading, bdConectada, conPin],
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

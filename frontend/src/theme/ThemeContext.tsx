import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

export type Theme = 'light' | 'dark'

export interface ThemeContextValue {
  theme: Theme
  toggleTheme(): void
  setTheme(t: Theme): void
}

const STORAGE_KEY = 'tienda_tema'
const EVENTO_TEMA = 'tienda:tema-cambiado'

const ThemeContext = createContext<ThemeContextValue | null>(null)

function esTema(valor: string | null | undefined): valor is Theme {
  return valor === 'light' || valor === 'dark'
}

function leerGuardado(): Theme | null {
  try {
    const valor = localStorage.getItem(STORAGE_KEY)
    return esTema(valor) ? valor : null
  } catch {
    return null
  }
}

function temaDelSistema(): Theme {
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
  }
  return 'light'
}

function aplicarTema(tema: Theme): void {
  if (typeof document === 'undefined') return
  document.documentElement.dataset.theme = tema
  document.documentElement.style.colorScheme = tema
}

function persistir(tema: Theme): void {
  try {
    localStorage.setItem(STORAGE_KEY, tema)
  } catch {
    // Sin acceso a localStorage (modo privado, etc.) el tema sigue funcionando en memoria.
  }
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(() => leerGuardado() ?? temaDelSistema())

  // El atributo data-theme gobierna tanto el CSS propio como el variant `dark:` de Tailwind.
  useEffect(() => {
    aplicarTema(theme)
  }, [theme])

  useEffect(() => {
    const alCambiarAlmacenamiento = (evento: StorageEvent) => {
      if (evento.key !== STORAGE_KEY) return
      if (esTema(evento.newValue)) setThemeState(evento.newValue)
    }
    const alCambiarSistema = (evento: MediaQueryListEvent) => {
      // Mientras no haya elección guardada, se sigue la preferencia del sistema.
      if (leerGuardado()) return
      setThemeState(evento.matches ? 'dark' : 'light')
    }
    const media = typeof window.matchMedia === 'function'
      ? window.matchMedia('(prefers-color-scheme: dark)')
      : null

    window.addEventListener('storage', alCambiarAlmacenamiento)
    media?.addEventListener('change', alCambiarSistema)
    return () => {
      window.removeEventListener('storage', alCambiarAlmacenamiento)
      media?.removeEventListener('change', alCambiarSistema)
    }
  }, [])

  const setTheme = useCallback((nuevo: Theme) => {
    persistir(nuevo)
    setThemeState(nuevo)
  }, [])

  const toggleTheme = useCallback(() => {
    const siguiente: Theme = theme === 'dark' ? 'light' : 'dark'
    persistir(siguiente)
    setThemeState(siguiente)
  }, [theme])

  const value = useMemo<ThemeContextValue>(
    () => ({ theme, toggleTheme, setTheme }),
    [theme, toggleTheme, setTheme],
  )

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

/**
 * Devuelve el tema del provider. Si el botón se monta fuera de él (una página
 * aislada en tests, por ejemplo), un respaldo gobierna directamente el DOM para
 * que el interruptor siga funcionando en cualquier parte de la app.
 */
export function useTheme(): ThemeContextValue {
  const contexto = useContext(ThemeContext)
  const [respaldo, setRespaldo] = useState<Theme>(() =>
    typeof document !== 'undefined' && document.documentElement.dataset.theme === 'dark'
      ? 'dark'
      : leerGuardado() ?? temaDelSistema(),
  )

  useEffect(() => {
    if (contexto) return
    aplicarTema(respaldo)
    const alCambiar = (evento: Event) => setRespaldo((evento as CustomEvent<Theme>).detail)
    window.addEventListener(EVENTO_TEMA, alCambiar)
    return () => window.removeEventListener(EVENTO_TEMA, alCambiar)
  }, [contexto, respaldo])

  const setRespaldoTema = useCallback((nuevo: Theme) => {
    if (contexto) {
      contexto.setTheme(nuevo)
      return
    }
    persistir(nuevo)
    aplicarTema(nuevo)
    setRespaldo(nuevo)
    window.dispatchEvent(new CustomEvent<Theme>(EVENTO_TEMA, { detail: nuevo }))
  }, [contexto])

  const alternarRespaldo = useCallback(() => {
    setRespaldoTema(respaldo === 'dark' ? 'light' : 'dark')
  }, [respaldo, setRespaldoTema])

  if (contexto) return contexto
  return { theme: respaldo, toggleTheme: alternarRespaldo, setTheme: setRespaldoTema }
}

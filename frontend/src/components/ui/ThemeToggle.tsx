import { Moon, Sun } from 'lucide-react'
import { useTheme } from '../../theme/ThemeContext'

export interface ThemeToggleProps {
  /** Solo el icono, para topbars y barras de herramientas estrechas. */
  compact?: boolean
}

/** Interruptor de tema accesible; funciona dentro y fuera del panel lateral. */
export function ThemeToggle({ compact = false }: ThemeToggleProps) {
  const { theme, toggleTheme } = useTheme()
  const oscuro = theme === 'dark'
  const etiqueta = oscuro ? 'Cambiar a modo claro' : 'Cambiar a modo oscuro'

  return (
    <button
      type="button"
      className={`btn btn-ghost theme-toggle ${compact ? 'theme-toggle--compact' : ''}`}
      onClick={toggleTheme}
      aria-label={etiqueta}
      title={etiqueta}
    >
      {oscuro
        ? <Sun className="h-4 w-4" aria-hidden="true" />
        : <Moon className="h-4 w-4" aria-hidden="true" />}
      {!compact && (
        <span className="hidden sm:inline">{oscuro ? 'Modo claro' : 'Modo oscuro'}</span>
      )}
    </button>
  )
}

export default ThemeToggle

/** Validación inmediata compartida por registro y edición de empleados. */
export function errorClaveNueva(clave: string, usuario: string): string {
  if (clave.length < 8) return 'La contraseña debe tener al menos 8 caracteres.'
  if (!/[A-Za-z]/.test(clave) || !/\d/.test(clave)) return 'La contraseña debe combinar letras y números.'
  if (usuario.trim() && clave.trim().toLowerCase() === usuario.trim().toLowerCase()) {
    return 'La contraseña no puede ser igual al usuario.'
  }
  return ''
}

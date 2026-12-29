/** Los selectores, la búsqueda y la paginación trabajan sobre el catálogo completo. */
export function rutaCatalogo(entidad: string, inactivos = false): string {
  return `/api/catalogos/${entidad}?inactivos=${inactivos}&completo=true`
}

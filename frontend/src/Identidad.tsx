import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import client, { API_URL } from './api/client'

export interface Marca {
  nombre: string
  subtitulo: string
  logo_principal: string
  logo_secundario: string
  principal_personalizado: boolean
  secundario_personalizado: boolean
}

const PREDETERMINADA: Marca = {
  nombre: 'Mini Super',
  subtitulo: 'Doña Delfi y Don Martín',
  logo_principal: '/icono.svg',
  logo_secundario: '/2.png',
  principal_personalizado: false,
  secundario_personalizado: false,
}

const IdentidadContext = createContext<{
  marca: Marca
  guardar: (formulario: FormData) => Promise<void>
}>({ marca: PREDETERMINADA, guardar: async () => { throw new Error('Identidad no disponible.') } })

export function rutaLogo(ruta: string) {
  return ruta.startsWith('/api/') ? API_URL.replace(/\/$/, '') + ruta : ruta
}

export function tituloMarca(marca: Marca) {
  return [marca.nombre, marca.subtitulo].filter(Boolean).join(' · ')
}

export function IdentidadProvider({ children }: { children: ReactNode }) {
  const [marca, setMarca] = useState(PREDETERMINADA)

  useEffect(() => {
    const controlador = new AbortController()
    client.get<Marca>('/api/identidad', { signal: controlador.signal })
      .then(({ data }) => setMarca(data))
      .catch(() => undefined)
    return () => controlador.abort()
  }, [])

  useEffect(() => {
    document.title = tituloMarca(marca)
    const icono = document.querySelector<HTMLLinkElement>('link[rel="icon"]')
    if (icono) {
      icono.href = marca.principal_personalizado ? rutaLogo(marca.logo_principal) : '/favicon.svg'
      icono.type = marca.principal_personalizado ? 'image/png' : 'image/svg+xml'
    }
  }, [marca])

  async function guardar(formulario: FormData) {
    const { data } = await client.put<Marca>('/api/identidad', formulario)
    setMarca(data)
  }

  return <IdentidadContext.Provider value={{ marca, guardar }}>{children}</IdentidadContext.Provider>
}

export function useIdentidad() {
  return useContext(IdentidadContext)
}

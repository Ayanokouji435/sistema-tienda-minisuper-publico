import { useEffect, useState } from 'react'
import client from '../api/client'

export function useRegistroHabilitado() {
  const [registroHabilitado, setRegistroHabilitado] = useState<boolean | null>(null)

  useEffect(() => {
    let vigente = true
    client.get<{ habilitado: boolean }>('/api/auth/register-status')
      .then(({ data }) => { if (vigente) setRegistroHabilitado(data.habilitado) })
      .catch(() => { if (vigente) setRegistroHabilitado(false) })
    return () => { vigente = false }
  }, [])

  return registroHabilitado
}

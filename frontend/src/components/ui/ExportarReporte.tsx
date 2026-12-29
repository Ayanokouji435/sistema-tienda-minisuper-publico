import { useState } from 'react'
import { FileSpreadsheet, FileText } from 'lucide-react'
import { descargarArchivo, errorDescarga } from '../../api/descargas'
import { hoy } from '../../utils/fechas'

interface Props {
  tipo: 'corte' | 'reporte'
  desde: string
  hasta: string
  avisar: (mensaje: string) => void
}

const formatos = [
  { tipo: 'xlsx', titulo: 'Excel', Icono: FileSpreadsheet },
  { tipo: 'pdf', titulo: 'PDF', Icono: FileText },
] as const

type Formato = typeof formatos[number]['tipo']

export function ExportarReporte({ tipo, desde, hasta, avisar }: Props) {
  const [exportando, setExportando] = useState<Formato | null>(null)

  async function exportar(formato: Formato) {
    avisar('')
    setExportando(formato)
    try {
      const prefijo = tipo === 'corte' ? 'corte_caja' : 'reporte'
      const fecha = hoy().split('-').reverse().join('-')
      const params = new URLSearchParams({ desde, hasta, formato })
      await descargarArchivo(`/api/exportes/${tipo}?${params}`, `${prefijo}_${fecha}.${formato}`)
    } catch (err) {
      const mensaje = await errorDescarga(err)
      avisar(tipo === 'corte' ? `No se pudo exportar el corte: ${mensaje}` : mensaje)
    } finally {
      setExportando(null)
    }
  }

  return formatos.map(({ tipo: formato, titulo, Icono }) => (
    <button key={formato} type="button" className="btn btn-ghost min-w-0 !px-3 !py-1.5 !text-xs"
      disabled={exportando !== null} onClick={() => void exportar(formato)}>
      <Icono className="h-4 w-4 shrink-0" />
      <span className="truncate">{exportando === formato ? 'Exportando…' : `Exportar ${titulo}`}</span>
    </button>
  ))
}

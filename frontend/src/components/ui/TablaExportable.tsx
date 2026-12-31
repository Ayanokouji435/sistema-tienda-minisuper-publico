import { objectsToTable } from '../../api/client'
import { descargarCsv } from '../../utils/csv'
import { DataTable } from './DataTable'

export function TablaExportable({ filas, nombre }: { filas: Record<string, unknown>[]; nombre: string }) {
  if (!filas.length) return <p className="p-4 text-sm">Sin registros en este periodo.</p>
  const datos = objectsToTable(filas)
  return <>
    <DataTable data={datos} pageSize={8} />
    <div className="p-3">
      <button className="btn btn-ghost" onClick={() => descargarCsv(datos, nombre)}>
        Exportar {filas.length} registros
      </button>
    </div>
  </>
}

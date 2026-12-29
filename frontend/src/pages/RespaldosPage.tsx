import { useEffect, useState } from 'react'
import {
  CalendarClock,
  DatabaseBackup,
  FolderOpen,
  HardDrive,
  History,
  RefreshCw,
  RotateCcw,
} from 'lucide-react'
import client, { errorMessage } from '../api/client'
import { useApi } from '../api/useApi'
import { useAuth } from '../auth/AuthContext'
import { DataTable } from '../components/ui/DataTable'
import { SectionCard } from '../components/ui/SectionCard'
import { ErrorState, LoadingState } from '../components/ui/Status'
import type { TableData } from '../types'

interface ArchivoRespaldo {
  nombre?: string
  ruta?: string
  tamano_texto?: string
  fecha_modificacion_texto?: string
}

interface HistorialRespaldo {
  fecha_texto?: string
  operacion?: string
  estado?: string
  archivo?: string
  tamano_texto?: string
  mensaje?: string
}

interface RespaldoResponse {
  archivos: ArchivoRespaldo[]
  historial: HistorialRespaldo[]
}

interface CarpetaResponse {
  carpeta: string
  base_datos: string
  tarea: {
    nombre: string
    comando: string
    horario: string
    frecuencia: string
    externa: string
    configurada: string
    dia: string
    hora: string
    bandera_cli: string
  }
}

interface ConfigImpresora {
  configurada: string
  entorno: string
  impresora_predeterminada: string
  impresoras_disponibles: string[]
  efectiva: string | null
  papel_ancho_mm: number
  papel_alto_min_mm: number
  papel_bottom_feed_mm: number
  papel_alto_max_mm: number
  copias: number
}

type Accion = 'crear' | 'restaurar' | 'tarea' | 'abrir'

function nombreArchivo(ruta: string): string {
  const partes = String(ruta || '').split(/[\\/]/)
  return partes[partes.length - 1] ?? ''
}

export function RespaldosPage() {
  const { user, logout } = useAuth()
  const esAdmin = user?.rol === 'DUENO'
  const { data, error, loading, reload } = useApi<RespaldoResponse>('/api/respaldos')
  const carpeta = useApi<CarpetaResponse>('/api/respaldos/carpeta')
  const impresora = useApi<ConfigImpresora>('/api/impresion/impresora')
  const [tab, setTab] = useState<'archivos' | 'historial'>('archivos')
  const [ruta, setRuta] = useState('')
  const [password, setPassword] = useState('')
  const [mensaje, setMensaje] = useState('')
  const [errorAccion, setErrorAccion] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const [impresoraSel, setImpresoraSel] = useState('')
  const [guardandoImpresora, setGuardandoImpresora] = useState(false)
  const [errorImpresora, setErrorImpresora] = useState('')
  const [frecuencia, elegir] = useState('DAILY')
  const [hora, programar] = useState('20:00')
  const [externa, destino] = useState('')
  useEffect(() => {
    const tarea = carpeta.data?.tarea
    if (tarea?.configurada === 'si') {
      elegir(tarea.frecuencia)
      programar(tarea.hora)
      destino(tarea.externa)
    }
  }, [carpeta.data])

  useEffect(() => {
    if (impresora.data) setImpresoraSel(impresora.data.configurada || '')
  }, [impresora.data])

  const actualizar = () => {
    reload()
    carpeta.reload()
    impresora.reload()
  }

  const ejecutar = async (accion: Accion) => {
    if (accion === 'restaurar' && (!ruta.trim() || !password.trim())) return
    if (
      accion === 'restaurar' &&
      !window.confirm(`¿Restaurar la base de datos desde ${ruta}? Esta acción reemplaza los datos actuales.`)
    ) return
    if (
      accion === 'tarea' &&
      !window.confirm('¿Programar el respaldo ' + (frecuencia === 'DAILY' ? 'cada día' : 'cada lunes') + ' a las ' + hora +
        (externa.trim() ? ' con una segunda copia en ' + externa.trim() : ' solo en la carpeta local') + '?')
    ) return

    setOcupado(true)
    setMensaje('')
    setErrorAccion('')
    try {
      let respuesta
      if (accion === 'crear') {
        respuesta = await client.post('/api/respaldos')
      } else if (accion === 'tarea') {
        respuesta = await client.post('/api/respaldos/tarea-automatica', { frecuencia, hora, externa })
      } else if (accion === 'abrir') {
        respuesta = await client.post('/api/respaldos/abrir-carpeta')
      } else {
        respuesta = await client.post('/api/respaldos/restaurar-confirmado', {
          ruta: ruta.trim(),
          password,
        })
      }
      setMensaje(accion === 'tarea' ? 'Respaldo programado. ' + respuesta.data.horario :
        accion === 'crear' ? 'Respaldo creado en ' + respuesta.data.ruta :
        accion === 'abrir' ? 'Carpeta abierta.' : 'Base de datos restaurada.')
      if (accion === 'crear' || accion === 'abrir' || accion === 'tarea') {
        actualizar()
      }
      if (accion === 'restaurar') {
        setPassword('')
        await logout()
      }
    } catch (err: unknown) {
      setErrorAccion(errorMessage(err))
    } finally {
      setOcupado(false)
    }
  }

  const guardarImpresora = async (nombre: string) => {
    setImpresoraSel(nombre)
    setGuardandoImpresora(true)
    setErrorImpresora('')
    setMensaje('')
    try {
      const respuesta = await client.post('/api/impresion/impresora', { nombre: nombre || null })
      setMensaje(`Impresora guardada: ${respuesta.data.configurada || 'predeterminada de Windows'}`)
      impresora.reload()
    } catch (err: unknown) {
      setErrorImpresora(errorMessage(err))
      impresora.reload()
    } finally {
      setGuardandoImpresora(false)
    }
  }

  if (loading) return <LoadingState mensaje="Consultando respaldos…" />
  if (error) return <ErrorState mensaje={error} onRetry={reload} />

  // Columnas de la tabla de respaldos.
  const tabla: TableData =
    tab === 'archivos'
      ? {
          columns: ['Archivo', 'Fecha', 'Tamaño', 'Ruta'],
          rows: (data?.archivos ?? []).map((archivo) => [
            archivo.nombre ?? '',
            archivo.fecha_modificacion_texto ?? '',
            archivo.tamano_texto ?? '',
            archivo.ruta ?? '',
          ]),
          total: data?.archivos?.length ?? 0,
        }
      : {
          columns: ['Fecha', 'Operación', 'Estado', 'Archivo', 'Tamaño', 'Mensaje'],
          rows: (data?.historial ?? []).map((item) => [
            item.fecha_texto ?? '',
            item.operacion ?? '',
            item.estado ?? '',
            nombreArchivo(item.archivo ?? ''),
            item.tamano_texto ?? '',
            item.mensaje ?? '',
          ]),
          total: data?.historial?.length ?? 0,
        }

  return (
    <>
      <SectionCard
        titulo="Ubicación de los respaldos"
        subtitulo="Carpeta local, base de datos y programación"
      >
        <div className="space-y-3 p-5 text-sm text-slate-600">
          <p className="break-all">
            <span className="font-semibold">Carpeta local:</span> {carpeta.data?.carpeta ?? '—'}
          </p>
          <p>
            <span className="font-semibold">Base de datos:</span> {carpeta.data?.base_datos ?? '—'}
          </p>
          {carpeta.data?.tarea?.configurada === 'si' && (
            <p className="break-all">
              <span className="font-semibold">Última programación guardada · </span>
              {carpeta.data.tarea.horario}
            </p>
          )}
          {carpeta.error && <p className="text-xs text-rose-700">{carpeta.error}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className="btn btn-ghost whitespace-nowrap"
              disabled={!esAdmin || ocupado}
              onClick={() => ejecutar('abrir')}
            >
              <FolderOpen className="h-4 w-4" /> Abrir carpeta
            </button>
            <button
              type="button"
              className="btn btn-ghost whitespace-nowrap"
              disabled={ocupado}
              onClick={actualizar}
            >
              <RefreshCw className="h-4 w-4" /> Actualizar
            </button>
          </div>
        </div>
      </SectionCard>

      <div className="grid gap-4 sm:grid-cols-2">
        <SectionCard titulo="Crear respaldo" subtitulo="Genera una copia de la base de datos">
          <div className="space-y-4 p-5">
            <p className="text-sm text-slate-500">
              Se ejecuta el procedimiento de respaldo dentro del contenedor SQL Server.
            </p>
            <button type="button" className="btn btn-primary whitespace-nowrap" disabled={!esAdmin || ocupado} onClick={() => ejecutar('crear')}>
              <DatabaseBackup className="h-4 w-4" /> Crear respaldo
            </button>
            {!esAdmin && <p className="text-xs text-slate-400">Solo el rol DUENO puede crear respaldos.</p>}
          </div>
        </SectionCard>

        <SectionCard titulo="Restaurar respaldo" subtitulo="Recuperar una copia existente">
          <div className="space-y-4 p-5">
            <input
              className="input"
              placeholder="Ruta del archivo .bak"
              aria-label="Ruta del respaldo"
              value={ruta}
              onChange={(event) => setRuta(event.target.value)}
            />
            <input
              className="input"
              type="password"
              placeholder="Contraseña del DUENO"
              aria-label="Contraseña del DUENO para restaurar"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <button
              type="button"
              className="btn btn-ghost whitespace-nowrap"
              disabled={!esAdmin || ocupado || !ruta.trim() || !password.trim()}
              onClick={() => ejecutar('restaurar')}
            >
              <RotateCcw className="h-4 w-4" /> Restaurar
            </button>
            <p className="text-xs text-slate-400">
              Selecciona un archivo en la tabla “Archivos” para llenar la ruta. Se vuelve a validar la contraseña
              del DUENO antes de reemplazar la base de datos.
            </p>
            {!esAdmin && <p className="text-xs text-slate-400">Solo el rol DUENO puede restaurar respaldos.</p>}
          </div>
        </SectionCard>
      </div>

      <SectionCard titulo="Respaldo automático" subtitulo="Tarea programada de Windows">
        <div className="flex flex-wrap items-center gap-2 p-5">
          <label><span className="label">Frecuencia</span>
            <select className="input" value={frecuencia} onChange={e => elegir(e.target.value)}>
              <option value="DAILY">Diario</option><option value="WEEKLY">Cada lunes</option>
            </select>
          </label>
          <label><span className="label">Hora local</span>
            <input className="input" type="time" value={hora} onChange={e => programar(e.target.value)} />
          </label>
          <label className="min-w-52 grow"><span className="label">Segunda copia en otra carpeta (opcional)</span>
            <input className="input" placeholder="E:\Respaldos" value={externa} maxLength={240} onChange={e => destino(e.target.value)} />
          </label>
          <button
            type="button"
            className="btn btn-primary whitespace-nowrap"
            disabled={!esAdmin || ocupado || !hora || !carpeta.data || !!carpeta.error}
            onClick={() => ejecutar('tarea')}
          >
            <CalendarClock className="h-4 w-4" /> Activar respaldo automático
          </button>
          <p className="text-sm text-slate-500">
            Deja el equipo encendido y la sesión de Windows abierta. Usa una carpeta existente en un disco de confianza.
            Si falta el disco, se conserva la copia local y el historial muestra el error. Revisa periódicamente el espacio disponible.
          </p>
          {!esAdmin && <p className="text-xs text-slate-400">Solo el rol DUENO puede activar la tarea.</p>}
        </div>
      </SectionCard>

      <SectionCard titulo="Impresora de tickets" subtitulo="Impresora térmica de 80 mm">
        <div className="space-y-3 p-5">
          <div className="flex flex-wrap items-center gap-2">
            <select
              className="input"
              aria-label="Impresora de tickets"
              value={impresoraSel}
              disabled={!esAdmin || guardandoImpresora || !impresora.data?.impresoras_disponibles?.length}
              onChange={(event) => guardarImpresora(event.target.value)}
            >
              <option value="">Predeterminada de Windows</option>
              {(impresora.data?.impresoras_disponibles ?? []).map((nombre) => (
                <option key={nombre} value={nombre}>
                  {nombre}
                </option>
              ))}
            </select>
            <span className="text-sm text-slate-500">
              Efectiva: {impresora.data?.efectiva ?? 'ninguna'}
            </span>
          </div>
          <p className="text-xs text-slate-400">
            Papel: {impresora.data?.papel_ancho_mm ?? 80} mm de ancho · alto dinámico (mín.{' '}
            {impresora.data?.papel_alto_min_mm ?? 45} mm + {impresora.data?.papel_bottom_feed_mm ?? 5} mm de
            avance, máx. {impresora.data?.papel_alto_max_mm ?? 3200} mm) · {impresora.data?.copias ?? 1} copia.
          </p>
          {!esAdmin && <p className="text-xs text-slate-400">Solo el rol DUENO puede cambiar la impresora.</p>}
          {errorImpresora && <p className="text-xs text-rose-700">{errorImpresora}</p>}
        </div>
      </SectionCard>

      {mensaje && <div className="card break-all px-5 py-3 text-sm text-emerald-700">{mensaje}</div>}
      {errorAccion && <div className="card px-5 py-3 text-sm text-rose-700">{errorAccion}</div>}

      <SectionCard titulo="Copias e historial" subtitulo="Archivos disponibles y registro de operaciones">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 pt-3">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={() => setTab('archivos')} className={`flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-semibold ${tab === 'archivos' ? 'border-brand-600 text-brand-600' : 'border-transparent text-slate-500'}`}>
              <HardDrive className="h-4 w-4" /> Archivos
            </button>
            <button type="button" onClick={() => setTab('historial')} className={`flex items-center gap-2 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm font-semibold ${tab === 'historial' ? 'border-brand-600 text-brand-600' : 'border-transparent text-slate-500'}`}>
              <History className="h-4 w-4" /> Historial
            </button>
          </div>
          <button type="button" className="btn btn-ghost whitespace-nowrap !py-1.5" disabled={ocupado} onClick={actualizar}>
            <RefreshCw className="h-4 w-4" /> Actualizar
          </button>
        </div>
        <DataTable
          data={tabla}
          pageSize={10}
          emptyMessage="No hay respaldos registrados todavía."
          onRowClick={tab === 'archivos' ? (fila) => setRuta(String(fila[3] ?? '')) : undefined}
        />
      </SectionCard>
    </>
  )
}

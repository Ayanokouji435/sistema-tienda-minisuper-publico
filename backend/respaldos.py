from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from backend.config import (
    DB_DOCKER_BACKUP_DIR,
    DB_DOCKER_CONTAINER,
    DB_NAME,
    RESPALDOS_BD_DIR,
)
from backend.db import (
    close_all_pool_connections,
    create_connection,
    execute,
    fetchall,
    wait_for_db,
)
from backend.fechas import get_cdmx_now, get_cdmx_now_naive

logger = logging.getLogger(__name__)

RESPALDOS_BD_FOLDER_NAME = "RespaldosBD"

RESPALDOS_BD_HISTORY_TABLE = "dbo.respaldo_bd_historial"

RESPALDOS_BD_TASK_NAME = "Backup Gestion_completa_2 semanal"


def _sql_identifier(identifier: str) -> str:
    """Escapa un identificador de SQL Server para usarlo entre corchetes."""
    return "[" + str(identifier).replace("]", "]]") + "]"


def _sql_literal(value: str) -> str:
    """Escapa un valor de texto para instrucciones administrativas T-SQL."""
    return "N'" + str(value).replace("'", "''") + "'"


def _safe_backup_filename_part(value: str) -> str:
    """Convierte el nombre de base en un fragmento apto para nombre de archivo."""
    chars = []
    for ch in str(value or ""):
        chars.append(ch if (ch.isalnum() or ch in ("-", "_", ".")) else "_")
    safe = "".join(chars).strip("._-")
    return safe or "base_datos"


def _windows_user_name() -> str:
    """Obtiene el usuario local de Windows sin depender de llamadas que pueden fallar en servicios."""
    return (
        os.getenv("USERNAME")
        or os.getenv("USER")
        or os.getenv("USERPROFILE", "").rstrip("\\/").split("\\")[-1]
        or ""
    )


def _short_history_text(value: str | None, limit: int = 3900) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _format_file_size(num_bytes: int | None) -> str:
    try:
        value = float(num_bytes or 0)
    except (TypeError, ValueError, OverflowError):
        value = 0.0
    units = ["B", "KB", "MB", "GB", "TB"]
    for unit in units:
        if value < 1024 or unit == units[-1]:
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024.0


def resolver_carpeta_respaldos_bd(crear: bool = True) -> str:
    """Resuelve la carpeta local de respaldos y la crea si se solicita."""
    if RESPALDOS_BD_DIR:
        backup_dir = os.path.abspath(os.path.expanduser(RESPALDOS_BD_DIR))
        if crear:
            os.makedirs(backup_dir, exist_ok=True)
        return backup_dir

    documentos = ""
    if os.name == "nt":
        # Windows permite redirigir Documentos (p. ej. a OneDrive).
        import ctypes

        ruta = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, ruta) == 0:
            documentos = ruta.value

    home = os.path.expanduser("~")
    user_profile = os.getenv("USERPROFILE") or home
    candidates = [
        documentos,
        os.path.join(user_profile, "Documents"),
        os.path.join(user_profile, "Documentos"),
        os.path.join(home, "Documents"),
        os.path.join(home, "Documentos"),
    ]

    seen = set()
    documents_dir = None
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        if os.path.isdir(candidate):
            documents_dir = candidate
            break
    if documents_dir is None:
        documents_dir = os.path.join(user_profile, "Documents")

    backup_dir = os.path.abspath(os.path.join(documents_dir, RESPALDOS_BD_FOLDER_NAME))
    if crear:
        os.makedirs(backup_dir, exist_ok=True)
    return backup_dir


def _nombre_respaldo_manual(now: datetime | None = None) -> str:
    stamp = (now or get_cdmx_now()).strftime("%d-%m-%Y_%H%M%S")
    return f"{_safe_backup_filename_part(DB_NAME)}_{stamp}.bak"


def _ruta_respaldo_manual_disponible(carpeta: str | None = None) -> str:
    backup_dir = carpeta or resolver_carpeta_respaldos_bd(crear=True)
    os.makedirs(backup_dir, exist_ok=True)
    base_path = os.path.join(backup_dir, _nombre_respaldo_manual())
    candidate = base_path
    root, ext = os.path.splitext(base_path)
    counter = 2
    while os.path.exists(candidate):
        candidate = f"{root}_{counter}{ext}"
        counter += 1
    return os.path.abspath(candidate)


def listar_respaldos_bd(carpeta: str | None = None) -> list[dict[str, Any]]:
    """Lista los archivos .bak de la carpeta local de respaldos, del mas reciente al mas antiguo."""
    backup_dir = carpeta or resolver_carpeta_respaldos_bd(crear=True)
    if not os.path.isdir(backup_dir):
        return []

    backups: list[dict[str, Any]] = []
    for entry in os.scandir(backup_dir):
        if not entry.is_file() or not entry.name.lower().endswith(".bak"):
            continue
        stat = entry.stat()
        modified = datetime.fromtimestamp(stat.st_mtime)
        backups.append(
            {
                "nombre": entry.name,
                "ruta": os.path.abspath(entry.path),
                "tamano_bytes": stat.st_size,
                "tamano_texto": _format_file_size(stat.st_size),
                "fecha_modificacion": modified,
                "fecha_modificacion_texto": modified.strftime("%d/%m/%Y %H:%M:%S"),
            }
        )
    backups.sort(key=lambda item: item["fecha_modificacion"], reverse=True)
    return backups


def abrir_carpeta_respaldos_bd() -> str:
    """Abre la carpeta local de respaldos y devuelve su ruta."""
    backup_dir = resolver_carpeta_respaldos_bd(crear=True)
    if os.name == "nt":
        os.startfile(backup_dir)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", backup_dir])
    else:
        subprocess.Popen(["xdg-open", backup_dir])
    return backup_dir


def _archivo_tarea():
    return Path(resolver_carpeta_respaldos_bd(crear=False)) / "programacion.json"


def _destino_externo(carpeta: str) -> Path:
    ruta = Path(carpeta)
    if not ruta.is_absolute() or ruta.drive.startswith("\\") or not ruta.is_dir():
        raise ValueError("Indica una carpeta existente en una unidad conectada al equipo.")
    ruta = ruta.resolve(strict=True)
    if ruta.drive.startswith("\\") or ruta == _archivo_tarea().parent.resolve():
        raise ValueError("Elige una carpeta externa distinta de la de respaldos locales.")
    return ruta


def configuracion_tarea(frecuencia=None, hora=None, externa="") -> dict[str, str]:
    configurada = False
    if frecuencia is None:
        archivo = _archivo_tarea()
        if archivo.is_file():
            previa = json.loads(archivo.read_text(encoding="utf-8"))
            frecuencia, hora, externa = previa["frecuencia"], previa["hora"], previa["externa"]
            configurada = True
        else:
            frecuencia, hora = "WEEKLY", "00:00"
    comando = f'"{sys.executable}"'
    if not getattr(sys, "frozen", False):
        lanzador = Path(__file__).resolve().parent.parent / "desktop" / "main.py"
        comando += f' "{lanzador}"'
    if sede := os.getenv("MINISUPER_SEDE"):
        from uuid import UUID

        comando += " --sede " + UUID(sede).hex
    return {
        "nombre": os.getenv("BACKUP_TASK_NAME", "").strip() or RESPALDOS_BD_TASK_NAME,
        "comando": comando + " --backup-auto",
        "horario": ("Cada día " if frecuencia == "DAILY" else "Lunes ") + hora,
        "frecuencia": frecuencia,
        "externa": externa,
        "configurada": "si" if configurada else "no",
        "dia": "MON",
        "hora": hora,
        "bandera_cli": "--backup-auto",
    }


def instalar_tarea_respaldo_automatico(frecuencia="WEEKLY", hora="00:00", externa="") -> dict[str, str]:
    if os.name != "nt":
        raise RuntimeError("La tarea automática solo está disponible en Windows.")
    if externa:
        externa = str(_destino_externo(externa))
    tarea = configuracion_tarea(frecuencia, hora, externa)
    archivo = _archivo_tarea()
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_suffix("." + uuid4().hex + ".tmp")
    try:
        temporal.write_text(json.dumps(dict(frecuencia=frecuencia, hora=hora, externa=externa)), encoding="utf-8")
        _instalar_en_windows(tarea)
        temporal.replace(archivo)
    finally:
        temporal.unlink(missing_ok=True)
    return {clave: tarea[clave] for clave in ("nombre", "comando", "horario", "externa")}


def _instalar_en_windows(tarea):
    completed = subprocess.run(
        [
            "schtasks",
            "/Create",
            "/TN",
            tarea["nombre"],
            "/TR",
            tarea["comando"],
            "/SC",
            tarea["frecuencia"],
            *(["/D", tarea["dia"]] if tarea["frecuencia"] == "WEEKLY" else []),
            "/ST",
            tarea["hora"],
            "/F",
        ],
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=45,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(detail or "Windows no pudo crear la tarea programada.")

def asegurar_tabla_historial_respaldos_bd():
    """Crea la tabla de historial de respaldos si no existe y asegura columnas basicas."""
    execute("""
        IF OBJECT_ID(N'dbo.respaldo_bd_historial', N'U') IS NULL
        BEGIN
            CREATE TABLE dbo.respaldo_bd_historial(
                id_historial INT IDENTITY(1,1) NOT NULL
                    CONSTRAINT PK_respaldo_bd_historial PRIMARY KEY,
                fecha DATETIME2(0) NOT NULL
                    CONSTRAINT DF_respaldo_bd_historial_fecha DEFAULT(SYSDATETIME()),
                operacion NVARCHAR(30) NOT NULL,
                archivo NVARCHAR(4000) NULL,
                estado NVARCHAR(30) NOT NULL,
                mensaje NVARCHAR(4000) NULL,
                base_datos NVARCHAR(128) NULL,
                usuario_windows NVARCHAR(255) NULL,
                tamano_bytes BIGINT NULL
            );
        END;

        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'fecha') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD fecha DATETIME2(0) NULL;
        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'operacion') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD operacion NVARCHAR(30) NULL;
        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'archivo') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD archivo NVARCHAR(4000) NULL;
        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'estado') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD estado NVARCHAR(30) NULL;
        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'mensaje') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD mensaje NVARCHAR(4000) NULL;
        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'base_datos') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD base_datos NVARCHAR(128) NULL;
        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'usuario_windows') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD usuario_windows NVARCHAR(255) NULL;
        IF COL_LENGTH(N'dbo.respaldo_bd_historial', N'tamano_bytes') IS NULL
            ALTER TABLE dbo.respaldo_bd_historial ADD tamano_bytes BIGINT NULL;
    """)


def registrar_historial_respaldo_bd(
    operacion: str,
    archivo: str | None,
    estado: str,
    mensaje: str | None = None,
    tamano_bytes: int | None = None,
):
    """Registra un evento de backup/restauracion en dbo.respaldo_bd_historial."""
    asegurar_tabla_historial_respaldos_bd()
    execute(
        """
        INSERT INTO dbo.respaldo_bd_historial
            (fecha, operacion, archivo, estado, mensaje, base_datos, usuario_windows, tamano_bytes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?);
    """,
        (
            get_cdmx_now_naive(),
            _short_history_text(operacion, 30),
            _short_history_text(archivo, 4000),
            _short_history_text(estado, 30),
            _short_history_text(mensaje, 4000),
            DB_NAME,
            _windows_user_name(),
            tamano_bytes,
        ),
    )


def _registrar_error_respaldo(operacion, archivo, mensaje, tamano_bytes=None):
    """El fallo del historial no debe ocultar el error de respaldo original."""
    try:
        registrar_historial_respaldo_bd(operacion, archivo, "ERROR", mensaje, tamano_bytes)
    except Exception:
        logger.exception("No se pudo registrar historial de respaldo")


def obtener_historial_respaldos_bd(limite: int = 50) -> list[dict[str, Any]]:
    """Devuelve el historial reciente de respaldos/restauraciones guardado en la base."""
    asegurar_tabla_historial_respaldos_bd()
    cols, rows = fetchall(
        """
        SELECT TOP (?)
            fecha, operacion, estado, archivo, mensaje, base_datos, usuario_windows, tamano_bytes
        FROM dbo.respaldo_bd_historial
        ORDER BY fecha DESC, id_historial DESC;
    """,
        (int(limite),),
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        data = {cols[i]: row[i] for i in range(len(cols))}
        fecha = data.get("fecha")
        if isinstance(fecha, datetime):
            fecha_texto = fecha.strftime("%d/%m/%Y %H:%M:%S")
        elif isinstance(fecha, date):
            fecha_texto = fecha.strftime("%d/%m/%Y")
        else:
            fecha_texto = str(fecha or "")
        data["fecha_texto"] = fecha_texto
        data["tamano_texto"] = _format_file_size(data.get("tamano_bytes"))
        items.append(data)
    return items


def _drain_admin_cursor(cur):
    """Consume resultsets administrativos para dejar listo el cursor."""
    while cur.nextset():
        pass


def _run_docker_command(args: list[str], timeout: int = 180) -> str:
    """Ejecuta Docker sin shell y devuelve stdout si termina correctamente."""
    try:
        completed = subprocess.run(
            ["docker"] + list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("Docker no esta instalado o no esta en el PATH.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Docker tardo demasiado en responder.") from exc

    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(detail or f"Docker termino con codigo {completed.returncode}.")
    return (completed.stdout or "").strip()


def _docker_container_available() -> bool:
    if not DB_DOCKER_CONTAINER:
        return False
    try:
        state = _run_docker_command(
            ["inspect", "-f", "{{.State.Running}}", DB_DOCKER_CONTAINER],
            timeout=15,
        )
        return state.strip().lower() == "true"
    except (RuntimeError, OSError, subprocess.SubprocessError):
        logger.info("No se usara Docker para respaldos; contenedor no disponible.")
        return False


def _container_backup_path_for(local_path: str, prefix: str = "backup") -> str:
    filename = _safe_backup_filename_part(os.path.basename(local_path))
    stamp = get_cdmx_now().strftime("%Y%m%d%H%M%S")
    return f"{DB_DOCKER_BACKUP_DIR.rstrip('/')}/{prefix}_{stamp}_{uuid4().hex}_{filename}"


def _copy_from_container(container_path: str, local_path: str):
    os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
    _run_docker_command(
        ["cp", f"{DB_DOCKER_CONTAINER}:{container_path}", os.path.abspath(local_path)],
        timeout=300,
    )


def _copy_to_container(local_path: str, container_path: str):
    _run_docker_command(
        ["cp", os.path.abspath(local_path), f"{DB_DOCKER_CONTAINER}:{container_path}"],
        timeout=300,
    )


def _remove_container_file(container_path: str):
    try:
        _run_docker_command(["exec", DB_DOCKER_CONTAINER, "rm", "-f", container_path], timeout=30)
    except Exception:
        logger.exception("No se pudo eliminar archivo temporal del contenedor: %s", container_path)


def _server_database_file_paths(cur) -> dict[str, list[str]]:
    paths: dict[str, list[str]] = {"D": [], "L": []}
    try:
        cur.execute(
            "SELECT type, physical_name FROM sys.master_files WHERE database_id = DB_ID(?) ORDER BY file_id;",
            (DB_NAME,),
        )
        for row in cur.fetchall():
            type_id = int(row[0])
            type_key = "L" if type_id == 1 else "D"
            if row[1]:
                paths.setdefault(type_key, []).append(str(row[1]))
    except Exception:
        logger.exception("No se pudieron leer rutas fisicas actuales de la base")
    return paths


def _restore_move_clauses(cur, server_backup_path: str) -> list[str]:
    """Genera clausulas MOVE para restaurar sobre las rutas actuales de la base."""
    current_paths = _server_database_file_paths(cur)
    try:
        cur.execute(f"RESTORE FILELISTONLY FROM DISK = {_sql_literal(server_backup_path)};")
        cols = [str(col[0]) for col in (cur.description or [])]
        rows = cur.fetchall()
    except Exception:
        logger.exception("No se pudo leer FILELISTONLY del respaldo")
        return []

    try:
        logical_idx = cols.index("LogicalName")
        type_idx = cols.index("Type")
    except ValueError:
        return []

    used: dict[str, int] = {"D": 0, "L": 0}
    clauses: list[str] = []
    for row in rows:
        logical_name = str(row[logical_idx])
        type_key = str(row[type_idx] or "D").upper()[:1]
        available = current_paths.get(type_key) or []
        index = used.get(type_key, 0)
        if index >= len(available):
            continue
        used[type_key] = index + 1
        clauses.append(f"MOVE {_sql_literal(logical_name)} TO {_sql_literal(available[index])}")
    return clauses


def _opciones_backup_sql() -> str:
    """Opciones del BACKUP; cifra si se configuro un certificado del servidor."""
    opciones = ["INIT", "COPY_ONLY", "CHECKSUM"]
    certificado = (os.getenv("BACKUP_ENCRYPTION_CERT") or "").strip()
    if certificado:
        opciones.append(
            f"ENCRYPTION (ALGORITHM = AES_256, SERVER CERTIFICATE = {_sql_identifier(certificado)})"
        )
    opciones.append("STATS = 10")
    return ", ".join(opciones)


def _probar_restauracion(cur, path_lit: str):
    """Restaura bajo un nombre aleatorio sin REPLACE y comprueba la integridad física y lógica."""
    nombre = "MiniSuper_verificacion_" + uuid4().hex
    ident = _sql_identifier(nombre)
    if cur.execute("SELECT DB_ID(?)", nombre).fetchval() is not None:
        raise RuntimeError("No se pudo reservar la base temporal.")
    cur.execute(f"RESTORE FILELISTONLY FROM DISK={path_lit}")
    archivos = [(r.LogicalName, r.Type) for r in cur.fetchall()]
    if not archivos or any(tipo not in ("D", "L") for _, tipo in archivos):
        raise RuntimeError("El respaldo contiene archivos no admitidos para la prueba.")
    directorios = cur.execute(
        "SELECT CAST(SERVERPROPERTY('InstanceDefaultDataPath') AS nvarchar(4000)),"
        "CAST(SERVERPROPERTY('InstanceDefaultLogPath') AS nvarchar(4000))"
    ).fetchone()
    rutas, movimientos = [], []
    for indice, (logico, tipo) in enumerate(archivos):
        base = directorios[int(tipo == "L")]
        if not base:
            raise RuntimeError("SQL Server no devolvió la carpeta de datos.")
        sep = "/" if base.startswith("/") else chr(92)
        ruta = base.rstrip(sep) + sep + nombre + f"_{indice}." + ("ldf" if tipo == "L" else "mdf")
        rutas.append(ruta)
        movimientos.append(f"MOVE {_sql_literal(logico)} TO {_sql_literal(ruta)}")
    try:
        cur.execute(f"RESTORE DATABASE {ident} FROM DISK={path_lit} WITH CHECKSUM, " + ", ".join(movimientos))
        _drain_admin_cursor(cur)
        cur.execute(f"DBCC CHECKDB ({ident}) WITH NO_INFOMSGS, ALL_ERRORMSGS, TABLERESULTS")
        while True:
            if cur.description and cur.fetchone() is not None:
                raise RuntimeError("SQL Server detectó errores en la copia restaurada.")
            if not cur.nextset():
                break
        cur.execute(f"SELECT TOP 1 id_producto FROM {ident}.dbo.producto")
        cur.fetchall()
    finally:
        # Sólo retirar la base generada aquí si todos sus archivos pertenecen a la prueba.
        actuales = {r[0] for r in cur.execute(
            "SELECT physical_name FROM sys.master_files WHERE database_id=DB_ID(?)", nombre
        ).fetchall()}
        if actuales:
            if actuales != set(rutas):
                raise RuntimeError(f"Rutas inesperadas en {nombre}. Se conservó la base para revisión.")
            cur.execute(f"DROP DATABASE {ident}")
            _drain_admin_cursor(cur)


def _ejecutar_backup_sql_server_en_ruta_servidor(server_backup_path: str, probar: bool, copia_local: str | None = None):
    db_ident = _sql_identifier(DB_NAME)
    db_lit = _sql_literal(DB_NAME)
    path_lit = _sql_literal(server_backup_path)
    conn = create_connection(database="master", autocommit=True)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(f"IF DB_ID({db_lit}) IS NULL THROW 50000, 'Database not found.', 1;")
        cur.execute(
            f"BACKUP DATABASE {db_ident} TO DISK = {path_lit} WITH {_opciones_backup_sql()};"
        )
        _drain_admin_cursor(cur)
        cur.execute(f"RESTORE VERIFYONLY FROM DISK = {path_lit};")
        _drain_admin_cursor(cur)
        if copia_local:
            _copy_from_container(server_backup_path, copia_local)
        if probar:
            _probar_restauracion(cur, path_lit)
    finally:
        try:
            if cur is not None:
                cur.close()
        except Exception:
            logger.exception("No se pudo cerrar cursor de backup")
        try:
            conn.close()
        except Exception:
            logger.exception("No se pudo cerrar conexion de backup")


def _ejecutar_backup_sql_server(backup_path: str, probar: bool):
    if _docker_container_available():
        container_path = _container_backup_path_for(backup_path, "backup")
        try:
            _ejecutar_backup_sql_server_en_ruta_servidor(container_path, probar, backup_path)
        finally:
            _remove_container_file(container_path)
        return

    _ejecutar_backup_sql_server_en_ruta_servidor(backup_path, probar)


def _crear_respaldo_bd(carpeta: str | None, operacion: str) -> dict[str, Any]:
    """Crea un respaldo .bak en la carpeta local de respaldos usando SQL Server."""
    backup_dir = carpeta or resolver_carpeta_respaldos_bd(crear=True)
    backup_path = _ruta_respaldo_manual_disponible(backup_dir)
    try:
        asegurar_tabla_historial_respaldos_bd()
        probar = operacion in ("BACKUP_AUTOMATICO", "BACKUP_ACTUALIZACION")
        _ejecutar_backup_sql_server(backup_path, probar)
        if not os.path.isfile(backup_path):
            raise RuntimeError(
                "SQL Server termino el respaldo, pero el archivo no aparece en la carpeta local. "
                f"Verifica que SQL Server pueda escribir o copiar archivos hacia: {backup_dir}"
            )
        size = os.path.getsize(backup_path)
        mensaje = "Restauración temporal y CHECKDB correctos" if probar else "Respaldo creado"
        registrar_historial_respaldo_bd(operacion, backup_path, "OK", mensaje, size)
        return {
            "ruta": backup_path,
            "nombre": os.path.basename(backup_path),
            "carpeta": backup_dir,
            "tamano_bytes": size,
        }
    except Exception as exc:
        mensaje = (
            "No se pudo crear el respaldo con SQL Server. "
            f"Verifica permisos de escritura sobre: {backup_dir}. "
            f"Detalle: {exc}"
        )
        _registrar_error_respaldo(operacion, backup_path, mensaje, None)
        raise RuntimeError(mensaje) from exc


def crear_respaldo_manual_bd(carpeta: str | None = None) -> dict[str, Any]:
    """Crea un respaldo manual .bak en la carpeta local de respaldos."""
    return _crear_respaldo_bd(carpeta, "BACKUP_MANUAL")


def antes_de_actualizar():
    return _crear_respaldo_bd(None, "BACKUP_ACTUALIZACION")


def crear_respaldo_automatico_bd(carpeta: str | None = None) -> dict[str, Any]:
    """Conserva el respaldo local incluso si falta el disco de la segunda copia."""
    resultado = _crear_respaldo_bd(carpeta, "BACKUP_AUTOMATICO")
    externa = configuracion_tarea()["externa"]
    if not externa:
        return resultado
    try:
        destino = _destino_externo(externa) / resultado["nombre"]
        temporal = destino.with_suffix("." + uuid4().hex + ".tmp")
        origen = Path(resultado["ruta"])
        try:
            with origen.open("rb") as entrada, temporal.open("xb") as salida:
                while bloque := entrada.read(1024 * 1024):
                    salida.write(bloque)
            with origen.open("rb") as entrada, temporal.open("rb") as copia:
                while bloque := entrada.read(1024 * 1024):
                    if copia.read(len(bloque)) != bloque:
                        raise OSError("La verificación de la copia externa falló.")
                if copia.read(1):
                    raise OSError("La copia externa tiene un tamaño distinto.")
            if destino.exists():
                raise FileExistsError("Ya existe un respaldo con el mismo nombre en el destino.")
            temporal.rename(destino)
        finally:
            temporal.unlink(missing_ok=True)
    except (OSError, ValueError) as exc:
        mensaje = "Respaldo local creado. No se pudo verificar la copia externa."
        _registrar_error_respaldo("COPIA_EXTERNA", externa, mensaje, None)
        raise RuntimeError(mensaje) from exc
    registrar_historial_respaldo_bd("COPIA_EXTERNA", str(destino), "OK", "Copia verificada", resultado["tamano_bytes"])
    return {**resultado, "externa": str(destino)}


def _normalizar_ruta_bak(ruta_bak: str) -> str:
    if not ruta_bak:
        raise ValueError("Debes indicar un archivo .bak para restaurar.")
    backup_path = os.path.abspath(os.path.expanduser(str(ruta_bak)))
    if not backup_path.lower().endswith(".bak"):
        raise ValueError("Solo se pueden restaurar archivos .bak.")
    if not os.path.isfile(backup_path):
        raise FileNotFoundError(f"No existe el archivo de respaldo: {backup_path}")
    return backup_path


def _ejecutar_restore_sql_server_desde_ruta_servidor(server_backup_path: str):
    db_ident = _sql_identifier(DB_NAME)
    path_lit = _sql_literal(server_backup_path)
    close_all_pool_connections()
    conn = create_connection(database="master", autocommit=True)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(f"RESTORE VERIFYONLY FROM DISK = {path_lit};")
        _drain_admin_cursor(cur)
        move_clauses = _restore_move_clauses(cur, server_backup_path)
        restore_options = ["REPLACE", "RECOVERY", "CHECKSUM"] + move_clauses + ["STATS = 10"]
        cur.execute(f"ALTER DATABASE {db_ident} SET SINGLE_USER WITH ROLLBACK IMMEDIATE;")
        try:
            cur.execute(
                f"RESTORE DATABASE {db_ident} "
                f"FROM DISK = {path_lit} "
                f"WITH {', '.join(restore_options)};"
            )
            _drain_admin_cursor(cur)
        finally:
            try:
                cur.execute(f"ALTER DATABASE {db_ident} SET MULTI_USER;")
            except Exception:
                logger.exception("No se pudo regresar la base a MULTI_USER")
    finally:
        try:
            if cur is not None:
                cur.close()
        except Exception:
            logger.exception("No se pudo cerrar cursor de restauracion")
        try:
            conn.close()
        except Exception:
            logger.exception("No se pudo cerrar conexion de restauracion")


def _ejecutar_restore_sql_server(backup_path: str):
    if _docker_container_available():
        container_path = _container_backup_path_for(backup_path, "restore")
        _copy_to_container(backup_path, container_path)
        try:
            _ejecutar_restore_sql_server_desde_ruta_servidor(container_path)
        finally:
            _remove_container_file(container_path)
        return

    _ejecutar_restore_sql_server_desde_ruta_servidor(backup_path)


def restaurar_respaldo_bd(ruta_bak: str) -> dict[str, Any]:
    """Restaura un archivo .bak sobre la base configurada usando SQL Server."""
    backup_path = _normalizar_ruta_bak(ruta_bak)
    size = os.path.getsize(backup_path)
    try:
        _ejecutar_restore_sql_server(backup_path)
        # Una restauración puede cambiar la identidad asociada a un id de empleado.
        execute("UPDATE dbo.empleado SET password_actualizada_en=SYSUTCDATETIME();")
        registrar_historial_respaldo_bd("RESTAURACION", backup_path, "OK", "Base restaurada", size)
        return {
            "ruta": backup_path,
            "nombre": os.path.basename(backup_path),
            "tamano_bytes": size,
            "base_datos": DB_NAME,
        }
    except Exception as exc:
        mensaje = (
            "No se pudo restaurar el respaldo con SQL Server. "
            "Verifica que SQL Server pueda leer el archivo .bak y que no haya sesiones activas. "
            f"Detalle: {exc}"
        )
        _registrar_error_respaldo("RESTAURACION", backup_path, mensaje, size)
        raise RuntimeError(mensaje) from exc


def ejecutar_respaldo_automatico_cli() -> int:
    """Ejecuta un respaldo automatico sin abrir la interfaz grafica."""
    try:
        wait_for_db()
        asegurar_tabla_historial_respaldos_bd()
        result = crear_respaldo_automatico_bd()
        print(f"Respaldo automatico creado: {result['ruta']}")
        return 0
    except Exception as exc:
        logger.exception("Fallo respaldo automatico")
        print(f"Error en respaldo automatico: {exc}", file=sys.stderr)
        return 1

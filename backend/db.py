from __future__ import annotations

import atexit
import logging
import threading
import time
from contextlib import closing, contextmanager
from typing import Any

import pyodbc

from backend.config import (
    DB_ENCRYPT,
    DB_NAME,
    DB_PASS,
    DB_QUERY_TIMEOUT,
    DB_RETRY_ATTEMPTS,
    DB_SERVER,
    DB_TIMEOUT,
    DB_TRUSTED_CONNECTION,
    DB_USER,
    PREFERRED_DRIVERS,
)

logger = logging.getLogger(__name__)

try:
    pyodbc.pooling = False
except Exception:
    logger.exception("No se pudo desactivar el pooling interno de ODBC")

POOL_MAX_SIZE = 5


def _available_sql_drivers() -> list[str]:
    """Devuelve los drivers ODBC instalados, normalizados como texto."""
    try:
        return [str(d).strip() for d in pyodbc.drivers() if str(d).strip()]
    except Exception:
        logger.exception("No se pudieron leer los drivers ODBC instalados")
        return []


def _candidate_sql_drivers() -> list[str]:
    """Elige solo drivers instalados y mantiene fallback para instalaciones antiguas."""
    installed = _available_sql_drivers()
    installed_by_lower = {d.lower(): d for d in installed}
    candidates: list[str] = []

    for preferred in PREFERRED_DRIVERS:
        if not preferred:
            continue
        real_name = installed_by_lower.get(str(preferred).strip().lower())
        if real_name and real_name not in candidates:
            candidates.append(real_name)

    for driver in installed:
        low = driver.lower()
        if "sql server" in low and driver not in candidates:
            candidates.append(driver)

    if not candidates:
        for preferred in PREFERRED_DRIVERS:
            if preferred and preferred not in candidates:
                candidates.append(preferred)
    return candidates


def _driver_supports_modern_options(driver: str) -> bool:
    """Evita parámetros no soportados por el driver legacy 'SQL Server'."""
    low = str(driver or "").lower()
    return "odbc driver" in low or "native client" in low


def _build_conn_str(driver: str, database: str | None = None) -> str:
    """Arma la cadena de conexión ODBC para SQL Server con base en los parámetros actuales."""
    target_database = database or DB_NAME
    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={DB_SERVER}",
        f"DATABASE={target_database}",
    ]

    if DB_TRUSTED_CONNECTION:
        parts.append("Trusted_Connection=Yes")
    else:
        parts.append(f"UID={DB_USER}")
        parts.append(f"PWD={DB_PASS}")

    if _driver_supports_modern_options(driver):
        parts.append(f"Encrypt={DB_ENCRYPT}")
        parts.append("TrustServerCertificate=Yes")

    parts.append("MARS_Connection=Yes")
    return ";".join(parts) + ";"


class DatabaseUnavailable(RuntimeError):
    """La base no está disponible para atender la solicitud."""


class _TransientLoginError(DatabaseUnavailable):
    """Fallo de transporte antes de iniciar una transacción."""


def create_connection(
    database: str | None = None,
    autocommit: bool = False,
    *,
    attempts: int = DB_RETRY_ATTEMPTS,
    timeout: int = DB_TIMEOUT,
):
    """Reintenta solo la apertura, antes de entregar la conexión para ejecutar SQL."""
    target_database = database or DB_NAME
    for drv in _candidate_sql_drivers():
        for attempt in range(1, attempts + 1):
            try:
                conn = pyodbc.connect(
                    _build_conn_str(drv, target_database),
                    timeout=timeout,
                    autocommit=autocommit,
                )
            except pyodbc.Error as exc:
                state = exc.args[0] if exc.args else ""
                if state in {"IM002", "IM003"}:
                    # Sólo buscar otro controlador si Windows no puede cargar éste.
                    break
                message = f"No se pudo conectar a SQL Server con {drv} ({state})."
                if state not in {"08001", "08S01", "HYT00", "HYT01"}:
                    raise DatabaseUnavailable(message) from exc
                if attempt == attempts:
                    raise _TransientLoginError(message) from exc
                logger.warning(
                    "Conexión SQL interrumpida (%s). Reintentando con %s (%s/%s)",
                    state,
                    drv,
                    attempt + 1,
                    attempts,
                )
                time.sleep(min(0.25 * attempt, 1.0))
                continue
            try:
                conn.timeout = DB_QUERY_TIMEOUT
            except Exception:
                _close(conn)
                raise
            logger.info("Conexion SQL Server creada con driver %s y base %s", drv, target_database)
            return conn
    raise RuntimeError(
        "No se pudo cargar un controlador ODBC para SQL Server. "
        "Instala Microsoft ODBC Driver 17 o 18 for SQL Server y vuelve a abrir el sistema."
    )


def wait_for_db(retries: int = 15, delay: float = 3.0):
    """Espera a que SQL Server (Docker) esté listo antes de continuar."""
    for intento in range(1, retries + 1):
        try:
            conn = create_connection(attempts=1)
            conn.close()
            logger.info("Base de datos lista en intento %d", intento)
            return
        except (RuntimeError, pyodbc.Error) as e:
            causa = e.__cause__ or e
            # Al arrancar, SQL Server puede aceptar conexiones antes de recuperar
            # la base solicitada. ODBC devuelve 28000 con 18456 y 4060 juntos.
            if causa.args[:1] == ("28000",) and "(4060)" not in str(causa):
                raise
            logger.warning("BD no disponible (intento %d/%d): %s", intento, retries, e)
            if intento < retries:
                time.sleep(delay)
    raise RuntimeError(
        f"No se pudo conectar a SQL Server después de {retries} intentos.\n"
        "Verifica que Docker esté corriendo y el contenedor de SQL Server esté activo."
    )


def _close(conn):
    try:
        conn.close()
    except Exception:
        logger.exception("No se pudo cerrar la conexión SQL")


class _ConnectionPool:
    """Limita las sesiones activas e inactivas y evita aperturas simultáneas."""

    def __init__(self, limit: int):
        self.limit = limit
        self._ready = threading.Condition()
        self._idle: list[Any] = []
        self._size = 0
        self._opening = False

    def acquire(self, *, probe: bool = False):
        deadline = time.monotonic() + (2 if probe else DB_TIMEOUT * DB_RETRY_ATTEMPTS + 1)
        expand = True

        def available() -> bool:
            return bool(self._idle) or (
                not self._opening and self._size < self.limit and (expand or not self._size)
            )

        while True:
            with self._ready:
                if not self._ready.wait_for(available, timeout=deadline - time.monotonic()):
                    raise DatabaseUnavailable("Todas las conexiones a SQL Server están ocupadas.")
                if not self._idle:
                    self._opening = True
                    # Una consulta breve del panel suele devolver su sesión antes
                    # de que se complete un nuevo inicio de sesión en Docker.
                    if self._size:
                        self._ready.wait_for(lambda: self._idle or not self._size, timeout=0.05)
                    if self._idle:
                        self._opening = False
                        self._ready.notify()
                extra = self._size > 0
                conn = self._idle.pop() if self._idle else None
            if conn is None:
                try:
                    return self._open(extra or probe)
                except _TransientLoginError:
                    if not extra or probe:
                        raise
                    logger.warning("No se pudo ampliar el pool SQL. Se reutilizará una sesión.")
                    expand = False
                    continue
            try:
                with closing(conn.cursor()) as cur:
                    cur.execute("SELECT 1")
                return conn
            except pyodbc.Error:
                self.discard(conn)
            except BaseException:
                self.discard(conn)
                raise

    def _open(self, quick: bool):
        # Una apertura opcional no debe consumir los reintentos de la conexión inicial.
        conn = None
        try:
            conn = create_connection(attempts=1, timeout=1) if quick else create_connection()
            return conn
        finally:
            with self._ready:
                if conn is not None:
                    self._size += 1
                self._opening = False
                self._ready.notify_all()

    def release(self, conn):
        with self._ready:
            self._idle.append(conn)
            self._ready.notify()

    def discard(self, conn):
        _close(conn)
        with self._ready:
            self._size -= 1
            self._ready.notify()

    def close_idle(self):
        with self._ready:
            idle, self._idle = self._idle, []
        for conn in idle:
            self.discard(conn)


_connection_pool = _ConnectionPool(POOL_MAX_SIZE)


@contextmanager
def sql_cursor(commit: bool = False, *, probe: bool = False):
    """Una transacción por operación. Nunca reutiliza una conexión con cambios pendientes."""
    conn = _connection_pool.acquire(probe=probe)
    try:
        with closing(conn.cursor()) as cur:
            yield cur
        if commit:
            conn.commit()
        else:
            conn.rollback()
    except BaseException as exc:
        try:
            conn.rollback()
        except Exception:
            if not probe:
                logger.exception("Falló la reversión de la transacción")
        _connection_pool.discard(conn)
        if isinstance(exc, pyodbc.Error) and exc.args[:1] == ("08S01",):
            raise DatabaseUnavailable("Se perdió la conexión con SQL Server.") from exc
        raise
    _connection_pool.release(conn)


def close_all_pool_connections():
    """Cierra las conexiones inactivas sin interrumpir las operaciones en curso."""
    _connection_pool.close_idle()


atexit.register(close_all_pool_connections)

TRANSIENT_DB_ERROR_MARKERS = (
    "08s01",
    "40001",
    "communication link failure",
    "connection is busy",
    "connection reset",
    "connection timeout",
    "deadlock",
    "login timeout",
    "network-related",
    "server is not found",
    "tcp provider",
    "timeout expired",
    "timed out",
)


def is_transient_db_error(exc: Exception) -> bool:
    """Detecta fallos transitorios de lectura por estado SQL o mensaje del controlador."""
    detail = str(exc).lower()
    return any(marker in detail for marker in TRANSIENT_DB_ERROR_MARKERS)


def _retry_read(operation_name: str, callback):
    """Ejecuta una operacion SQL con reintento corto ante fallas transitorias."""
    last_exc = None
    for attempt in range(1, DB_RETRY_ATTEMPTS + 1):
        try:
            return callback()
        except (pyodbc.Error, DatabaseUnavailable) as exc:
            last_exc = exc
            if isinstance(exc, DatabaseUnavailable):
                if not isinstance(exc.__cause__, pyodbc.Error) or exc.__cause__.args[:1] != (
                    "08S01",
                ):
                    raise
            elif not is_transient_db_error(exc):
                raise
            if attempt >= DB_RETRY_ATTEMPTS:
                raise
            logger.warning(
                "Operacion SQL '%s' fallo de forma transitoria (%s/%s): %s",
                operation_name,
                attempt,
                DB_RETRY_ATTEMPTS,
                exc,
            )
            time.sleep(min(0.5 * attempt, 2.0))
    raise last_exc


def advance_to_resultset(cur) -> bool:
    """Avanza al siguiente resultset cuando un procedimiento o consulta devuelve varios conjuntos de resultados."""
    while not cur.description:
        if not cur.nextset():
            return False
    return True


def filas_como_dict(columnas, filas) -> list[dict[str, Any]]:
    return [dict(zip(columnas, fila)) for fila in filas]


def registros(cur, sql: str | None = None, *params) -> list[dict[str, Any]]:
    """Lee en el cursor actual para mantener la transacción y los tipos de SQL Server."""
    if sql is not None:
        cur.execute(sql, *params)
    return filas_como_dict([col[0] for col in cur.description], cur.fetchall())


def fetchall(sql: str, params=()) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Ejecuta una consulta y devuelve todas las filas resultantes."""

    def _run():
        with sql_cursor() as cur:
            cur.execute(sql, params)
            if not advance_to_resultset(cur):
                return [], []
            cols = [c[0] for c in cur.description] if cur.description else []
            rows = cur.fetchall()
            return cols, rows

    return _retry_read("fetchall", _run)


def fetchone(sql: str, params=()):
    """Ejecuta una consulta y devuelve una sola fila."""

    def _run():
        with sql_cursor() as cur:
            cur.execute(sql, params)
            if not advance_to_resultset(cur):
                return None
            return cur.fetchone()

    return _retry_read("fetchone", _run)


def execute(sql: str, params=()) -> int:
    """No reintentar una escritura si se pierde la confirmación del servidor."""
    with sql_cursor(commit=True) as cur:
        cur.execute(sql, params)
        return cur.rowcount


def try_db_fetchall(candidates: list[tuple[str, tuple]]) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Intenta varias consultas y devuelve la primera que funcione correctamente."""
    last_error = None
    for sql, params in candidates:
        try:
            return fetchall(sql, params)
        except Exception as e:
            last_error = e
            logger.exception("Consulta candidata falló")
    raise last_error or RuntimeError("No se pudo ejecutar ninguna consulta candidata.")


def fetch_first_working(
    candidates: list[tuple[str, tuple]], default_cols: list[str] | None = None
) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Prueba diferentes consultas candidatas y regresa la primera con resultado válido."""
    try:
        return try_db_fetchall(candidates)
    except Exception:
        logger.exception("Todas las consultas candidatas fallaron")
        return default_cols or [], []

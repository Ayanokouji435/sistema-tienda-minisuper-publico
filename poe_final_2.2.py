# Código propio del titular del proyecto (legado interno). No es software de terceros.
import sys,os,json,queue,atexit,logging,subprocess,time
from datetime import date, datetime, timedelta, timezone
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import bcrypt, pyodbc
from PyQt5.QtWidgets import *
from dotenv import load_dotenv
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.utils import get_column_letter
from PyQt5.QtCore import Qt, QDate, QTimer, QThread, pyqtSignal, QSize, QSizeF, QStandardPaths
from PyQt5.QtPrintSupport import QPrinter, QPrintDialog, QPrinterInfo, QPrintPreviewDialog
from PyQt5.QtGui import QTextDocument, QPainter, QColor, QPen, QBrush, QPixmap, QImage, QIcon
from PyQt5.QtSvg import QSvgRenderer

# BASE DE DATOS
load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))

def env_int(name: str, default: int, minimum: Optional[int] = None) -> int:
    """Lee enteros de .env con valor seguro si vienen vacios o invalidos."""
    try:
        value = int(str(os.getenv(name, str(default)) or str(default)).strip())
    except Exception:
        value = default
    if minimum is not None:
        value = max(minimum, value)
    return value

DB_SERVER = os.getenv("DB_SERVER", "127.0.0.1,1433")
DB_NAME = os.getenv("DB_NAME", "Gestion_completa_2")
DB_USER = os.getenv("DB_USER", "sa")
DB_PASS = os.getenv("DB_PASS", "")  # ⚠️ No dejar contraseña por defecto en producción
DB_DRIVER = (os.getenv("DB_DRIVER", "") or "").strip()
DB_TRUSTED_CONNECTION = (os.getenv("DB_TRUSTED_CONNECTION", "0") or "0").strip().lower() in {"1", "true", "yes", "si", "sí"}
DB_ENCRYPT = (os.getenv("DB_ENCRYPT", "no") or "no").strip()
DB_TIMEOUT = str(env_int("DB_TIMEOUT", 5, minimum=1))
DB_QUERY_TIMEOUT = env_int("DB_QUERY_TIMEOUT", 30, minimum=5)
DB_RETRY_ATTEMPTS = env_int("DB_RETRY_ATTEMPTS", 2, minimum=1)
APP_MAINTENANCE_INTERVAL_MIN = env_int("APP_MAINTENANCE_INTERVAL_MIN", 30, minimum=5)
DB_DOCKER_CONTAINER = (os.getenv("DB_DOCKER_CONTAINER", "sqlserver_local") or "").strip()
DB_DOCKER_BACKUP_DIR = (os.getenv("DB_DOCKER_BACKUP_DIR", "/var/opt/mssql/data") or "/var/opt/mssql/data").strip()
RESPALDOS_BD_DIR = (os.getenv("RESPALDOS_BD_DIR", "") or "").strip()

# Se agregan drivers legacy porque en varias computadoras Windows solo aparece
# "SQL Server" en pyodbc.drivers(); sin este fallback aparece el error IM002.
PREFERRED_DRIVERS = [d for d in [
    DB_DRIVER,
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "SQL Server Native Client 11.0",
    "SQL Server Native Client 10.0",
    "SQL Server",
] if d]

logging.basicConfig(
    filename="sistema_tienda.log",
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger(__name__)

try:
    pyodbc.pooling = False
except Exception:
    logger.exception("No se pudo desactivar el pooling interno de ODBC")

APP_TITLE = "Mini Super Doña Delfi Y Don Martin"
LOGO_FILENAME = "icono.svg"
FALLBACK_LOGO_PATH = os.path.join(os.path.expanduser("~"), "Downloads", "sistema_tienda_codigo", "icono.svg")
_LOGO_PATH_CACHE: Optional[str] = None
_LOGO_PIXMAP_CACHE: Optional[QPixmap] = None
_BLENDED_LOGO_CACHE: Dict[str, QPixmap] = {}
SCHEMA_BOOTSTRAP_VERSION = "2026-05-11-v6-tablas-base-ticket-lector"
THERMAL_PRINTER_HINTS = (
    "pos", "80", "58", "ticket", "receipt", "thermal", "termica", "termica",
    "epson", "xprinter", "gprinter", "zjiang", "sprt", "star", "bixolon",
)
try:
    CDMX_TZ = ZoneInfo("America/Mexico_City")
except Exception:
    CDMX_TZ = timezone(timedelta(hours=-6))

# =====================================================================================
# FECHA, HORA, LOGOTIPO Y ARRANQUE DEL SISTEMA
# =====================================================================================
def get_cdmx_now() -> datetime:
    """Devuelve la fecha y hora actual en la zona horaria de Ciudad de México."""
    return datetime.now(CDMX_TZ)

def get_cdmx_now_naive() -> datetime:
    """Devuelve la fecha y hora CDMX sin información de zona para guardado o compatibilidad con SQL."""
    now = get_cdmx_now()
    return now.replace(tzinfo=None)

def resolve_logo_path() -> Optional[str]:
    """Localiza la ruta válida del logotipo principal intentando varias ubicaciones."""
    global _LOGO_PATH_CACHE
    if _LOGO_PATH_CACHE is not None:
        return _LOGO_PATH_CACHE
    candidates = []
    try:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), LOGO_FILENAME))
    except Exception:
        pass
    try:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), LOGO_FILENAME))
    except Exception:
        pass
    candidates.append(FALLBACK_LOGO_PATH)
    seen = set()
    for path in candidates:
        if not path or path in seen:
            continue
        seen.add(path)
        if os.path.exists(path):
            _LOGO_PATH_CACHE = path
            return _LOGO_PATH_CACHE
    _LOGO_PATH_CACHE = None
    return None

def _render_svg_pixmap(path: str, size: int = 1024) -> Optional[QPixmap]:
    """Renderiza un archivo SVG como QPixmap de tamaño fijo usando QSvgRenderer."""
    try:
        renderer = QSvgRenderer(path)
        if not renderer.isValid():
            return None
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        renderer.render(painter)
        painter.end()
        return pix if not pix.isNull() else None
    except Exception:
        logger.exception("No se pudo renderizar SVG: %s", path)
        return None


def _get_logo_pixmap() -> Optional[QPixmap]:
    """Carga el logotipo como QPixmap y lo mantiene en caché para mejorar el rendimiento."""
    global _LOGO_PIXMAP_CACHE
    if _LOGO_PIXMAP_CACHE is not None and not _LOGO_PIXMAP_CACHE.isNull():
        return _LOGO_PIXMAP_CACHE
    logo_path = resolve_logo_path()
    if not logo_path:
        return None
    if logo_path.lower().endswith(".svg"):
        pix = _render_svg_pixmap(logo_path)
    else:
        pix = QPixmap(logo_path)
    if pix is None or pix.isNull():
        return None
    _LOGO_PIXMAP_CACHE = pix
    return _LOGO_PIXMAP_CACHE

def _blend_logo_background(pixmap: QPixmap, tolerance: int = 28) -> QPixmap:
    """Fusiona el fondo del logotipo con el color del tema para que la imagen se vea integrada en la interfaz."""
    if pixmap.isNull():
        return pixmap
    cache_key = f"{pixmap.cacheKey()}::{tolerance}::{DARK_FIELD}"
    cached = _BLENDED_LOGO_CACHE.get(cache_key)
    if cached is not None and not cached.isNull():
        return cached
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    bg = QColor(DARK_FIELD)
    for y in range(image.height()):
        for x in range(image.width()):
            pixel = image.pixelColor(x, y)
            if pixel.alpha() == 0:
                continue
            if (abs(pixel.red() - bg.red()) <= tolerance and
                abs(pixel.green() - bg.green()) <= tolerance and
                abs(pixel.blue() - bg.blue()) <= tolerance):
                pixel.setAlpha(0)
                image.setPixelColor(x, y, pixel)
    blended = QPixmap.fromImage(image)
    _BLENDED_LOGO_CACHE[cache_key] = blended
    return blended

def build_logo_label(height: int = 160, width: Optional[int] = None, center: bool = True) -> QLabel:
    """Construye un QLabel listo para mostrar el logotipo con tamaño, alineación y estilos consistentes."""
    lbl = QLabel()
    lbl.setObjectName("brandLogo")
    lbl.setStyleSheet("background: transparent; border: none;")
    if center:
        lbl.setAlignment(Qt.AlignCenter)
    pix = _get_logo_pixmap()
    if pix and not pix.isNull():
        pix = _blend_logo_background(pix)
        if width:
            scaled = pix.scaled(width, height, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            scaled = pix.scaledToHeight(height, Qt.SmoothTransformation)
        lbl.setPixmap(scaled)
        lbl.setMinimumHeight(height)
        return lbl
    lbl.setText("LOGO")
    lbl.setMinimumHeight(height)
    lbl.setStyleSheet(f"font-size:14px; font-weight:700; color:{DARK_TEXT}; border:1px dashed {DARK_BORDER}; border-radius:10px; padding:10px;")
    return lbl


def _available_screen_geometry(widget: Optional[QWidget] = None):
    """Obtiene el area visible del monitor disponible para una ventana."""
    app = QApplication.instance()
    screen = None
    try:
        if widget is not None and widget.screen() is not None:
            screen = widget.screen()
    except Exception:
        screen = None
    if screen is None and app is not None and widget is not None:
        try:
            center_point = widget.mapToGlobal(widget.rect().center())
            screen = app.screenAt(center_point)
        except Exception:
            screen = None
    if screen is None and app is not None:
        try:
            screen = app.primaryScreen()
        except Exception:
            screen = None
    return screen.availableGeometry() if screen is not None else None


def center_window_on_screen(window: Optional[QWidget]):
    """Centra una ventana dentro del area visible del monitor."""
    if window is None:
        return
    geometry = _available_screen_geometry(window)
    if geometry is None:
        return
    frame = window.frameGeometry()
    frame.moveCenter(geometry.center())
    top_left = frame.topLeft()
    x = max(geometry.left(), min(top_left.x(), geometry.right() - frame.width() + 1))
    y = max(geometry.top(), min(top_left.y(), geometry.bottom() - frame.height() + 1))
    window.move(x, y)


def fit_window_to_screen(window: Optional[QWidget], width_ratio: float = 0.92, height_ratio: float = 0.90, min_width: int = 1000, min_height: int = 680):
    """Redimensiona y centra una ventana para que quede bien acomodada en pantalla."""
    if window is None:
        return
    geometry = _available_screen_geometry(window)
    if geometry is None:
        return
    target_w = min(geometry.width(), max(min_width, int(geometry.width() * width_ratio)))
    target_h = min(geometry.height(), max(min_height, int(geometry.height() * height_ratio)))
    window.resize(target_w, target_h)
    center_window_on_screen(window)


class AdaptiveStackedWidget(QStackedWidget):
    """QStackedWidget que calcula el tamaño usando la vista actual y evita mínimos gigantes."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentChanged.connect(lambda *_: self.updateGeometry())
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    @staticmethod
    def _clamp_hint(hint: QSize, max_width: int, max_height: int, min_width: int, min_height: int) -> QSize:
        if hint is None or not hint.isValid():
            return QSize(min_width, min_height)
        width = max(min_width, min(hint.width(), max_width))
        height = max(min_height, min(hint.height(), max_height))
        return QSize(width, height)

    def sizeHint(self) -> QSize:
        current = self.currentWidget()
        if current is not None:
            return self._clamp_hint(current.sizeHint(), 1500, 940, 720, 460)
        return self._clamp_hint(super().sizeHint(), 1500, 940, 720, 460)

    def minimumSizeHint(self) -> QSize:
        current = self.currentWidget()
        if current is not None:
            return self._clamp_hint(current.minimumSizeHint(), 1120, 760, 640, 420)
        return self._clamp_hint(super().minimumSizeHint(), 1120, 760, 640, 420)

def schema_seems_ready() -> bool:
    """Realiza una validación rápida para confirmar que el esquema mínimo de la base de datos está disponible."""
    try:
        row = db_fetchone("""
            SELECT CASE WHEN
                OBJECT_ID('dbo.empleado','U') IS NOT NULL AND
                OBJECT_ID('dbo.producto','U') IS NOT NULL AND
                OBJECT_ID('dbo.venta','U') IS NOT NULL AND
                OBJECT_ID('dbo.app_config','U') IS NOT NULL AND
                COL_LENGTH('dbo.empleado','password_hash') IS NOT NULL AND
                OBJECT_ID('dbo.v_movimientos_inventario','V') IS NOT NULL AND
                OBJECT_ID('dbo.sp_crear_venta_json','P') IS NOT NULL
            THEN 1 ELSE 0 END;
        """)
        return bool(row and row[0])
    except Exception:
        logger.exception("No se pudo validar el estado rápido del esquema")
        return False

def set_app_setting(key: str, value: Optional[str]):
    """Guarda una configuración de aplicación en la tabla app_config."""
    payload = None if value is None else str(value)
    with get_db_cursor(commit=True) as (_, cur):
        cur.execute("""
            IF OBJECT_ID('dbo.app_config','U') IS NULL
                CREATE TABLE dbo.app_config(
                    clave VARCHAR(100) NOT NULL PRIMARY KEY,
                    valor NVARCHAR(2000) NULL,
                    actualizado_en DATETIME2 NOT NULL CONSTRAINT DF_app_config_actualizado DEFAULT(SYSDATETIME())
                );
            IF EXISTS (SELECT 1 FROM dbo.app_config WHERE clave=?)
                UPDATE dbo.app_config
                   SET valor=?, actualizado_en=SYSDATETIME()
                 WHERE clave=?;
            ELSE
                INSERT INTO dbo.app_config(clave, valor) VALUES(?, ?);
        """, (key, payload, key, key, payload))


def ensure_schema_if_needed():
    """Prepara ajustes ligeros que no modifican el esquema principal del sistema."""
    try:
        asegurar_tabla_historial_respaldos_bd()
        logger.info("Tabla de historial de respaldos verificada.")
    except Exception:
        logger.exception("No se pudo preparar historial de respaldos")
    logger.info("Bootstrap de esquema omitido por configuracion local.")
    return


# =====================================================================================
# COMPONENTES REUTILIZABLES DE INTERFAZ
# =====================================================================================



def build_submenu_header(title_label: QLabel, logo_height: int = 160, logo_width: Optional[int] = 270) -> QWidget:
    """Construye el encabezado estándar para submenús con título y soporte visual."""
    wrap = QWidget()
    row = QHBoxLayout(wrap)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    row.addWidget(title_label, 1, Qt.AlignVCenter | Qt.AlignLeft)
    row.addStretch()
    row.addWidget(build_logo_label(height=logo_height, width=logo_width, center=True), 0, Qt.AlignTop | Qt.AlignRight)
    return wrap

POOL_MAX_SIZE = 5
_connection_pool = queue.LifoQueue(maxsize=POOL_MAX_SIZE)


# =====================================================================================
# CONEXIÓN, POOL Y ACCESO A DATOS
# =====================================================================================
def _available_sql_drivers() -> List[str]:
    """Devuelve los drivers ODBC instalados, normalizados como texto."""
    try:
        return [str(d).strip() for d in pyodbc.drivers() if str(d).strip()]
    except Exception:
        logger.exception("No se pudieron leer los drivers ODBC instalados")
        return []


def _candidate_sql_drivers() -> List[str]:
    """Elige solo drivers instalados y mantiene fallback para instalaciones antiguas."""
    installed = _available_sql_drivers()
    installed_by_lower = {d.lower(): d for d in installed}
    candidates: List[str] = []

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


def _build_conn_str(driver: str, database: Optional[str] = None) -> str:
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

    parts.append(f"Connection Timeout={DB_TIMEOUT}")
    parts.append("MARS_Connection=Yes")
    return ";".join(parts) + ";"


def _create_new_connection(database: Optional[str] = None, autocommit: bool = False):
    """Abre una nueva conexión real hacia SQL Server probando drivers disponibles."""
    last = None
    attempted: List[str] = []
    target_database = database or DB_NAME
    for drv in _candidate_sql_drivers():
        attempted.append(drv)
        try:
            conn = pyodbc.connect(_build_conn_str(drv, target_database))
            conn.autocommit = autocommit
            try:
                conn.timeout = DB_QUERY_TIMEOUT
            except Exception:
                logger.exception("No se pudo aplicar timeout de consulta SQL")
            logger.info("Conexion SQL Server creada con driver %s y base %s", drv, target_database)
            return conn
        except Exception as e:
            last = e
            logger.exception("Falló conexión con driver %s", drv)

    installed = _available_sql_drivers()
    if not installed:
        raise RuntimeError(
            "No se encontró ningún driver ODBC instalado para SQL Server. "
            "Instala Microsoft ODBC Driver 17 o 18 for SQL Server y vuelve a abrir el sistema."
        )

    raise RuntimeError(
        "No se pudo conectar a SQL Server.\n"
        f"Servidor configurado: {DB_SERVER}\n"
        f"Base de datos: {target_database}\n"
        f"Drivers intentados: {attempted}\n"
        f"Drivers instalados: {installed}\n"
        f"Último error: {last}"
    )


def wait_for_db(retries: int = 15, delay: float = 3.0):
    """Espera a que SQL Server (Docker) esté listo antes de continuar."""
    for intento in range(1, retries + 1):
        try:
            conn = _create_new_connection()
            conn.close()
            logger.info("Base de datos lista en intento %d", intento)
            return
        except Exception as e:
            logger.warning("BD no disponible (intento %d/%d): %s", intento, retries, e)
            if intento < retries:
                time.sleep(delay)
    raise RuntimeError(
        f"No se pudo conectar a SQL Server después de {retries} intentos.\n"
        "Verifica que Docker esté corriendo y el contenedor de SQL Server esté activo."
    )


def db_conn():
    """Obtiene una conexión reutilizable desde el pool interno."""
    try:
        conn = _connection_pool.get_nowait()
        try:
            cur = conn.cursor()
            try:
                cur.execute("SELECT 1")
            finally:
                cur.close()
        except Exception:
            try:
                conn.close()
            except Exception:
                logger.exception("No se pudo cerrar conexión inválida del pool")
            conn = _create_new_connection()
        return conn
    except queue.Empty:
        return _create_new_connection()


def release_db_conn(conn):
    """Devuelve una conexión al pool para su posible reutilización."""
    if conn is None:
        return
    try:
        _connection_pool.put_nowait(conn)
    except queue.Full:
        try:
            conn.close()
        except Exception:
            logger.exception("No se pudo cerrar conexión excedente del pool")


def close_db_conn(conn, reason: str = ""):
    """Cierra una conexion que ya no debe volver al pool."""
    if conn is None:
        return
    try:
        conn.close()
    except Exception:
        logger.exception("No se pudo cerrar conexion SQL descartada %s", reason)


@contextmanager
def get_db_cursor(commit: bool = False):
    """Entrega un cursor administrado mediante contexto para ejecutar consultas con o sin commit."""
    conn = db_conn()
    cur = None
    reusable = True
    try:
        cur = conn.cursor()
        yield conn, cur
        if commit:
            conn.commit()
    except Exception:
        reusable = False
        try:
            conn.rollback()
        except Exception:
            logger.exception("No se pudo hacer rollback")
        raise
    finally:
        if cur is not None:
            try:
                cur.close()
            except Exception:
                logger.exception("No se pudo cerrar cursor")
        if reusable:
            release_db_conn(conn)
        else:
            close_db_conn(conn, "despues de error")


def close_all_pool_connections():
    """Cierra todas las conexiones vivas del pool al finalizar la aplicación."""
    while not _connection_pool.empty():
        try:
            conn = _connection_pool.get_nowait()
            conn.close()
        except Exception:
            logger.exception("No se pudo cerrar conexión del pool al salir")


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
    """Detecta errores SQL que conviene reintentar despues de limpiar el pool."""
    detail = str(exc).lower()
    return any(marker in detail for marker in TRANSIENT_DB_ERROR_MARKERS)


def run_db_operation(operation_name: str, callback):
    """Ejecuta una operacion SQL con reintento corto ante fallas transitorias."""
    last_exc = None
    for attempt in range(1, DB_RETRY_ATTEMPTS + 1):
        try:
            return callback()
        except Exception as exc:
            last_exc = exc
            if attempt >= DB_RETRY_ATTEMPTS or not is_transient_db_error(exc):
                raise
            logger.warning(
                "Operacion SQL '%s' fallo de forma transitoria (%s/%s): %s",
                operation_name,
                attempt,
                DB_RETRY_ATTEMPTS,
                exc,
            )
            close_all_pool_connections()
            time.sleep(min(0.5 * attempt, 2.0))
    raise last_exc


def install_runtime_health_checks(app):
    """Activa limpieza periodica para jornadas largas sin reiniciar la app."""
    try:
        app.aboutToQuit.connect(close_all_pool_connections)
    except Exception:
        logger.exception("No se pudo conectar limpieza al cierre de la app")

    timer = QTimer(app)
    timer.setInterval(APP_MAINTENANCE_INTERVAL_MIN * 60 * 1000)
    timer.timeout.connect(lambda: (
        logger.info("Mantenimiento: cerrando conexiones SQL inactivas"),
        close_all_pool_connections(),
    ))
    timer.start()
    app._runtime_health_timer = timer
    return timer


def _advance_to_resultset(cur) -> bool:
    """Avanza al siguiente resultset cuando un procedimiento o consulta devuelve varios conjuntos de resultados."""
    try:
        if getattr(cur, 'description', None):
            return True
    except Exception:
        pass
    try:
        while cur.nextset():
            if getattr(cur, 'description', None):
                return True
    except Exception:
        pass
    return bool(getattr(cur, 'description', None))


def db_fetchall(sql: str, params=()) -> Tuple[List[str], List[Tuple[Any, ...]]]:
    """Ejecuta una consulta y devuelve todas las filas resultantes."""
    def _run():
        with get_db_cursor() as (_, cur):
            cur.execute(sql, params)
            if not _advance_to_resultset(cur):
                return [], []
            cols = [c[0] for c in cur.description] if cur.description else []
            rows = cur.fetchall()
            return cols, rows
    return run_db_operation("fetchall", _run)


def db_fetchone(sql: str, params=()):
    """Ejecuta una consulta y devuelve una sola fila."""
    def _run():
        with get_db_cursor() as (_, cur):
            cur.execute(sql, params)
            if not _advance_to_resultset(cur):
                return None
            return cur.fetchone()
    return run_db_operation("fetchone", _run)


def db_execute(sql: str, params=()) -> int:
    """Ejecuta instrucciones SQL que no requieren retorno principal de filas."""
    def _run():
        with get_db_cursor(commit=True) as (_, cur):
            cur.execute(sql, params)
            logger.info("db_execute OK: %s", sql.splitlines()[0][:120])
            return cur.rowcount
    return run_db_operation("execute", _run)


def db_exec_sp_return_one(sql_exec: str, params=()):
    """Ejecuta un procedimiento almacenado y devuelve un único registro útil."""
    def _run():
        with get_db_cursor(commit=True) as (_, cur):
            cur.execute(sql_exec, params)
            if not _advance_to_resultset(cur):
                return None
            row = cur.fetchone()
            logger.info("SP ejecutado OK: %s", sql_exec.splitlines()[0][:120])
            return row
    return run_db_operation("stored_procedure", _run)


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


def _short_history_text(value: Optional[str], limit: int = 3900) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _format_file_size(num_bytes: Optional[int]) -> str:
    try:
        value = float(num_bytes or 0)
    except Exception:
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

    qt_documents = ""
    try:
        qt_documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    except Exception:
        qt_documents = ""

    home = os.path.expanduser("~")
    user_profile = os.getenv("USERPROFILE") or home
    candidates = [
        qt_documents,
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
        documents_dir = candidates[0]

    backup_dir = os.path.abspath(os.path.join(documents_dir, RESPALDOS_BD_FOLDER_NAME))
    if crear:
        os.makedirs(backup_dir, exist_ok=True)
    return backup_dir


def _nombre_respaldo_manual(now: Optional[datetime] = None) -> str:
    stamp = (now or get_cdmx_now()).strftime("%d-%m-%Y_%H%M%S")
    return f"{_safe_backup_filename_part(DB_NAME)}_{stamp}.bak"


def _ruta_respaldo_manual_disponible(carpeta: Optional[str] = None) -> str:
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


def listar_respaldos_bd(carpeta: Optional[str] = None) -> List[Dict[str, Any]]:
    """Lista los archivos .bak de la carpeta local de respaldos, del mas reciente al mas antiguo."""
    backup_dir = carpeta or resolver_carpeta_respaldos_bd(crear=True)
    if not os.path.isdir(backup_dir):
        return []

    backups: List[Dict[str, Any]] = []
    for entry in os.scandir(backup_dir):
        if not entry.is_file() or not entry.name.lower().endswith(".bak"):
            continue
        stat = entry.stat()
        modified = datetime.fromtimestamp(stat.st_mtime)
        backups.append({
            "nombre": entry.name,
            "ruta": os.path.abspath(entry.path),
            "tamano_bytes": stat.st_size,
            "tamano_texto": _format_file_size(stat.st_size),
            "fecha_modificacion": modified,
            "fecha_modificacion_texto": modified.strftime("%d/%m/%Y %H:%M:%S"),
        })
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


def instalar_tarea_respaldo_automatico() -> Dict[str, str]:
    """Crea/actualiza la tarea semanal que ejecuta este programa en modo respaldo automatico."""
    if os.name != "nt":
        raise RuntimeError("La instalacion automatica de la tarea solo esta disponible en Windows.")

    if getattr(sys, "frozen", False):
        task_command = f'"{sys.executable}" --backup-auto'
    else:
        task_command = f'"{sys.executable}" "{os.path.abspath(__file__)}" --backup-auto'

    completed = subprocess.run(
        [
            "schtasks",
            "/Create",
            "/TN",
            RESPALDOS_BD_TASK_NAME,
            "/TR",
            task_command,
            "/SC",
            "WEEKLY",
            "/D",
            "MON",
            "/ST",
            "00:00",
            "/F",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(detail or "Windows no pudo crear la tarea programada.")

    return {
        "nombre": RESPALDOS_BD_TASK_NAME,
        "comando": task_command,
        "horario": "Lunes 12:00 a. m.",
    }


def asegurar_tabla_historial_respaldos_bd():
    """Crea la tabla de historial de respaldos si no existe y asegura columnas basicas."""
    db_execute("""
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
    archivo: Optional[str],
    estado: str,
    mensaje: Optional[str] = None,
    tamano_bytes: Optional[int] = None,
):
    """Registra un evento de backup/restauracion en dbo.respaldo_bd_historial."""
    asegurar_tabla_historial_respaldos_bd()
    db_execute("""
        INSERT INTO dbo.respaldo_bd_historial
            (fecha, operacion, archivo, estado, mensaje, base_datos, usuario_windows, tamano_bytes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?);
    """, (
        get_cdmx_now_naive(),
        _short_history_text(operacion, 30),
        _short_history_text(archivo, 4000),
        _short_history_text(estado, 30),
        _short_history_text(mensaje, 4000),
        DB_NAME,
        _windows_user_name(),
        tamano_bytes,
    ))


def _registrar_historial_respaldo_bd_seguro(
    operacion: str,
    archivo: Optional[str],
    estado: str,
    mensaje: Optional[str] = None,
    tamano_bytes: Optional[int] = None,
):
    try:
        registrar_historial_respaldo_bd(operacion, archivo, estado, mensaje, tamano_bytes)
    except Exception:
        logger.exception("No se pudo registrar historial de respaldo")


def obtener_historial_respaldos_bd(limite: int = 50) -> List[Dict[str, Any]]:
    """Devuelve el historial reciente de respaldos/restauraciones guardado en la base."""
    asegurar_tabla_historial_respaldos_bd()
    cols, rows = db_fetchall("""
        SELECT TOP (?)
            fecha, operacion, estado, archivo, mensaje, base_datos, usuario_windows, tamano_bytes
        FROM dbo.respaldo_bd_historial
        ORDER BY fecha DESC, id_historial DESC;
    """, (int(limite),))
    items: List[Dict[str, Any]] = []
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
    try:
        while cur.nextset():
            pass
    except Exception:
        pass


def _run_docker_command(args: List[str], timeout: int = 180) -> str:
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
    except Exception:
        logger.info("No se usara Docker para respaldos; contenedor no disponible.")
        return False


def _container_backup_path_for(local_path: str, prefix: str = "backup") -> str:
    filename = _safe_backup_filename_part(os.path.basename(local_path))
    stamp = get_cdmx_now().strftime("%Y%m%d%H%M%S")
    return f"{DB_DOCKER_BACKUP_DIR.rstrip('/')}/{prefix}_{stamp}_{filename}"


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


def _server_database_file_paths(cur) -> Dict[str, List[str]]:
    paths: Dict[str, List[str]] = {"D": [], "L": []}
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


def _restore_move_clauses(cur, server_backup_path: str) -> List[str]:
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

    used: Dict[str, int] = {"D": 0, "L": 0}
    clauses: List[str] = []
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
            "ENCRYPTION (ALGORITHM = AES_256, SERVER CERTIFICATE = "
            f"{_sql_identifier(certificado)})"
        )
    opciones.append("STATS = 10")
    return ", ".join(opciones)


def _ejecutar_backup_sql_server_en_ruta_servidor(server_backup_path: str):
    db_ident = _sql_identifier(DB_NAME)
    db_lit = _sql_literal(DB_NAME)
    path_lit = _sql_literal(server_backup_path)
    conn = _create_new_connection(database="master", autocommit=True)
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(f"IF DB_ID({db_lit}) IS NULL THROW 50000, 'Database not found.', 1;")
        cur.execute(
            f"BACKUP DATABASE {db_ident} "
            f"TO DISK = {path_lit} "
            f"WITH {_opciones_backup_sql()};"
        )
        _drain_admin_cursor(cur)
        cur.execute(f"RESTORE VERIFYONLY FROM DISK = {path_lit};")
        _drain_admin_cursor(cur)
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


def _ejecutar_backup_sql_server(backup_path: str):
    if _docker_container_available():
        container_path = _container_backup_path_for(backup_path, "backup")
        try:
            _ejecutar_backup_sql_server_en_ruta_servidor(container_path)
            _copy_from_container(container_path, backup_path)
        finally:
            _remove_container_file(container_path)
        return

    _ejecutar_backup_sql_server_en_ruta_servidor(backup_path)


def _crear_respaldo_bd(carpeta: Optional[str], operacion: str) -> Dict[str, Any]:
    """Crea un respaldo .bak en la carpeta local de respaldos usando SQL Server."""
    backup_dir = carpeta or resolver_carpeta_respaldos_bd(crear=True)
    backup_path = _ruta_respaldo_manual_disponible(backup_dir)
    try:
        asegurar_tabla_historial_respaldos_bd()
        _ejecutar_backup_sql_server(backup_path)
        if not os.path.isfile(backup_path):
            raise RuntimeError(
                "SQL Server termino el respaldo, pero el archivo no aparece en la carpeta local. "
                f"Verifica que SQL Server pueda escribir o copiar archivos hacia: {backup_dir}"
            )
        size = os.path.getsize(backup_path)
        registrar_historial_respaldo_bd(operacion, backup_path, "OK", "Respaldo creado", size)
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
        _registrar_historial_respaldo_bd_seguro(operacion, backup_path, "ERROR", mensaje, None)
        raise RuntimeError(mensaje) from exc


def crear_respaldo_manual_bd(carpeta: Optional[str] = None) -> Dict[str, Any]:
    """Crea un respaldo manual .bak en la carpeta local de respaldos."""
    return _crear_respaldo_bd(carpeta, "BACKUP_MANUAL")


def crear_respaldo_automatico_bd(carpeta: Optional[str] = None) -> Dict[str, Any]:
    """Crea un respaldo automatico .bak en la carpeta local de respaldos."""
    return _crear_respaldo_bd(carpeta, "BACKUP_AUTOMATICO")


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
    conn = _create_new_connection(database="master", autocommit=True)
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


def restaurar_respaldo_bd(ruta_bak: str) -> Dict[str, Any]:
    """Restaura un archivo .bak sobre la base configurada usando SQL Server."""
    backup_path = _normalizar_ruta_bak(ruta_bak)
    size = os.path.getsize(backup_path)
    try:
        _ejecutar_restore_sql_server(backup_path)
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
        _registrar_historial_respaldo_bd_seguro("RESTAURACION", backup_path, "ERROR", mensaje, size)
        raise RuntimeError(mensaje) from exc


GRANEL_MIGRATION_KEY = "granel_legacy_kg_to_gramos_v1"


def get_app_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """Lee una configuración guardada desde app_config."""
    try:
        row = db_fetchone("SELECT valor FROM dbo.app_config WHERE clave=?;", (key,))
        return str(row[0]) if row and row[0] is not None else default
    except Exception:
        return default


def is_granel_migration_applied() -> bool:
    """Verifica si la migración relacionada con productos a granel ya está aplicada."""
    value = str(get_app_setting(GRANEL_MIGRATION_KEY, "0") or "0").strip().lower()
    return value in {"1", "true", "si", "sí", "ok"}


def looks_like_pending_granel_migration() -> bool:
    """Detecta señales de una migración pendiente para productos a granel."""
    if is_granel_migration_applied():
        return False
    try:
        row = db_fetchone(
            """
            SELECT TOP 1 1
            FROM dbo.producto p
            WHERE LOWER(ISNULL(p.unidad_medida,'pieza'))='granel'
              AND (
                    ISNULL(p.stock,0) BETWEEN 1 AND 200
                 OR ISNULL(p.stock_minimo,0) BETWEEN 1 AND 200
                 OR ISNULL(p.stock_maximo,0) BETWEEN 1 AND 200
              );
            """
        )
        return bool(row)
    except Exception:
        return False


# =====================================================================================
# ESTILOS
# =====================================================================================
DARK_BG = "#f3f3f3"
DARK_TEXT = "#202020"
DARK_FIELD = "#ffffff"
DARK_ACCENT = "#1a73e8"
DARK_BORDER = "#d0d0d0"
DARK_HOVER = "#e8f0fe"
DARK_HEADER = "#f5f7fa"
DARK_ALT_ROW = "#fafafa"
DANGER = "#d13438"
DANGER_HOVER = "#b3262d"

PAGE_TITLE_STYLE = "font-size:24px; font-weight:700; margin-bottom:6px;"
SECTION_TITLE_STYLE = "font-size:18px; font-weight:700; margin-top:2px; margin-bottom:4px;"

STYLE = f"""
QMainWindow {{
    background-color: {DARK_BG};
}}

QWidget {{
    font-family: Segoe UI;
    font-size: 14px;
    color: {DARK_TEXT};
}}

QTableWidget, QTableView {{
    font-size: 16px;
}}

QFrame#sidebar {{
    background-color: {DARK_FIELD};
    border-right: 1px solid {DARK_BORDER};
}}

QLabel {{
    color: {DARK_TEXT};
    background: transparent;
}}

QPushButton {{
    background-color: {DARK_FIELD};
    color: {DARK_TEXT};
    border: 1px solid #d6d6d6;
    border-radius: 10px;
    padding: 10px;
    text-align: left;
}}

QPushButton:hover {{
    background-color: {DARK_HOVER};
    border: 1px solid {DARK_ACCENT};
}}

QPushButton#mainButton {{
    background-color: {DARK_ACCENT};
    color: white;
    text-align: center;
    font-weight: bold;
    border: 1px solid {DARK_ACCENT};
}}

QPushButton#mainButton:hover {{
    background-color: #1669c1;
    border: 1px solid #1669c1;
}}

QPushButton#logoutButton {{
    background-color: {DANGER};
    color: white;
    font-weight: bold;
    text-align: center;
    border: 1px solid {DANGER};
}}

QPushButton#logoutButton:hover {{
    background-color: {DANGER_HOVER};
    border: 1px solid {DANGER_HOVER};
}}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QTextEdit, QPlainTextEdit {{
    padding: 8px;
    border-radius: 8px;
    border: 1px solid #cfcfcf;
    background-color: {DARK_FIELD};
    color: {DARK_TEXT};
    selection-background-color: {DARK_ACCENT};
    selection-color: white;
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 2px solid {DARK_ACCENT};
}}

QComboBox::drop-down {{
    border: none;
    background: transparent;
}}

QAbstractItemView {{
    background-color: {DARK_FIELD};
    alternate-background-color: {DARK_ALT_ROW};
    color: {DARK_TEXT};
    selection-background-color: {DARK_ACCENT};
    selection-color: white;
    gridline-color: #dcdcdc;
}}

QTableWidget {{
    background-color: {DARK_FIELD};
    alternate-background-color: {DARK_ALT_ROW};
    color: {DARK_TEXT};
    border: 1px solid #dcdcdc;
    border-radius: 8px;
    gridline-color: #dcdcdc;
    font-size: 16px;
}}

QTableWidget::item:selected {{
    background-color: {DARK_ACCENT};
    color: white;
}}

QHeaderView::section {{
    background-color: {DARK_HEADER};
    color: {DARK_TEXT};
    padding: 8px;
    border: 1px solid #dcdcdc;
    font-weight: bold;
    font-size: 15px;
}}

QMenu {{
    background-color: {DARK_FIELD};
    color: {DARK_TEXT};
    border: 1px solid {DARK_BORDER};
}}

QMenu::item {{
    padding: 10px 22px;
    font-size: 14px;
}}

QMenu::item:selected {{
    background-color: {DARK_HOVER};
    color: {DARK_TEXT};
}}

QMessageBox {{
    background-color: {DARK_BG};
}}

QScrollBar:vertical, QScrollBar:horizontal {{
    background-color: {DARK_BG};
    border: none;
}}

QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background-color: #d0d0d0;
    border-radius: 6px;
    min-height: 24px;
    min-width: 24px;
}}

QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{
    background-color: #bdbdbd;
}}
"""


# =====================================================================================
# FUNCIONES AUXILIARES
# =====================================================================================
# =====================================================================================
# VALIDACIONES, SEGURIDAD, CONSULTAS AUXILIARES Y FORMATO
# =====================================================================================
def telefono_valido(tel: str) -> bool:
    """Valida que un teléfono tenga un formato aceptable para el sistema."""
    if tel is None:
        return True
    tel = tel.strip()
    if tel == "":
        return True
    return tel.isdigit() and len(tel) == 10


def telefono_duplicado_global(tel: str, excluir_cliente: Optional[int] = None, excluir_proveedor: Optional[int] = None) -> bool:
    """Comprueba si un teléfono ya existe en varias entidades donde debe ser único."""
    tel = (tel or "").strip()
    if tel == "":
        return False

    row = db_fetchone(
        """
        SELECT TOP 1 1
        FROM dbo.cliente
        WHERE telefono=?
          AND ISNULL(id_estatus,1)=1
          AND ISNULL(eliminado,0)=0
          AND (? IS NULL OR id_cliente<>?)
        """,
        (tel, excluir_cliente, excluir_cliente)
    )
    if row:
        return True

    row = db_fetchone(
        """
        SELECT TOP 1 1
        FROM dbo.proveedor
        WHERE telefono=?
          AND ISNULL(id_estatus,1)=1
          AND ISNULL(eliminado,0)=0
          AND (? IS NULL OR id_proveedor<>?)
        """,
        (tel, excluir_proveedor, excluir_proveedor)
    )
    return row is not None


_MSGBOX_BUTTON_TEXTS = {
    QMessageBox.Yes: "Sí",
    QMessageBox.No: "No",
    QMessageBox.Ok: "Aceptar",
    QMessageBox.Cancel: "Cancelar",
    QMessageBox.Save: "Guardar",
    QMessageBox.Discard: "Descartar",
}


def _localize_message_box_buttons(msg: QMessageBox):
    """Aplica etiquetas en espanol a botones estandar de QMessageBox."""
    try:
        for standard_button, label in _MSGBOX_BUTTON_TEXTS.items():
            button = msg.button(standard_button)
            if button is not None:
                button.setText(label)
        for button in msg.findChildren(QPushButton):
            text = (button.text() or "").strip().lower()
            if "hide" in text and ("detail" in text or "detalle" in text):
                button.setText("Ocultar detalles")
            elif "detail" in text or "detalle" in text:
                button.setText("Ver detalles")
            if ("detail" in text or "detalle" in text) and not button.property("_boton_detalle_es"):
                button.setProperty("_boton_detalle_es", True)
                button.clicked.connect(lambda _checked=False, m=msg: QTimer.singleShot(0, lambda: _localize_message_box_buttons(m)))
    except Exception:
        logger.exception("No se pudieron traducir los botones del dialogo")


def _exec_message_box(parent, icon, title: str, text: str, buttons=QMessageBox.Ok, default_button=QMessageBox.NoButton, detailed_text: Optional[str] = None):
    """Muestra un QMessageBox con botones localizados en espanol."""
    msg = QMessageBox(parent)
    msg.setIcon(icon)
    msg.setWindowTitle(str(title or "Aviso"))
    msg.setText(str(text or ""))
    if detailed_text:
        msg.setDetailedText(str(detailed_text))
    msg.setStandardButtons(buttons)
    if default_button != QMessageBox.NoButton:
        msg.setDefaultButton(default_button)
    _localize_message_box_buttons(msg)
    QTimer.singleShot(0, lambda: _localize_message_box_buttons(msg))
    return msg.exec_()


def _qmessagebox_information(parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton):
    return _exec_message_box(parent, QMessageBox.Information, title, text, buttons, defaultButton)


def _qmessagebox_warning(parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton):
    return _exec_message_box(parent, QMessageBox.Warning, title, text, buttons, defaultButton)


def _qmessagebox_critical(parent, title, text, buttons=QMessageBox.Ok, defaultButton=QMessageBox.NoButton):
    return _exec_message_box(parent, QMessageBox.Critical, title, text, buttons, defaultButton)


def _qmessagebox_question(parent, title, text, buttons=QMessageBox.Yes | QMessageBox.No, defaultButton=QMessageBox.NoButton):
    return _exec_message_box(parent, QMessageBox.Question, title, text, buttons, defaultButton)


QMessageBox.information = staticmethod(_qmessagebox_information)
QMessageBox.warning = staticmethod(_qmessagebox_warning)
QMessageBox.critical = staticmethod(_qmessagebox_critical)
QMessageBox.question = staticmethod(_qmessagebox_question)


def confirm_action(parent, action: str, detail: Optional[str] = None, default_button=QMessageBox.No) -> bool:
    """Confirma una accion sensible con una redaccion explicita y consistente."""
    body = f"¿Estás seguro de que deseas {action}? Esta operación no se puede deshacer."
    if detail:
        body += f"\n\n{detail}"
    return QMessageBox.question(
        parent,
        "¿Confirmar acción?",
        body,
        QMessageBox.Yes | QMessageBox.No,
        default_button,
    ) == QMessageBox.Yes


def show_error(parent, title: str, detail: str):
    """Muestra un mensaje de error estándar al usuario."""
    title = title or "Error"
    detail = str(detail or "Ocurrió un problema inesperado. Intenta nuevamente.")
    try:
        detail = friendly_db_error_message(detail) or detail
    except Exception:
        pass
    logger.error("%s - %s", title, detail)
    QMessageBox.critical(parent, title, detail)


def show_warn(parent, title: str, detail: str):
    """Muestra un mensaje de advertencia estándar al usuario."""
    title = title or "Aviso"
    detail = str(detail or "Revisa la información ingresada e intenta nuevamente.")
    try:
        detail = friendly_db_error_message(detail) or detail
    except Exception:
        pass
    logger.warning("%s - %s", title, detail)
    QMessageBox.warning(parent, title, detail)


def friendly_db_error_message(err: Exception) -> Optional[str]:
    """Convierte errores crudos de base de datos en mensajes más comprensibles."""
    s = str(err)
    s_lower = s.lower()
    if "im002" in s_lower or "sqldriverconnect" in s_lower or "data source name not found" in s_lower or "no se encuentra el nombre del origen" in s_lower:
        return (
            "No se pudo abrir la conexión con SQL Server porque Windows no encontró el driver ODBC configurado. "
            "Este archivo ya intenta usar ODBC Driver 18, ODBC Driver 17, Native Client y el driver legacy 'SQL Server'. "
            "Si sigue fallando, instala Microsoft ODBC Driver 17/18 o ajusta DB_DRIVER en el archivo .env."
        )
    if "login failed" in s_lower or "error de inicio de sesión" in s_lower:
        return "SQL Server rechazó el usuario o la contraseña. Revisa DB_USER y DB_PASS en el archivo .env."
    if "server is not found" in s_lower or "no se puede encontrar el servidor" in s_lower or "timeout" in s_lower:
        return "No se encontró SQL Server en el servidor configurado. Revisa que SQL Server esté encendido y que DB_SERVER sea correcto."
    if "Stock insuficiente" in s or "stock negativo" in s:
        return "Cantidad insuficiente en inventario. Revisa la existencia disponible antes de continuar."
    if "UNIQUE KEY" in s or "duplicate key" in s_lower:
        return "El dato ingresado ya existe y no se puede repetir."
    if "CK_producto_stock" in s:
        return "La existencia ingresada no es válida; no puede quedar en negativo."
    if "CK_producto_precio_venta" in s:
        return "El precio de venta ingresado no es válido; no puede ser negativo."
    if "promoción inválida" in s_lower or "promocion invalida" in s_lower:
        return "La promoción no es válida para este producto, fecha o cantidad."
    if "producto inactivo" in s_lower:
        return "El producto está desactivado y no se puede vender."
    return None


def hash_password(password: str) -> str:
    """Genera el hash bcrypt de una contraseña."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    """Verifica una contraseña contra su hash almacenado."""
    if not password_hash:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        logger.exception("No se pudo validar hash bcrypt")
        return False


# Hash bcrypt de una contraseña aleatoria. Se usa para que un usuario inexistente
# tarde lo mismo que uno existente con contraseña incorrecta (evita enumeración
# por tiempo). No corresponde a ninguna cuenta.
_DUMMY_PASSWORD_HASH = "$2b$12$M/bTDoUmRqb4dzJbmGu4wuBtOLc.9HfXMF39SMKZUxhodWnaF/I3q"


def try_db_fetchall(candidates: List[Tuple[str, tuple]]) -> Tuple[List[str], List[Tuple[Any, ...]]]:
    """Intenta varias consultas y devuelve la primera que funcione correctamente."""
    last_error = None
    for sql, params in candidates:
        try:
            return db_fetchall(sql, params)
        except Exception as e:
            last_error = e
            logger.exception("Consulta candidata falló")
    raise last_error or RuntimeError("No se pudo ejecutar ninguna consulta candidata.")



def fetch_first_working(candidates: List[Tuple[str, tuple]], default_cols: Optional[List[str]] = None) -> Tuple[List[str], List[Tuple[Any, ...]]]:
    """Prueba diferentes consultas candidatas y regresa la primera con resultado válido."""
    try:
        return try_db_fetchall(candidates)
    except Exception:
        logger.exception("Todas las consultas candidatas fallaron")
        return default_cols or [], []



def selected_row_id(table: QTableWidget, data_key: str) -> Optional[int]:
    """Obtiene el identificador del registro actualmente seleccionado en una tabla Qt."""
    sel = table.selectionModel().selectedRows() if table.selectionModel() else []
    if not sel:
        return None
    row_idx = sel[0].row()
    data = getattr(table, "_data", [])
    if 0 <= row_idx < len(data):
        try:
            return int(data[row_idx][data_key])
        except Exception:
            logger.exception("No se pudo obtener ID de la fila seleccionada")
    return None


def apply_low_stock_alert(table: QTableWidget, cols: List[str], row_idx: int, row_values: List[Any]):
    """Aplica formato visual a tablas para destacar productos con stock bajo."""
    stock_idx = next((i for i, c in enumerate(cols) if c.lower() == "stock"), None)
    if stock_idx is None or stock_idx >= len(row_values):
        return
    try:
        stock = int(float(row_values[stock_idx] or 0))
    except Exception:
        return

    bg = None
    fg = None
    tip = None
    if stock <= 0:
        bg = QColor("#d13438")
        fg = QColor("white")
        tip = "Producto agotado"
    elif 1 <= stock <= 5:
        bg = QColor("#fbbc05")
        fg = QColor("black")
        tip = "Stock bajo: entre 1 y 5 unidades"
    else:
        return

    for c in range(len(cols)):
        item = table.item(row_idx, c)
        if item is not None:
            item.setBackground(bg)
            if fg is not None:
                item.setForeground(fg)
            if tip:
                item.setToolTip(tip)


def show_detail_popup(parent, title: str, headers: List[str], rows: List[Tuple[Any, ...]]):
    """Muestra un detalle tabular en una ventana con desplazamiento."""
    if not rows:
        QMessageBox.information(parent, title, "No se encontraron productos para este registro.")
        return

    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setSizeGripEnabled(True)
    layout = QVBoxLayout(dlg)

    table = QTableWidget()
    enhance_table_visuals(table)
    table.setAlternatingRowColors(True)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(pretty_cols(headers))
    table.setRowCount(len(rows))

    unit_idx = headers.index("unidad_medida") if "unidad_medida" in headers else None
    for r, row in enumerate(rows):
        row_map = {headers[i]: row[i] for i in range(min(len(headers), len(row)))}
        unit = row[unit_idx] if unit_idx is not None and unit_idx < len(row) else None
        for c, h in enumerate(headers):
            value = row[c] if c < len(row) else None
            shown = format_qty_value(value, unit) if h == "cantidad" else format_table_cell_value(h, value, row_map)
            item = QTableWidgetItem("" if shown is None else str(shown))
            item.setToolTip(item.text())
            table.setItem(r, c, item)

    table.resizeColumnsToContents()
    table.horizontalHeader().setStretchLastSection(False)
    layout.addWidget(table)

    buttons = QDialogButtonBox(QDialogButtonBox.Close)
    close_btn = buttons.button(QDialogButtonBox.Close)
    if close_btn is not None:
        close_btn.setText("Cerrar")
    buttons.rejected.connect(dlg.accept)
    layout.addWidget(buttons)

    geometry = _available_screen_geometry(parent if isinstance(parent, QWidget) else dlg)
    if geometry is not None:
        dlg.resize(min(980, int(geometry.width() * 0.86)), min(620, int(geometry.height() * 0.76)))
    else:
        dlg.resize(900, 560)
    center_window_on_screen(dlg)
    dlg.exec_()

def fetch_sales_history(fecha_ini: str, fecha_fin: str):
    """Consulta el historial de ventas para la interfaz."""
    return try_db_fetchall([
        ("""
            SELECT TOP 300 ROW_NUMBER() OVER (ORDER BY id_venta DESC) AS folio, id_venta AS _id_venta_real, fecha, total, NULL AS estado, metodo_pago, cliente, empleado
            FROM dbo.v_ventas_resumen
            WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY id_venta DESC;
        """, (fecha_ini, fecha_fin)),
        ("""
            SELECT TOP 300 ROW_NUMBER() OVER (ORDER BY v.id_venta DESC) AS folio, v.id_venta AS _id_venta_real, v.fecha, v.total, NULL AS estado, v.metodo_pago, c.nombre AS cliente, e.nombre AS empleado
            FROM dbo.venta v
            LEFT JOIN dbo.cliente c ON c.id_cliente = v.id_cliente
            LEFT JOIN dbo.empleado e ON e.id_empleado = v.id_empleado
            WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY v.id_venta DESC;
        """, (fecha_ini, fecha_fin)),
    ])


def fetch_purchase_history(fecha_ini: str, fecha_fin: str):
    """Consulta el historial de compras para la interfaz."""
    return try_db_fetchall([
        ("""
            SELECT TOP 300 ROW_NUMBER() OVER (ORDER BY id_compra DESC) AS folio, id_compra AS _id_compra_real, fecha, total, NULL AS estado, proveedor, empleado, ISNULL(numero_factura,'') AS numero_factura
            FROM dbo.v_compras_resumen
            WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY id_compra DESC;
        """, (fecha_ini, fecha_fin)),
        ("""
            SELECT TOP 300 ROW_NUMBER() OVER (ORDER BY c.id_compra DESC) AS folio, c.id_compra AS _id_compra_real, c.fecha, c.total, NULL AS estado, p.nombre AS proveedor, e.nombre AS empleado, ISNULL(c.numero_factura,'') AS numero_factura
            FROM dbo.compra c
            LEFT JOIN dbo.proveedor p ON p.id_proveedor = c.id_proveedor
            LEFT JOIN dbo.empleado e ON e.id_empleado = c.id_empleado
            WHERE c.fecha >= CAST(? AS date) AND c.fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY c.id_compra DESC;
        """, (fecha_ini, fecha_fin)),
    ])


def fetch_sale_detail(id_venta: int):
    """Obtiene el detalle completo de una venta específica."""
    cols, rows = fetch_first_working([
        ("""
            SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.precio, ISNULL(d.descuento_aplicado,0) AS descuento_aplicado
            FROM dbo.venta_detalle d
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE d.id_venta=?
            ORDER BY d.id_producto;
        """, (id_venta,)),
        ("""
            SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.precio, ISNULL(d.descuento_aplicado,0) AS descuento_aplicado
            FROM dbo.detalle_venta d
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE d.id_venta=?
            ORDER BY d.id_producto;
        """, (id_venta,)),
        ("""
            SELECT id_producto, producto AS nombre, unidad_medida, cantidad, precio, ISNULL(descuento_aplicado,0) AS descuento_aplicado
            FROM dbo.v_venta_detalle
            WHERE id_venta=?
            ORDER BY id_producto;
        """, (id_venta,)),
    ], ["id_producto", "nombre", "unidad_medida", "cantidad", "precio", "descuento_aplicado"])
    return _normalize_detail_rows(cols, rows, "precio")


def _normalize_detail_rows(cols: List[str], rows: List[Tuple[Any, ...]], price_field: str) -> Tuple[List[str], List[Tuple[Any, ...]]]:
    """Normaliza filas de detalle para que la presentación sea consistente."""
    unit_idx = cols.index("unidad_medida") if "unidad_medida" in cols else None
    price_idx = cols.index(price_field) if price_field in cols else None
    if unit_idx is None or price_idx is None:
        return cols, rows
    normalized = []
    for row in rows:
        row_list = list(row)
        unit = row_list[unit_idx]
        row_list[price_idx] = db_price_to_ui(row_list[price_idx], unit)
        normalized.append(tuple(row_list))
    return cols, normalized


def fetch_purchase_detail(id_compra: int):
    """Obtiene el detalle completo de una compra específica."""
    cols, rows = fetch_first_working([
        ("""
            SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.costo
            FROM dbo.compra_detalle d
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE d.id_compra=?
            ORDER BY d.id_producto;
        """, (id_compra,)),
        ("""
            SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.costo
            FROM dbo.detalle_compra d
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE d.id_compra=?
            ORDER BY d.id_producto;
        """, (id_compra,)),
        ("""
            SELECT id_producto, producto AS nombre, unidad_medida, cantidad, costo
            FROM dbo.v_compra_detalle
            WHERE id_compra=?
            ORDER BY id_producto;
        """, (id_compra,)),
    ], ["id_producto", "nombre", "unidad_medida", "cantidad", "costo"])
    return _normalize_detail_rows(cols, rows, "costo")


PRETTY_HEADERS = {
    "id_producto": "Clave de producto",
    "nombre": "Nombre",
    "codigo_barras": "Código de barras",
    "marca": "Marca",
    "categoria": "Categoría",
    "precio_compra": "Precio compra",
    "precio_venta": "Precio venta",
    "stock": "Stock",
    "activo": "Activo",
    "id_cliente": "ID Cliente",
    "telefono": "Teléfono",
    "creado_en": "Creado",
    "actualizado_en": "Actualizado",
    "id_proveedor": "ID Proveedor",
    "id_empleado": "ID Empleado",
    "usuario": "Usuario",
    "password": "Contraseña",
    "rol": "Rol",
    "id_venta": "ID Venta",
    "fecha": "Fecha",
    "hora": "Hora",
    "total": "Total",
    "pago_recibido": "Pagó con",
    "cambio": "Cambio",
    "estado": "Estado",
    "metodo_pago": "Método de pago",
    "cliente": "Cliente",
    "empleado": "Empleado",
    "id_compra": "ID Compra",
    "id_promocion": "ID Promoción",
    "tipo": "Tipo",
    "valor": "Valor de descuento",
    "fecha_inicio": "Fecha inicio",
    "fecha_fin": "Fecha fin",
    "activa": "Activa",
    "id_movimiento": "ID Movimiento",
    "producto": "Producto",
    "referencia_tipo": "Referencia",
    "referencia_id": "ID Ref.",
    "nota": "Nota",
    "puede_ver_productos": "Ver productos",
    "puede_ver_stock": "Ver stock",
    "puede_ver_ventas": "Ver ventas",
    "puede_crear_ventas": "Crear ventas",
    "puede_crear_compras": "Crear compras",
    "puede_editar_inventario": "Editar inventario",
    "puede_gestionar_promociones": "Gestionar promociones",
    "puede_gestionar_empleados": "Gestionar empleados",
    "estatus": "Estatus",
    "id_estatus": "ID Estatus",
    "unidad_medida": "Unidad",
    "cantidad": "Cantidad",
    "importe": "Importe",
    "costo": "Costo",
    "diferencia": "Diferencia",
    "total_sistema": "Total sistema",
    "total_fisico": "Total físico",
    "folio": "N°",
}


_DISPLAY_VALUE_TRANSLATIONS = {
    "piece": "Pieza",
    "pieza": "Pieza",
    "bulk": "Granel",
    "granel": "Granel",
    "active": "Activo",
    "activo": "Activo",
    "inactive": "Desactivado",
    "inactivo": "Desactivado",
    "desactivado": "Desactivado",
}


def format_display_value(col: str, value: Any) -> str:
    """Traduce valores técnicos comunes antes de mostrarlos en tablas o detalles."""
    if value is None:
        return ""
    col_l = str(col or "").strip().lower()
    if isinstance(value, bool):
        if col_l in {"activo", "activa", "estatus", "estado"}:
            return "Activo" if value else "Desactivado"
        return "Sí" if value else "No"
    text = str(value).strip()
    if text == "":
        return ""
    normalized = text.casefold()
    if normalized in _DISPLAY_VALUE_TRANSLATIONS:
        return _DISPLAY_VALUE_TRANSLATIONS[normalized]
    if col_l in {"activo", "activa", "estatus", "estado"}:
        if normalized in {"1", "true", "si", "sí", "yes"}:
            return "Activo"
        if normalized in {"0", "false", "no"}:
            return "Desactivado"
    return text


def pretty_cols(cols: List[str]) -> List[str]:
    """Transforma nombres técnicos de columnas en etiquetas más legibles."""
    return [PRETTY_HEADERS.get(c, c.replace("_", " ").title()) for c in cols]




BLUE_FILL = PatternFill(fill_type="solid", fgColor="1A73E8")
GRAY_FILL = PatternFill(fill_type="solid", fgColor="F1F3F4")
WHITE_FONT = Font(color="FFFFFF", bold=True)
BOLD_FONT = Font(bold=True)


def safe_float(value: Any, default: float = 0.0) -> float:
    """Convierte de forma segura un valor a float sin romper la ejecución."""
    try:
        if value is None or value == "":
            return default
        return float(value)
    except Exception:
        return default


def safe_int(value: Any, default: int = 0) -> int:
    """Convierte de forma segura un valor a entero."""
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except Exception:
        return default


def is_decimal_unit(unit: Optional[str]) -> bool:
    """Indica si una unidad de medida admite cantidades decimales."""
    return str(unit or "").strip().lower() in {"kg", "kilogramo", "kilogramos", "litro", "litros", "l", "granel"}


def is_granel_product(prod: Optional[Dict[str, Any]]) -> bool:
    """Determina si un producto se maneja como granel."""
    if not prod:
        return False
    unidad = str(prod.get("unidad_medida") or "").strip().lower()
    return unidad == "granel"


def is_granel_unit(unit: Optional[str]) -> bool:
    """Determina si una unidad corresponde a un manejo a granel."""
    return str(unit or "").strip().lower() == "granel"


def qty_to_calc_units(qty: Any, unit: Optional[str]) -> float:
    """Convierte la captura de cantidad a la unidad usada en cálculos internos."""
    q = safe_float(qty)
    return q / 1000.0 if is_granel_unit(unit) else q


def calc_line_amount(qty: Any, unit: Optional[str], price: Any) -> float:
    """Calcula el importe de una línea considerando cantidad, precio y formato de unidad."""
    return qty_to_calc_units(qty, unit) * safe_float(price)


def ui_price_to_db(price: Any, unit: Optional[str]) -> float:
    """Convierte precios desde la interfaz al formato esperado en base de datos."""
    value = safe_float(price)
    return round(value / 1000.0, 6) if is_granel_unit(unit) else round(value, 2)


def db_price_to_ui(price: Any, unit: Optional[str]) -> float:
    """Convierte precios desde base de datos al formato más usable en pantalla."""
    value = safe_float(price)
    return round(value * 1000.0, 2) if is_granel_unit(unit) else round(value, 2)



def format_compact_numeric(value: Any) -> str:
    """Reduce ruido visual al mostrar números enteros o decimales compactos."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, str):
        s = value.strip()
        if s == "":
            return ""
        if any(ch.isalpha() for ch in s) or any(sym in s for sym in ["$", "%", ":", "/"]):
            return value
        try:
            num = float(s.replace(",", ""))
        except Exception:
            return value
    else:
        try:
            num = float(value)
        except Exception:
            return str(value)
    rounded = round(num, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    return f"{rounded:.2f}".rstrip('0').rstrip('.')


def format_qty_value(qty: Any, unit: Optional[str]) -> str:
    """Da formato legible a cantidades."""
    q = safe_int(qty) if is_granel_unit(unit) else safe_float(qty)
    if is_granel_unit(unit):
        qg = safe_int(q)
        if qg >= 1000 and qg % 1000 == 0:
            return f"{qg // 1000} kg"
        if qg >= 1000:
            return f"{format_compact_numeric(qg/1000.0)} kg"
        return f"{qg} g"
    if is_decimal_unit(unit):
        return format_compact_numeric(q)
    return f"{safe_int(q)}"


def format_stock_value(stock: Any, unit: Optional[str]) -> str:
    """Da formato legible a existencias de inventario."""
    return format_qty_value(stock, unit)


# ── Columnas que contienen fechas (se muestran en formato mexicano dd/mm/yyyy) ──
_DATE_COLS_MX = {
    "fecha", "fecha_inicio", "fecha_fin", "creado_en", "actualizado_en", "dia",
    "fecha_compra", "fecha_venta", "fecha_corte", "fecha_movimiento",
}

def _format_fecha_mx(value: Any) -> str:
    """Convierte cualquier valor de fecha al formato mexicano dd/MM/yyyy."""
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return value.strftime("%d/%m/%Y %H:%M") if (value.hour or value.minute) else value.strftime("%d/%m/%Y")
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    s = str(value).strip()
    # ISO "YYYY-MM-DD" o "YYYY-MM-DD HH:MM:SS"
    import re as _re
    m = _re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?", s)
    if m:
        base = f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
        return f"{base} {m.group(4)}" if m.group(4) else base
    return s


def format_table_cell_value(col: str, value: Any, row_data: Optional[Dict[str, Any]] = None) -> str:
    """Centraliza el formato mostrado dentro de celdas de tablas."""
    if value is None:
        return ""
    row_data = row_data or {}
    col_l = str(col or "").strip().lower()
    unit = row_data.get("unidad_medida") if isinstance(row_data, dict) else None

    if col_l in {"cantidad", "stock", "stock_minimo", "stock_mínimo", "stock_maximo", "stock_máximo"}:
        return format_qty_value(value, unit) if unit else format_compact_numeric(value)

    money_cols = {
        "monto", "total", "importe", "precio", "precio_compra", "precio_venta", "costo",
        "costo_promedio", "valor", "ticket_promedio", "utilidad", "descuento", "ahorro",
        "pago_recibido", "cambio", "total_sistema", "total_fisico", "diferencia", "subtotal",
        "valor_descuento"
    }
    if col_l in money_cols:
        return format_compact_numeric(value)

    if col_l in {"activo", "activa", "estatus", "estado"}:
        return format_display_value(col_l, value)

    if col_l.startswith("puede_") and isinstance(value, (bool, int)):
        return "✅" if value else "❌"

    # ── Fechas → formato México ──
    if col_l in _DATE_COLS_MX or col_l.startswith("fecha") or col_l == "dia":
        return _format_fecha_mx(value)

    return format_display_value(col_l, value)



def format_report_cell(col: str, value: Any) -> str:
    """Formatea valores de celdas específicamente para tablas de reportes."""
    return format_table_cell_value(col, value)


def _clear_spinbox_display(spin: Optional[QAbstractSpinBox], placeholder: str = ""):
    """Limpia la representación visual de un spinbox para que no muestre valores por defecto."""
    if spin is None:
        return
    try:
        le = spin.lineEdit()
        if le is not None:
            if placeholder:
                le.setPlaceholderText(placeholder)
            le.clear()
    except Exception:
        pass


def _set_blank_numeric_input(spin: Optional[QAbstractSpinBox], placeholder: str = ""):
    """Deja en blanco un control numérico hasta que el usuario capture información."""
    if spin is None:
        return
    try:
        if hasattr(spin, 'setMinimum'):
            spin.setMinimum(0)
        if hasattr(spin, 'setSpecialValueText'):
            spin.setSpecialValueText("")
        if hasattr(spin, 'setValue'):
            spin.blockSignals(True)
            spin.setValue(0)
            spin.blockSignals(False)
        _clear_spinbox_display(spin, placeholder)
    except Exception:
        pass


def bind_product_form_unit_labels(form_view: 'FormView'):
    """Sincroniza etiquetas y unidades visibles en formularios de productos."""
    cmb = form_view.get_field('unidad_medida')
    if not isinstance(cmb, QComboBox):
        return

    def _apply(*_):
        """Actualiza etiquetas de precio y stock según si la unidad es granel (kg) o pieza."""
        granel = is_granel_unit(cmb.currentData())
        suffix = ' (por kg):' if granel else ':'
        stock_suffix = ' (gramos):' if granel else ':'
        mapping = {
            'precio_compra': 'Precio compra',
            'precio_venta': 'Precio venta',
            'costo_promedio': 'Costo promedio',
            'stock': 'Stock inicial' if form_view.title.text().startswith('🧺 Agregar producto') else 'Stock',
            'stock_minimo': 'Stock mínimo',
            'stock_maximo': 'Stock máximo',
        }
        for key, base in mapping.items():
            widget = form_view.get_field(key)
            if widget is None:
                continue
            label_widget = form_view.form.labelForField(widget)
            if label_widget is None:
                continue
            label_widget.setText(base + (stock_suffix if key.startswith('stock') else suffix))
    _apply()
    cmb.currentIndexChanged.connect(_apply)


def qdate_to_date(qd: QDate) -> date:
    """Convierte QDate a date de Python."""
    return date(qd.year(), qd.month(), qd.day())



def daterange_to_str(start_date: date, end_date: date) -> Tuple[str, str]:
    """Construye una cadena descriptiva a partir de un rango de fechas."""
    return start_date.isoformat(), end_date.isoformat()


def get_period_dates(period_key: str, custom_from: Optional[QDate] = None, custom_to: Optional[QDate] = None) -> Tuple[date, date, str]:
    """Devuelve fechas de inicio y fin según el periodo de reporte seleccionado."""
    today = date.today()
    if period_key == "HOY":
        return today, today, "Hoy"
    if period_key == "SEMANA":
        start = today - timedelta(days=today.weekday())
        return start, today, "Esta semana"
    if period_key == "QUINCENA":
        if today.day <= 15:
            start = today.replace(day=1)
            end = today.replace(day=15)
        else:
            start = today.replace(day=16)
            end = today
        return start, end, "Quincena actual"
    if period_key == "MES":
        start = today.replace(day=1)
        return start, today, "Este mes"
    if period_key == "MES_ANTERIOR":
        first_this = today.replace(day=1)
        last_prev = first_this - timedelta(days=1)
        start_prev = last_prev.replace(day=1)
        return start_prev, last_prev, "Mes anterior"
    if period_key == "CUSTOM" and custom_from and custom_to:
        return qdate_to_date(custom_from), qdate_to_date(custom_to), "Rango personalizado"
    return today, today, "Hoy"


def previous_period_range(start_date: date, end_date: date) -> Tuple[date, date]:
    """Calcula el rango anterior equivalente al periodo actual."""
    days = (end_date - start_date).days + 1
    prev_end = start_date - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)
    return prev_start, prev_end


def percent_change(current: float, previous: float) -> float:
    """Calcula la variación porcentual entre dos valores."""
    if previous == 0:
        return 100.0 if current > 0 else 0.0
    return ((current - previous) / previous) * 100.0


def ensure_folder_and_open(folder_path: str):
    """Garantiza que una carpeta exista y luego abre un archivo o ruta destino."""
    os.makedirs(folder_path, exist_ok=True)
    try:
        if os.name == "nt":
            os.startfile(folder_path)
        else:
            subprocess.Popen(["xdg-open", folder_path])
    except Exception:
        logger.exception("No se pudo abrir carpeta %s", folder_path)


def autosize_ws(ws):
    """Ajusta el ancho de columnas según contenido (omite fila de encabezado para tabla)."""
    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            try:
                max_len = max(max_len, len(str(cell.value or "")))
            except Exception:
                pass
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 42)


# ── Conjuntos de nombres de encabezado para inferir tipo de columna ──────────
_XL_MONEY_HDRS = {
    "monto", "total", "importe", "precio", "precio compra", "precio venta", "costo",
    "costo promedio", "valor", "ticket promedio", "utilidad", "descuento", "ahorro",
    "pago recibido", "cambio", "total sistema", "total físico", "total fisico",
    "diferencia", "subtotal", "valor descuento", "pago con",
}
_XL_DATE_HDRS = {
    "fecha", "fecha inicio", "fecha fin", "creado en", "actualizado en",
    "día", "dia", "fecha compra", "fecha venta", "fecha corte",
}


def _safe_xl_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def _normalize_sheet_rows(headers: List[str], rows: List[Tuple[Any, ...]]) -> Tuple[List[str], List[Tuple[Any, ...]]]:
    clean_headers = [str(h or "").strip() for h in headers]
    if len(clean_headers) == 1 and clean_headers[0].strip().lower() == "resumen":
        base = [
            "Periodo",
            "Total vendido",
            "Transacciones",
            "Ticket promedio",
            "Método de pago más usado",
            "Utilidad estimada",
            "Total comprado",
            "Órdenes",
        ]
        merged = []
        for row in rows:
            parts = [_safe_xl_text(v) for v in row if _safe_xl_text(v)]
            if len(parts) == 1 and len(base) > 1:
                raw = parts[0]
                if "-" in raw and ":" in raw:
                    parts = [p.strip() for p in raw.split("-") if p.strip()]
            mapped = [""] * len(base)
            extras = []
            for idx, part in enumerate(parts):
                if idx < len(base):
                    mapped[idx] = part
                else:
                    extras.append(part)
            for extra in extras:
                low = extra.lower()
                if low.startswith("periodo:"):
                    mapped[0] = extra
                elif low.startswith("reporte de ventas") or low.startswith("total vendido"):
                    mapped[1] = extra
                elif low.startswith("transacciones"):
                    mapped[2] = extra
                elif low.startswith("ticket promedio"):
                    mapped[3] = extra
                elif low.startswith("método de pago") or low.startswith("metodo de pago"):
                    mapped[4] = extra
                elif low.startswith("utilidad estimada"):
                    mapped[5] = extra
                elif low.startswith("reporte de compras") or low.startswith("total comprado"):
                    mapped[6] = extra
                elif low.startswith("órdenes") or low.startswith("ordenes"):
                    mapped[7] = extra
            merged.append(tuple(mapped))
        return base, merged
    return clean_headers, rows


def _apply_summary_layout(ws, headers: List[str], rows: List[Tuple[Any, ...]], hdr_font, body_font, hdr_fill, center, left):
    if [str(h).strip().lower() for h in headers] != [
        "periodo",
        "total vendido",
        "transacciones",
        "ticket promedio",
        "método de pago más usado",
        "utilidad estimada",
        "total comprado",
        "órdenes",
    ] or not rows:
        return False

    values = [rows[0][i] if i < len(rows[0]) else "" for i in range(len(headers))]
    widths = [20, 18, 15, 18, 24, 18, 18, 12]

    ws.delete_rows(1, ws.max_row)
    ws.merge_cells('A1:H1')
    title = ws['A1']
    title.value = 'Resumen del reporte'
    title.font = Font(name='Calibri', size=13, bold=True, color='FFFFFF')
    title.fill = hdr_fill
    title.alignment = center
    ws.row_dimensions[1].height = 24

    for idx, head in enumerate(headers, start=1):
        c = ws.cell(row=2, column=idx, value=head)
        c.font = hdr_font
        c.fill = hdr_fill
        c.alignment = center

    for idx, val in enumerate(values, start=1):
        c = ws.cell(row=3, column=idx, value=_safe_xl_text(val))
        c.font = body_font
        c.alignment = left if idx in (1, 5) else center

    ws.freeze_panes = 'A3'
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64+idx)].width = width
    return True


def _write_report_summary_sheet(ws, data: dict) -> None:
    """Escribe la hoja 'Resumen' del reporte anual/periódico directamente desde datos estructurados.

    Construye cuatro bloques fijos (Ventas, Compras, Inventario, Corte de caja) con celdas
    reales de etiqueta/valor, sin parsear texto. Si mañana se agrega un bloque nuevo basta
    con añadirlo aquí; el resto del sistema no se ve afectado.
    """
    BLUE   = PatternFill(fill_type="solid", fgColor="1A73E8")
    GRAY   = PatternFill(fill_type="solid", fgColor="F2F2F2")
    HDR    = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    LBL    = Font(name="Calibri", size=10, bold=True)
    VAL    = Font(name="Calibri", size=10)
    CENTER = Alignment(horizontal="center", vertical="center")
    LEFT   = Alignment(horizontal="left",   vertical="center", indent=1)
    RIGHT  = Alignment(horizontal="right",  vertical="center")
    MONEY  = '"$"#,##0.00'

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 22

    sales     = data.get("sales",     {})
    purchases = data.get("purchases", {})
    inventory = data.get("inventory", {})
    cash      = data.get("cash",      {})

    # Cada bloque es: (título, [(etiqueta, valor, es_monetario), ...])
    blocks = [
        ("💰 Ventas", [
            ("Total vendido",            sales.get("total", 0),            True),
            ("Transacciones",            sales.get("transacciones", 0),    False),
            ("Ticket promedio",          sales.get("ticket_promedio", 0),  True),
            ("Método de pago más usado", sales.get("metodo_pago", "N/D"),  False),
            ("Utilidad estimada",        sales.get("utilidad", 0),         True),
        ]),
        ("🛒 Compras", [
            ("Total comprado", purchases.get("total", 0),   True),
            ("Órdenes",        purchases.get("ordenes", 0), False),
        ]),
        ("📦 Inventario", [
            ("Valor total del inventario",   inventory.get("valor_total", 0),              True),
            ("Productos con stock bajo",     len(inventory.get("low_rows", [])),           False),
            ("Productos sin movimiento",     len(inventory.get("no_move_rows", [])),       False),
        ]),
        ("🏦 Corte de caja", [
            ("Total del periodo", cash.get("total", 0), True),
        ]),
    ]

    row = 1
    for titulo, filas in blocks:
        # Encabezado del bloque
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
        c = ws.cell(row=row, column=1, value=titulo)
        c.font = HDR
        c.fill = BLUE
        c.alignment = CENTER
        ws.row_dimensions[row].height = 22
        row += 1

        for etiqueta, valor, es_monetario in filas:
            ws.row_dimensions[row].height = 18
            lbl_cell = ws.cell(row=row, column=1, value=etiqueta)
            lbl_cell.font = LBL
            lbl_cell.fill = GRAY
            lbl_cell.alignment = LEFT

            val_cell = ws.cell(row=row, column=2)
            val_cell.font = VAL
            if es_monetario:
                try:
                    val_cell.value = float(valor)
                except (TypeError, ValueError):
                    val_cell.value = valor
                val_cell.number_format = MONEY
                val_cell.alignment = RIGHT
            else:
                val_cell.value = valor
                val_cell.alignment = LEFT if isinstance(valor, str) else RIGHT

            row += 1

        row += 1  # Espacio entre bloques


def export_report_to_excel(parent, data: dict, detail_sheets: List[Tuple[str, List[str], List[Tuple[Any, ...]], bool]]):
    """Exporta el reporte completo a Excel con una hoja de Resumen estructurada.

    La hoja 'Resumen' se construye desde los diccionarios de datos (sales, purchases,
    inventory, cash), no desde el texto de pantalla. Las hojas de detalle se delegan
    a export_tables_to_excel para no duplicar lógica de formato.

    Esta función reemplaza la llamada directa a export_tables_to_excel en ReportsView
    para evitar que un bloque de texto multilinea se convierta en una sola celda de Excel.
    """
    folder = os.path.join(os.path.expanduser("~"), "Documents", "Reportes_Tienda")
    os.makedirs(folder, exist_ok=True)
    fecha_hoy = date.today()
    base_filename = f"reportes_{fecha_hoy.strftime('%d-%m-%Y')}"
    default_path = os.path.join(folder, f"{base_filename}.xlsx")

    # ── Construir workbook: primero el Resumen, luego las hojas de detalle ──
    wb = Workbook()
    ws_resumen = wb.active
    ws_resumen.title = "Resumen"
    _write_report_summary_sheet(ws_resumen, data)

    # Hojas de detalle: reutilizamos los estilos de export_tables_to_excel
    HDR_FONT   = Font(name="Calibri", size=11, bold=True,  color="FFFFFF")
    BODY_FONT  = Font(name="Calibri", size=10)
    TOTAL_FONT = Font(name="Calibri", size=10, bold=True)
    TOTAL_FILL = PatternFill(fill_type="solid", fgColor="D9E1F2")
    C_CENTER   = Alignment(horizontal="center",  vertical="center")
    C_RIGHT    = Alignment(horizontal="right",   vertical="center")
    C_LEFT     = Alignment(horizontal="left",    vertical="center", indent=1)

    for sheet_idx, (sheet_name, headers, rows, with_totals) in enumerate(detail_sheets):
        ws = wb.create_sheet(title=sheet_name[:31])
        headers, rows = _normalize_sheet_rows(headers, rows)

        money_col_idxs: set = set()
        date_col_idxs:  set = set()
        for c_idx, h in enumerate(headers, start=1):
            h_l = str(h or "").strip().lower()
            if h_l in _XL_MONEY_HDRS or any(kw in h_l for kw in ("total", "precio", "costo", "importe", "monto", "pago", "cambio", "utilidad", "descuento", "valor")):
                money_col_idxs.add(c_idx)
            if h_l in _XL_DATE_HDRS or h_l.startswith("fecha") or h_l == "dia" or h_l == "día":
                date_col_idxs.add(c_idx)

        ws.row_dimensions[1].height = 26
        for c_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=c_idx, value=h)
            cell.fill = BLUE_FILL
            cell.font = HDR_FONT
            cell.alignment = C_CENTER

        numeric_cols: set = set()
        for r_idx, row in enumerate(rows, start=2):
            ws.row_dimensions[r_idx].height = 20
            for c_idx, val in enumerate(row, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                cell.font = BODY_FONT

                if c_idx in date_col_idxs:
                    cell.value = _format_fecha_mx(val)
                    cell.alignment = C_CENTER
                elif c_idx in money_col_idxs:
                    num_val = None
                    try:
                        if val not in ("", None):
                            num_val = float(str(val).replace(",", "").replace("$", "").strip())
                    except (ValueError, TypeError):
                        pass
                    if num_val is not None:
                        cell.value = num_val
                        cell.number_format = '"$"#,##0.00'
                        cell.alignment = C_RIGHT
                        numeric_cols.add(c_idx)
                    else:
                        cell.value = "" if val is None else str(val)
                        cell.alignment = C_RIGHT
                elif isinstance(val, (int, float)):
                    cell.value = val
                    cell.number_format = "#,##0.##"
                    cell.alignment = C_RIGHT
                    numeric_cols.add(c_idx)
                else:
                    cell.value = "" if val is None else str(val)
                    cell.alignment = C_LEFT

        if with_totals and rows:
            total_row_idx = len(rows) + 2
            ws.row_dimensions[total_row_idx].height = 22
            tc = ws.cell(row=total_row_idx, column=1, value="Totales")
            tc.font = TOTAL_FONT
            tc.fill = TOTAL_FILL
            tc.alignment = C_LEFT
            for c_idx in numeric_cols:
                col_letter = get_column_letter(c_idx)
                c = ws.cell(row=total_row_idx, column=c_idx)
                c.value = f"=SUM({col_letter}2:{col_letter}{len(rows)+1})"
                c.font = TOTAL_FONT
                c.fill = TOTAL_FILL
                c.number_format = '"$"#,##0.00' if c_idx in money_col_idxs else "#,##0.##"
                c.alignment = C_RIGHT
            for c_idx in range(2, len(headers) + 1):
                if c_idx not in numeric_cols:
                    ec = ws.cell(row=total_row_idx, column=c_idx)
                    if not ec.fill or ec.fill.fill_type in (None, "none"):
                        ec.fill = TOTAL_FILL

        if rows:
            last_data_row = len(rows) + 1
            last_col = len(headers)
            tbl_ref = f"A1:{get_column_letter(last_col)}{last_data_row}"
            tbl = Table(displayName=f"TablaReporte{sheet_idx + 1}", ref=tbl_ref)
            tbl.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium9",
                showFirstColumn=False, showLastColumn=False,
                showRowStripes=True,  showColumnStripes=False,
            )
            ws.add_table(tbl)

        ws.freeze_panes = "A2"
        autosize_ws(ws)

    # ── Guardar con el mismo mecanismo de fallback que export_tables_to_excel ──
    try:
        path = default_path
        wb.save(path)
    except PermissionError:
        logger.exception("No se pudo guardar el reporte en: %s", default_path)
        alt_filename = f"{base_filename}_{datetime.now().strftime('%H%M%S')}.xlsx"
        alt_path = os.path.join(folder, alt_filename)
        try:
            wb.save(alt_path)
            path = alt_path
            QMessageBox.warning(parent, "Archivo en uso",
                "El archivo original estaba abierto o bloqueado. Se guardó una copia con otro nombre.")
        except PermissionError:
            logger.exception("No se pudo guardar con nombre alterno: %s", alt_path)
            save_path, _ = QFileDialog.getSaveFileName(
                parent, "Guardar archivo Excel", alt_path, "Archivos Excel (*.xlsx)")
            if not save_path:
                QMessageBox.information(parent, "Exportación cancelada", "No se guardó el archivo.")
                return None
            if not save_path.lower().endswith(".xlsx"):
                save_path += ".xlsx"
            wb.save(save_path)
            path = save_path

    QMessageBox.information(parent, "Excel generado", f"Archivo guardado en:\n{path}")
    ensure_folder_and_open(os.path.dirname(path))
    return path


def export_tables_to_excel(parent, file_prefix: str, sheets: List[Tuple[str, List[str], List[Tuple[Any, ...]], bool]]):
    """Exporta una o varias tablas del sistema a un archivo Excel con formato profesional."""
    folder = os.path.join(os.path.expanduser("~"), "Documents", "Reportes_Tienda")
    os.makedirs(folder, exist_ok=True)
    fecha_hoy = date.today()
    base_filename = f"{file_prefix}_{fecha_hoy.strftime('%d-%m-%Y')}"
    default_path = os.path.join(folder, f"{base_filename}.xlsx")

    # Estilos
    HDR_FONT   = Font(name="Calibri", size=11, bold=True,  color="FFFFFF")
    BODY_FONT  = Font(name="Calibri", size=10)
    TOTAL_FONT = Font(name="Calibri", size=10, bold=True)
    TOTAL_FILL = PatternFill(fill_type="solid", fgColor="D9E1F2")
    C_CENTER   = Alignment(horizontal="center",  vertical="center")
    C_RIGHT    = Alignment(horizontal="right",   vertical="center")
    C_LEFT     = Alignment(horizontal="left",    vertical="center", indent=1)

    wb = Workbook()
    first = True
    for sheet_idx, (sheet_name, headers, rows, with_totals) in enumerate(sheets):
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = sheet_name[:31]

        headers, rows = _normalize_sheet_rows(headers, rows)

        # Detectar columnas monetarias y de fecha por encabezado
        money_col_idxs: set = set()
        date_col_idxs:  set = set()
        for c_idx, h in enumerate(headers, start=1):
            h_l = str(h or "").strip().lower()
            if h_l in _XL_MONEY_HDRS or any(kw in h_l for kw in ("total", "precio", "costo", "importe", "monto", "pago", "cambio", "utilidad", "descuento", "valor")):
                money_col_idxs.add(c_idx)
            if h_l in _XL_DATE_HDRS or h_l.startswith("fecha") or h_l == "dia" or h_l == "día":
                date_col_idxs.add(c_idx)

        if _apply_summary_layout(ws, headers, rows, HDR_FONT, BODY_FONT, BLUE_FILL, C_CENTER, C_LEFT):
            continue

        # Encabezados
        ws.row_dimensions[1].height = 26
        for c_idx, h in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=c_idx, value=h)
            cell.fill = BLUE_FILL
            cell.font = HDR_FONT
            cell.alignment = C_CENTER

        # Datos
        numeric_cols: set = set()
        for r_idx, row in enumerate(rows, start=2):
            ws.row_dimensions[r_idx].height = 20
            for c_idx, val in enumerate(row, start=1):
                cell = ws.cell(row=r_idx, column=c_idx)
                cell.font = BODY_FONT

                if c_idx in date_col_idxs:
                    # Guardar como texto con formato mexicano
                    cell.value = _format_fecha_mx(val)
                    cell.alignment = C_CENTER

                elif c_idx in money_col_idxs:
                    # Convertir a número real para que Excel pueda filtrar y sumar
                    num_val = None
                    try:
                        if val not in ("", None):
                            num_val = float(
                                str(val).replace(",", "").replace("$", "").strip()
                            )
                    except (ValueError, TypeError):
                        pass
                    if num_val is not None:
                        cell.value = num_val
                        cell.number_format = '"$"#,##0.00'
                        cell.alignment = C_RIGHT
                        numeric_cols.add(c_idx)
                    else:
                        cell.value = "" if val is None else str(val)
                        cell.alignment = C_RIGHT

                elif isinstance(val, (int, float)):
                    cell.value = val
                    cell.number_format = "#,##0.##"
                    cell.alignment = C_RIGHT
                    numeric_cols.add(c_idx)

                else:
                    cell.value = "" if val is None else str(val)
                    cell.alignment = C_LEFT

        # Fila de totales
        if with_totals and rows:
            total_row = len(rows) + 2
            ws.row_dimensions[total_row].height = 22
            tc = ws.cell(row=total_row, column=1, value="Totales")
            tc.font = TOTAL_FONT
            tc.fill = TOTAL_FILL
            tc.alignment = C_LEFT
            for c_idx in numeric_cols:
                col_letter = get_column_letter(c_idx)
                c = ws.cell(row=total_row, column=c_idx)
                c.value = f"=SUM({col_letter}2:{col_letter}{len(rows)+1})"
                c.font = TOTAL_FONT
                c.fill = TOTAL_FILL
                if c_idx in money_col_idxs:
                    c.number_format = '"$"#,##0.00'
                    c.alignment = C_RIGHT
                else:
                    c.number_format = "#,##0.##"
                    c.alignment = C_RIGHT
            # Rellenar el resto de la fila de totales con el fill
            for c_idx in range(2, len(headers) + 1):
                if c_idx not in numeric_cols:
                    ec = ws.cell(row=total_row, column=c_idx)
                    if not ec.fill or ec.fill.fill_type in (None, "none"):
                        ec.fill = TOTAL_FILL

        # Tabla estructurada de Excel (banding + filtros automáticos)
        if rows:
            last_data_row = len(rows) + 1  # encabezado + datos (sin fila total)
            last_col = len(headers)
            tbl_ref = f"A1:{get_column_letter(last_col)}{last_data_row}"
            tbl = Table(
                displayName=f"Tabla{sheet_idx + 1}",
                ref=tbl_ref
            )
            tbl.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium9",
                showFirstColumn=False,
                showLastColumn=False,
                showRowStripes=True,
                showColumnStripes=False,
            )
            ws.add_table(tbl)

        # Congelar encabezado
        ws.freeze_panes = "A2"
        autosize_ws(ws)

    # Guardar archivo
    try:
        path = default_path
        wb.save(path)
    except PermissionError:
        logger.exception("No se pudo guardar el Excel en la ruta por defecto: %s", default_path)
        alt_filename = f"{base_filename}_{datetime.now().strftime('%H%M%S')}.xlsx"
        alt_path = os.path.join(folder, alt_filename)
        try:
            wb.save(alt_path)
            path = alt_path
            QMessageBox.warning(
                parent,
                "Archivo en uso",
                "El archivo original estaba abierto o bloqueado. Se guardó una copia con otro nombre."
            )
        except PermissionError:
            logger.exception("No se pudo guardar ni siquiera con nombre alterno en: %s", alt_path)
            save_path, _ = QFileDialog.getSaveFileName(
                parent,
                "Guardar archivo Excel",
                alt_path,
                "Archivos Excel (*.xlsx)"
            )
            if not save_path:
                QMessageBox.information(parent, "Exportación cancelada", "No se guardó el archivo.")
                return None
            if not save_path.lower().endswith('.xlsx'):
                save_path += '.xlsx'
            wb.save(save_path)
            path = save_path

    QMessageBox.information(parent, "Excel generado", f"Archivo guardado en:\n{path}")
    ensure_folder_and_open(os.path.dirname(path))
    return path


def table_widget_to_rows(table: QTableWidget) -> Tuple[List[str], List[Tuple[Any, ...]]]:
    """Convierte una QTableWidget en una estructura de filas para exportación."""
    headers = []
    for c in range(table.columnCount()):
        item = table.horizontalHeaderItem(c)
        headers.append(item.text() if item else f"Columna {c+1}")
    rows = []
    for r in range(table.rowCount()):
        row = []
        for c in range(table.columnCount()):
            item = table.item(r, c)
            row.append(item.text() if item else "")
        rows.append(tuple(row))
    return headers, rows



def _open_file_directly(file_path: str):
    """Abre un archivo directamente con la aplicación predeterminada del sistema."""
    try:
        if os.name == "nt":
            os.startfile(file_path)
        else:
            subprocess.Popen(["xdg-open", file_path])
    except Exception:
        logger.exception("No se pudo abrir el archivo: %s", file_path)


def export_text_to_pdf(parent, file_prefix: str, title: str, text_content: str):
    """Genera un PDF con formato profesional y lo abre automáticamente."""
    folder = os.path.join(os.path.expanduser("~"), "Documents", "Reportes_Tienda")
    os.makedirs(folder, exist_ok=True)
    fecha_hoy = date.today()
    base_name = f"{file_prefix}_{fecha_hoy.strftime('%d-%m-%Y')}"
    path = os.path.join(folder, f"{base_name}.pdf")
    alt_path = path if not os.path.exists(path) else os.path.join(
        folder, f"{base_name}_{datetime.now().strftime('%H%M%S')}.pdf"
    )

    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(alt_path)
    printer.setPageSize(QPrinter.Letter)

    # ── Construir HTML con estilo profesional ──────────────────────────────────
    escaped = (
        text_content
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    # Convertir líneas de sección (sin guión) en sub-encabezados y el resto en
    # párrafos con viñeta para mayor legibilidad dentro del PDF.
    html_lines = []
    for raw_line in escaped.splitlines():
        line = raw_line.strip()
        if not line:
            html_lines.append("<br/>")
        elif line.startswith("- "):
            html_lines.append(
                f"<p style='margin:2px 0 2px 18px; color:#333;'>"
                f"&#8226; {line[2:]}</p>"
            )
        elif ":" not in line and len(line) < 60:
            html_lines.append(
                f"<p style='margin:10px 0 3px 0; font-size:11pt; font-weight:bold;"
                f" color:#1a1a2e; border-bottom:1px solid #cccccc; padding-bottom:2px;'>"
                f"{line}</p>"
            )
        else:
            html_lines.append(f"<p style='margin:2px 0; color:#444;'>{line}</p>")
    body_html = "\n".join(html_lines)

    fecha_impresion = fecha_hoy.strftime("%d/%m/%Y")
    safe_html = f"""
    <html>
    <head>
      <meta charset='utf-8'/>
      <style>
        body  {{ font-family: 'Segoe UI', Arial, sans-serif; font-size: 10pt;
                 color: #222; margin: 0; padding: 0; }}
        .hdr  {{ background:#1a1a2e; color:#ffffff; padding:12px 16px 8px 16px;
                 border-bottom:3px solid #4a90d9; }}
        .hdr h1 {{ margin:0; font-size:15pt; }}
        .hdr .sub {{ font-size:9pt; color:#aad4f5; margin-top:3px; }}
        .content {{ padding: 14px 18px; }}
        .footer {{ font-size:8pt; color:#999; text-align:right;
                   border-top:1px solid #ddd; padding: 6px 18px; }}
      </style>
    </head>
    <body>
      <div class='hdr'>
        <h1>{title}</h1>
        <div class='sub'>Generado el {fecha_impresion}</div>
      </div>
      <div class='content'>
        {body_html}
      </div>
      <div class='footer'>{title} &mdash; {fecha_impresion}</div>
    </body>
    </html>
    """

    doc = QTextDocument()
    doc.setHtml(safe_html)
    doc.print_(printer)

    QMessageBox.information(parent, "PDF generado", f"Archivo guardado en:\n{alt_path}")
    # Abrir el PDF directamente (no solo la carpeta)
    _open_file_directly(alt_path)
    return alt_path




def fetch_sales_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de ventas para el periodo indicado: total, transacciones, ticket promedio, método de pago más usado, utilidad bruta y top 10 productos."""
    total_row = db_fetchone("SELECT ISNULL(SUM(total),0), COUNT(*) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));", (fecha_ini, fecha_fin))
    total = safe_float(total_row[0] if total_row else 0)
    trans = safe_int(total_row[1] if total_row else 0)
    avg = total / trans if trans else 0.0
    mp_row = db_fetchone("SELECT TOP 1 metodo_pago, COUNT(*) c FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date)) GROUP BY metodo_pago ORDER BY c DESC, metodo_pago;", (fecha_ini, fecha_fin))
    metodo = str(mp_row[0]) if mp_row and mp_row[0] else "N/D"
    utilidad_row = fetch_first_working([
        ("""
            SELECT ISNULL(SUM(d.cantidad * (d.precio - CASE WHEN LOWER(ISNULL(p.unidad_medida,'pieza'))='granel' THEN ISNULL(p.costo_promedio, p.precio_compra)/1000.0 ELSE ISNULL(p.costo_promedio, p.precio_compra) END)),0) AS utilidad
            FROM dbo.venta_detalle d
            INNER JOIN dbo.venta v ON v.id_venta = d.id_venta
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date));
        """, (fecha_ini, fecha_fin)),
        ("""
            SELECT ISNULL(SUM(d.cantidad * (d.precio - CASE WHEN LOWER(ISNULL(p.unidad_medida,'pieza'))='granel' THEN ISNULL(p.costo_promedio, p.precio_compra)/1000.0 ELSE ISNULL(p.costo_promedio, p.precio_compra) END)),0) AS utilidad
            FROM dbo.detalle_venta d
            INNER JOIN dbo.venta v ON v.id_venta = d.id_venta
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date));
        """, (fecha_ini, fecha_fin)),
    ], ["utilidad"])[1]
    utilidad = safe_float(utilidad_row[0][0] if utilidad_row else 0)
    top_cols, top_rows = fetch_first_working([
        ("""
            SELECT TOP 10 p.nombre, SUM(d.cantidad) AS cantidad, SUM(d.cantidad * d.precio) AS monto
            FROM dbo.venta_detalle d
            INNER JOIN dbo.venta v ON v.id_venta = d.id_venta
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
            GROUP BY p.nombre
            ORDER BY SUM(d.cantidad) DESC, SUM(d.cantidad * d.precio) DESC;
        """, (fecha_ini, fecha_fin)),
        ("""
            SELECT TOP 10 p.nombre, SUM(d.cantidad) AS cantidad, SUM(d.cantidad * d.precio) AS monto
            FROM dbo.detalle_venta d
            INNER JOIN dbo.venta v ON v.id_venta = d.id_venta
            LEFT JOIN dbo.producto p ON p.id_producto = d.id_producto
            WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
            GROUP BY p.nombre
            ORDER BY SUM(d.cantidad) DESC, SUM(d.cantidad * d.precio) DESC;
        """, (fecha_ini, fecha_fin)),
        ("""
            SELECT TOP 10 producto AS nombre, SUM(cantidad) AS cantidad, SUM(cantidad * precio) AS monto
            FROM dbo.v_venta_detalle
            WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
            GROUP BY producto
            ORDER BY SUM(cantidad) DESC, SUM(cantidad * precio) DESC;
        """, (fecha_ini, fecha_fin)),
    ], ["nombre", "cantidad", "monto"])
    return {"total": total, "transacciones": trans, "ticket_promedio": avg, "metodo_pago": metodo, "top_cols": top_cols, "top_rows": top_rows, "utilidad": utilidad}


def fetch_purchase_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de compras para el periodo indicado: total gastado, número de órdenes y top proveedores por monto."""
    total_row = db_fetchone("SELECT ISNULL(SUM(total),0), COUNT(*) FROM dbo.compra WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));", (fecha_ini, fecha_fin))
    total = safe_float(total_row[0] if total_row else 0)
    ordenes = safe_int(total_row[1] if total_row else 0)
    prov_cols, prov_rows = db_fetchall("""
        SELECT TOP 5 p.nombre, SUM(c.total) AS monto
        FROM dbo.compra c
        LEFT JOIN dbo.proveedor p ON p.id_proveedor = c.id_proveedor
        WHERE c.fecha >= CAST(? AS date) AND c.fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY p.nombre
        ORDER BY SUM(c.total) DESC;
    """, (fecha_ini, fecha_fin))
    return {"total": total, "ordenes": ordenes, "prov_cols": prov_cols, "prov_rows": prov_rows}


def fetch_inventory_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de inventario: productos con stock bajo, sin movimiento
    en el periodo y valor total del inventario."""
    low_cols, low_rows = db_fetchall(
        "SELECT id_producto, nombre, stock, precio_venta FROM dbo.producto "
        "WHERE ISNULL(eliminado,0)=0 "
        "AND stock <= CASE WHEN ISNULL(stock_minimo,0) > 0 THEN stock_minimo ELSE 5 END "
        "ORDER BY stock ASC, nombre;"
    )
    no_move_cols, no_move_rows = fetch_first_working([
        ("""
            SELECT p.id_producto, p.nombre, p.stock
            FROM dbo.producto p
            WHERE ISNULL(p.eliminado,0)=0 AND NOT EXISTS (
                SELECT 1
                FROM dbo.venta_detalle vd
                INNER JOIN dbo.venta v ON v.id_venta = vd.id_venta
                WHERE vd.id_producto = p.id_producto AND v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
            )
            AND NOT EXISTS (
                SELECT 1
                FROM dbo.compra_detalle cd
                INNER JOIN dbo.compra c ON c.id_compra = cd.id_compra
                WHERE cd.id_producto = p.id_producto AND c.fecha >= CAST(? AS date) AND c.fecha < DATEADD(day, 1, CAST(? AS date))
            )
            ORDER BY p.nombre;
        """, (fecha_ini, fecha_fin, fecha_ini, fecha_fin)),
        ("""
            SELECT p.id_producto, p.nombre, p.stock
            FROM dbo.producto p
            WHERE ISNULL(p.eliminado,0)=0 AND NOT EXISTS (
                SELECT 1
                FROM dbo.detalle_venta vd
                INNER JOIN dbo.venta v ON v.id_venta = vd.id_venta
                WHERE vd.id_producto = p.id_producto AND v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
            )
            AND NOT EXISTS (
                SELECT 1
                FROM dbo.detalle_compra cd
                INNER JOIN dbo.compra c ON c.id_compra = cd.id_compra
                WHERE cd.id_producto = p.id_producto AND c.fecha >= CAST(? AS date) AND c.fecha < DATEADD(day, 1, CAST(? AS date))
            )
            ORDER BY p.nombre;
        """, (fecha_ini, fecha_fin, fecha_ini, fecha_fin)),
    ], ["id_producto", "nombre", "stock"])
    value_row = db_fetchone(
        "SELECT ISNULL(SUM(CASE WHEN LOWER(ISNULL(unidad_medida,'pieza'))='granel' "
        "THEN (ISNULL(stock,0)/1000.0) * ISNULL(precio_venta,0) "
        "ELSE ISNULL(stock,0) * ISNULL(precio_venta,0) END),0) "
        "FROM dbo.producto WHERE ISNULL(eliminado,0)=0;"
    )
    total_value = safe_float(value_row[0] if value_row else 0)
    return {
        "low_cols":      low_cols,
        "low_rows":      low_rows,
        "no_move_cols":  no_move_cols,
        "no_move_rows":  no_move_rows,
        "valor_total":   total_value,
    }

def fetch_cash_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene el resumen de ingresos en caja por método de pago para el periodo indicado."""
    cols, rows = db_fetchall("""
        SELECT metodo_pago, ISNULL(SUM(total),0) AS total
        FROM dbo.venta
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY metodo_pago
        ORDER BY metodo_pago;
    """, (fecha_ini, fecha_fin))
    total = sum(safe_float(r[1]) for r in rows)
    return {"cols": cols, "rows": rows, "total": total}


def fetch_dashboard_metrics():
    """Obtiene todas las métricas del dashboard ejecutivo: ventas del día vs ayer, conteo de transacciones, stock bajo/agotado, últimas ventas y gráfica semanal."""
    today = date.today()
    yesterday = today - timedelta(days=1)
    h1, h2 = today.isoformat(), yesterday.isoformat()
    sold_today = safe_float((db_fetchone("SELECT ISNULL(SUM(total),0) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));", (h1, h1)) or [0])[0])
    sold_yesterday = safe_float((db_fetchone("SELECT ISNULL(SUM(total),0) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));", (h2, h2)) or [0])[0])
    sales_count = safe_int((db_fetchone("SELECT COUNT(*) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));", (h1, h1)) or [0])[0])
    low_stock = safe_int((db_fetchone("SELECT COUNT(*) FROM dbo.producto WHERE ISNULL(eliminado,0)=0 AND stock > 0 AND stock <= CASE WHEN ISNULL(stock_minimo,0) > 0 THEN stock_minimo ELSE 5 END;", ()) or [0])[0])
    out_stock = safe_int((db_fetchone("SELECT COUNT(*) FROM dbo.producto WHERE ISNULL(eliminado,0)=0 AND stock=0;", ()) or [0])[0])
    ult_cols, ult_rows = db_fetchall("""
        SELECT TOP 5 v.id_venta, ISNULL(c.nombre,'Público general') AS cliente, v.total, v.metodo_pago
        FROM dbo.venta v
        LEFT JOIN dbo.cliente c ON c.id_cliente = v.id_cliente
        WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
        ORDER BY v.fecha DESC, v.id_venta DESC;
    """, (h1, h1))
    top_cols, top_rows = fetch_first_working([
        ("""
            SELECT TOP 5 p.nombre, SUM(vd.cantidad) AS cantidad, SUM(vd.cantidad * vd.precio) AS monto
            FROM dbo.venta_detalle vd
            INNER JOIN dbo.venta v ON v.id_venta = vd.id_venta
            LEFT JOIN dbo.producto p ON p.id_producto = vd.id_producto
            WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
            GROUP BY p.nombre
            ORDER BY SUM(vd.cantidad) DESC;
        """, (h1, h1)),
        ("""
            SELECT TOP 5 p.nombre, SUM(vd.cantidad) AS cantidad, SUM(vd.cantidad * vd.precio) AS monto
            FROM dbo.detalle_venta vd
            INNER JOIN dbo.venta v ON v.id_venta = vd.id_venta
            LEFT JOIN dbo.producto p ON p.id_producto = vd.id_producto
            WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
            GROUP BY p.nombre
            ORDER BY SUM(vd.cantidad) DESC;
        """, (h1, h1)),
    ], ["nombre", "cantidad", "monto"])

    start_7 = today - timedelta(days=6)
    _, daily_rows = db_fetchall("""
        SELECT CAST(fecha AS date) AS fecha, ISNULL(SUM(total),0) AS total
        FROM dbo.venta
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY CAST(fecha AS date)
        ORDER BY CAST(fecha AS date);
    """, (start_7.isoformat(), today.isoformat()))
    day_map = {str(r[0]): safe_float(r[1]) for r in daily_rows}
    chart_week = []
    for i in range(7):
        d = start_7 + timedelta(days=i)
        chart_week.append((d.strftime('%d/%m'), day_map.get(d.isoformat(), 0.0)))

    pay_cols, pay_rows = db_fetchall("""
        SELECT ISNULL(metodo_pago,'N/D') AS metodo_pago, ISNULL(SUM(total),0) AS total
        FROM dbo.venta
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY metodo_pago
        ORDER BY metodo_pago;
    """, (h1, h1))
    if not pay_rows:
        pay_cols = ["metodo_pago", "total"]
        pay_rows = [("Sin ventas", 0.0)]

    if not top_rows:
        top_cols = ["nombre", "cantidad", "monto"]
        top_rows = [("Sin datos", 0.0, 0.0)]

    return {
        "total_hoy": sold_today,
        "comparativa_pct": percent_change(sold_today, sold_yesterday),
        "ventas_hoy": sales_count,
        "stock_bajo": low_stock,
        "agotados": out_stock,
        "ult_cols": ult_cols,
        "ult_rows": ult_rows,
        "top_cols": top_cols,
        "top_rows": top_rows,
        "pay_cols": pay_cols,
        "pay_rows": pay_rows,
        "chart_week": chart_week,
    }


def build_sale_ticket_html(id_venta: int, cashier_name: str) -> str:
    from backend.branding import leer_marca
    import base64

    marca = leer_marca()
    from html import escape

    row = db_fetchone("""
        SELECT TOP 1
            v.id_venta,
            v.fecha,
            v.total,
            v.metodo_pago,
            ISNULL(c.nombre,'Público general'),
            ISNULL(e.nombre, ?),
            v.pago_recibido,
            v.cambio
        FROM dbo.venta v
        LEFT JOIN dbo.cliente c ON c.id_cliente = v.id_cliente
        LEFT JOIN dbo.empleado e ON e.id_empleado = v.id_empleado
        WHERE v.id_venta=?;
    """, (cashier_name, id_venta))

    cols, rows = fetch_sale_detail(id_venta)

    fecha = row[1] if row else None
    fecha_txt = fecha.strftime("%d/%m/%Y") if fecha else ""
    hora_txt = fecha.strftime("%H:%M:%S") if fecha else ""
    folio_txt = f"{int(id_venta):06d}" if str(id_venta).isdigit() else str(id_venta)

    total_header = safe_float(row[2] if row else 0)
    metodo = str(row[3] if row else "")
    cliente = str(row[4] if row else "")
    empleado = str(row[5] if row else "")
    metodo_label = metodo.replace("_", " ").strip().title() if metodo else "N/D"

    pago = f"${safe_float(row[6]):.2f}" if row and row[6] is not None else "N/D"
    cambio = f"${safe_float(row[7]):.2f}" if row and row[7] is not None else "N/D"

    logo_html = ""
    try:
        logo_uri = ""
        if marca.principal:
            logo_uri = "data:image/png;base64," + base64.b64encode(marca.principal).decode("ascii")
        elif logo_path := resolve_logo_path():
            from PyQt5.QtCore import QUrl
            logo_uri = QUrl.fromLocalFile(logo_path).toString()

        if logo_uri:
            logo_html = f"""
            <div class="logo">
                <img src="{logo_uri}" width="100" style="max-width:100px; height:auto;">
            </div>
            """
    except Exception:
        logo_html = ""

    html = f"""
    <html>
    <head>
    <meta charset="utf-8">
    <style>
        @page {{
            size: 80mm auto;
            margin: 0;
        }}
        html {{
            margin: 0;
            padding: 0;
            width: 80mm;
            background: #ffffff;
        }}
        * {{
            box-sizing: border-box;
        }}
        body {{
            font-family: "Courier New", monospace;
            font-size: 7pt;
            line-height: 1.06;
            width: 68mm;
            margin: 0 auto;
            padding: 1mm 2mm 1.5mm 2mm;
            box-sizing: border-box;
            color: #111111;
            background: #ffffff;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            table-layout: fixed;
        }}
        td {{
            padding: 0;
            vertical-align: top;
            overflow-wrap: anywhere;
            word-break: break-word;
        }}
        .logo {{
            text-align: center;
            margin: 0 0 1mm 0;
        }}
        .center {{ text-align: center; }}
        .right {{ text-align: right; }}
        .bold {{ font-weight: bold; }}
        .store {{
            text-align: center;
            font-size: 8pt;
            font-weight: bold;
            letter-spacing: 0;
            margin: 0;
        }}
        .subtle {{
            text-align: center;
            font-size: 6.5pt;
            margin: 0;
        }}
        .badge {{
            text-align: center;
            font-size: 7pt;
            font-weight: bold;
            border-top: 1px dashed #000;
            border-bottom: 1px dashed #000;
            padding: 1px 0;
            margin: 1mm 0;
        }}
        .line {{
            border-top: 1px dashed #000;
            margin: 1mm 0;
        }}
        .meta td {{
            font-size: 6.7pt;
            line-height: 1.06;
            vertical-align: top;
        }}
        .meta .label {{
            width: 24%;
            font-weight: bold;
        }}
        .meta .value {{
            width: 76%;
            text-align: right;
        }}
        .section {{
            text-align: center;
            font-size: 6.8pt;
            font-weight: bold;
            letter-spacing: 0;
            margin: 1mm 0;
        }}
        .total {{
            font-size: 9pt;
            font-weight: bold;
        }}
        .item-name {{
            font-weight: bold;
            margin-top: 1mm;
            font-size: 6.9pt;
            line-height: 1.06;
            overflow-wrap: anywhere;
            word-break: break-word;
        }}
        .item-row td {{
            padding: 0;
            font-size: 6.7pt;
            line-height: 1.04;
        }}
        .item-row .desc {{
            width: 70%;
        }}
        .item-row .amount {{
            width: 30%;
            text-align: right;
            white-space: nowrap;
        }}
        .total-box {{
            border-top: 1px solid #000;
            border-bottom: 1px solid #000;
            padding: 1mm 0;
            margin: 1.5mm 0 1mm 0;
        }}
        .thanks {{
            text-align: center;
            font-size: 7pt;
            line-height: 1.08;
            font-weight: bold;
            margin-top: 1mm;
        }}
        .foot {{
            text-align: center;
            font-size: 6.5pt;
            margin-top: 0.5mm;
        }}
    </style>
    </head>
    <body>

        {logo_html}

        <div class="store">{escape(marca.titulo)}</div>
        <div class="badge">FOLIO #{folio_txt}</div>

        <table width="100%" cellspacing="0" cellpadding="0" class="meta">
            <tr>
                <td class="label">Fecha</td>
                <td class="value">{fecha_txt} {hora_txt}</td>
            </tr>
            <tr>
                <td class="label">Pago</td>
                <td class="value">{escape(metodo_label)}</td>
            </tr>
            <tr>
                <td class="label">Rec/Cmb</td>
                <td class="value">{pago} / {cambio}</td>
            </tr>
        </table>

        <div class="line"></div>
        <div class="section">ARTICULOS</div>
    """

    detail_total = 0.0
    idx_nombre = cols.index("nombre") if "nombre" in cols else None
    idx_unidad = cols.index("unidad_medida") if "unidad_medida" in cols else None
    idx_cantidad = cols.index("cantidad") if "cantidad" in cols else None
    idx_precio = cols.index("precio") if "precio" in cols else None
    idx_desc = cols.index("descuento_aplicado") if "descuento_aplicado" in cols else None

    for r in rows:
        nombre = escape(str(r[idx_nombre])) if idx_nombre is not None else "Producto"
        unidad = r[idx_unidad] if idx_unidad is not None else None
        cantidad = safe_float(r[idx_cantidad]) if idx_cantidad is not None else 0.0
        # fetch_sale_detail() ya normaliza el precio para pantalla.
        # En granel, el detalle se guarda en BD por gramo para que SQL calcule bien,
        # pero aquí ya viene convertido nuevamente a precio por kg. No volver a usar
        # db_price_to_ui(), porque eso multiplica el precio por 1000 otra vez y provoca
        # importes de miles de pesos en el ticket.
        precio = safe_float(r[idx_precio]) if idx_precio is not None else 0.0
        descuento = safe_float(r[idx_desc]) if idx_desc is not None else 0.0
        subtotal = calc_line_amount(cantidad, unidad, precio)
        total_linea = max(0.0, subtotal - descuento)
        detail_total += total_linea
        cantidad_txt = format_qty_value(cantidad, unidad)
        precio_txt = f"${precio:.2f}/kg" if is_granel_unit(unidad) else f"${precio:.2f}"

        html += f"""
        <div class="item-name">{nombre}</div>
        <table width="100%" cellspacing="0" cellpadding="0" class="item-row">
            <tr>
                <td class="desc">{cantidad_txt} x {precio_txt}</td>
                <td class="amount">${total_linea:.2f}</td>
            </tr>
        </table>
        """
        if descuento > 0:
            html += f"""
        <table width="100%" cellspacing="0" cellpadding="0" class="item-row">
            <tr>
                <td>Descuento aplicado</td>
                <td align="right">-${descuento:.2f}</td>
            </tr>
        </table>
            """

    total = round(detail_total, 2) if detail_total > 0 else round(total_header, 2)

    html += f"""
        <div class="total-box">
            <table width="100%" cellspacing="0" cellpadding="0" class="total">
                <tr>
                    <td>TOTAL</td>
                    <td align="right">${total:.2f}</td>
                </tr>
            </table>
        </div>

        <div class="thanks">GRACIAS POR TU COMPRA</div>
        <div class="foot">VUELVA PRONTO</div>

    </body>
    </html>
    """

    return html


def open_sale_ticket_dialog(parent, id_venta: int, cashier_name: str = "", title: Optional[str] = None):
    """Construye y muestra el diálogo de ticket de venta con opción de impresión."""
    html = build_sale_ticket_html(int(id_venta), cashier_name or "")
    dlg = TicketDialog(html, parent, window_title=title or f"Ticket de venta #{id_venta}")
    dlg.exec_()


def print_sale_ticket_direct(parent, id_venta: int, cashier_name: str = "") -> bool:
    """Imprime el ticket de venta directo en la térmica configurada."""
    html = build_sale_ticket_html(int(id_venta), cashier_name or "")
    dlg = TicketDialog(html, parent, window_title=f"Ticket de venta #{id_venta}")
    return bool(dlg.print_direct())


# =====================================================================================
# WORKER GENÉRICO PARA CONSULTAS PESADAS (evita congelar la UI)
# =====================================================================================
class DataWorker(QThread):
    """Ejecuta una función de carga de datos en un hilo secundario.

    Señales:
        resultado (object): emitida con el valor retornado por `fn`.
        error     (str):    emitida si `fn` lanza una excepción.

    Uso seguro:
        Siempre guardar la referencia en un atributo de instancia para evitar que
        el GC destruya el objeto mientras el hilo todavía está corriendo.
        Llamar a `safe_start` en lugar de `start` para desconectar workers anteriores.
    """
    resultado = pyqtSignal(object)
    error     = pyqtSignal(str)

    # Registro global de workers activos para que el GC no los destruya prematuramente
    _active: List["DataWorker"] = []

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self._fn     = fn
        self._args   = args
        self._kwargs = kwargs
        self._cancel_requested = False

    def run(self):
        try:
            result = self._fn(*self._args, **self._kwargs)
            if not self._cancel_requested:
                self.resultado.emit(result)
        except Exception as exc:
            logger.exception("DataWorker error en %s", self._fn.__name__)
            if not self._cancel_requested:
                self.error.emit(str(exc))
        finally:
            # Eliminar de la lista de activos cuando termina
            try:
                DataWorker._active.remove(self)
            except ValueError:
                pass

    def cancel(self):
        """Marca el worker como obsoleto para ignorar su resultado."""
        self._cancel_requested = True

    def safe_start(self):
        """Registra el worker en la lista de activos y lo inicia."""
        DataWorker._active.append(self)
        self.finished.connect(self.deleteLater)
        self.start()


def start_managed_worker(owner, attr_name: str, worker: DataWorker, on_result, on_error=None):
    """Arranca un worker y evita que resultados viejos pisen la UI."""
    previous = getattr(owner, attr_name, None)
    if isinstance(previous, DataWorker) and previous.isRunning():
        previous.cancel()

    token_attr = f"{attr_name}_token"
    token = object()
    setattr(owner, token_attr, token)
    setattr(owner, attr_name, worker)

    def _is_current() -> bool:
        return getattr(owner, token_attr, None) is token and getattr(owner, attr_name, None) is worker

    def _handle_result(result):
        if _is_current():
            on_result(result)

    def _handle_error(error):
        if _is_current():
            if on_error:
                on_error(error)
            else:
                show_error(owner, "Error", error)

    def _cleanup():
        if getattr(owner, attr_name, None) is worker:
            setattr(owner, attr_name, None)

    worker.resultado.connect(_handle_result)
    worker.error.connect(_handle_error)
    worker.finished.connect(_cleanup)
    worker.safe_start()
    return worker


def start_coalesced_worker(owner, attr_name: str, worker: DataWorker, on_result, on_error=None):
    """Ejecuta solo un worker por vista y deja pendiente la ultima recarga solicitada."""
    previous = getattr(owner, attr_name, None)
    pending_attr = f"{attr_name}_pending"
    if isinstance(previous, DataWorker) and previous.isRunning():
        previous.cancel()
        setattr(owner, pending_attr, (worker, on_result, on_error))
        return previous

    setattr(owner, pending_attr, None)
    active = start_managed_worker(owner, attr_name, worker, on_result, on_error)

    def _start_pending():
        pending = getattr(owner, pending_attr, None)
        if pending is None:
            return
        setattr(owner, pending_attr, None)
        next_worker, next_result, next_error = pending
        start_coalesced_worker(owner, attr_name, next_worker, next_result, next_error)

    active.finished.connect(_start_pending)
    return active


class TicketDialog(QDialog):
    """Ventana para visualizar e imprimir tickets de venta o compra."""
    TICKET_WIDTH_MM = 80.0
    TICKET_MIN_HEIGHT_MM = 45.0
    TICKET_BOTTOM_FEED_MM = 5.0
    TICKET_MAX_HEIGHT_MM = 3200.0

    def __init__(self, html: str, parent=None, window_title: str = "Ticket de venta"):
        """Inicializa la clase `TicketDialog`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.ticket_html = html
        self.ticket_height_mm = None
        self.setWindowTitle(window_title)
        self.resize(560, 760)
        layout = QVBoxLayout(self)
        self.editor = QTextEdit()
        self.editor.setReadOnly(True)
        self.editor.setStyleSheet("background:#ececec;")
        self.editor.setHtml(html)
        layout.addWidget(self.editor)
        row = QHBoxLayout()
        row.addStretch()
        btn_print = QPushButton("Vista previa")
        btn_close = QPushButton("Cerrar")
        btn_print.setObjectName("mainButton")
        btn_print.clicked.connect(self.print_ticket)
        btn_close.clicked.connect(self.accept)
        row.addWidget(btn_print)
        row.addWidget(btn_close)
        layout.addLayout(row)

    def print_ticket(self):
        """Abre la vista previa real de impresión antes de mandar el ticket."""
        printer = QPrinter(QPrinter.PrinterResolution)
        ticket_height_mm = self._ticket_height_mm()
        self._configure_ticket_printer(printer, ticket_height_mm)
        preview = QPrintPreviewDialog(printer, self)
        preview.setWindowTitle("Vista previa de ticket")
        preview.resize(520, 760)
        preview.paintRequested.connect(self._render_ticket_document)
        preview.exec_()

    def print_direct(self):
        """Imprime el ticket sin mostrar diálogos; se usa al cerrar una venta."""
        printer = QPrinter(QPrinter.PrinterResolution)
        ticket_height_mm = self._ticket_height_mm()
        printer_name = self._configure_ticket_printer(printer, ticket_height_mm)
        if not printer_name:
            raise RuntimeError("No hay impresoras instaladas o Windows no reporta ninguna impresora disponible.")
        try:
            if hasattr(printer, "isValid") and not printer.isValid():
                raise RuntimeError(f"La impresora de ticket no esta disponible: {printer_name}")
        except RuntimeError:
            raise
        except Exception:
            logger.exception("No se pudo validar impresora antes de imprimir")
        self._render_ticket_document(printer)
        return True

    def _logical_width(self) -> float:
        return self.TICKET_WIDTH_MM * 96.0 / 25.4

    def _logical_height(self, height_mm: float) -> float:
        return height_mm * 96.0 / 25.4

    def _create_ticket_document(self) -> QTextDocument:
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setHtml(self.ticket_html)
        try:
            doc.setTextWidth(self._logical_width())
        except Exception:
            pass
        return doc

    def _ticket_height_mm(self) -> float:
        """Calcula el largo real del ticket para no alimentar papel de más."""
        if self.ticket_height_mm is not None:
            return self.ticket_height_mm
        try:
            doc = self._create_ticket_document()
            content_height = max(float(doc.size().height()), 1.0)
            height_mm = (content_height * 25.4 / 96.0) + self.TICKET_BOTTOM_FEED_MM
        except Exception:
            height_mm = 100.0
        height_mm = max(self.TICKET_MIN_HEIGHT_MM, min(height_mm, self.TICKET_MAX_HEIGHT_MM))
        self.ticket_height_mm = height_mm
        return self.ticket_height_mm

    @staticmethod
    def _printer_name(info) -> str:
        try:
            return str(info.printerName() or "").strip()
        except Exception:
            return ""

    def _choose_ticket_printer_name(self) -> Optional[str]:
        """Elige una impresora disponible priorizando la configurada o la predeterminada de Windows."""
        try:
            printers = [p for p in QPrinterInfo.availablePrinters() if self._printer_name(p)]
        except Exception:
            logger.exception("No se pudieron leer impresoras disponibles")
            printers = []
        if not printers:
            return None

        names = [self._printer_name(p) for p in printers]
        configured = (os.getenv("TICKET_PRINTER_NAME", "") or "").strip()
        if not configured:
            try:
                configured = (get_app_setting("ticket_printer_name", "") or "").strip()
            except Exception:
                configured = ""
        if configured:
            for name in names:
                if name.lower() == configured.lower():
                    return name

        # Para que vaya directo a "mi impresora", se respeta primero la impresora
        # predeterminada de Windows. Si no existe, se intenta detectar una térmica.
        try:
            default_name = self._printer_name(QPrinterInfo.defaultPrinter())
        except Exception:
            default_name = ""
        if default_name:
            for name in names:
                if name.lower() == default_name.lower():
                    return name

        for name in names:
            low = name.lower()
            if any(hint in low for hint in THERMAL_PRINTER_HINTS):
                return name

        return names[0]

    def _configure_ticket_printer(self, printer: QPrinter, height_mm: Optional[float] = None) -> Optional[str]:
        """Configura la impresora para ticket térmico de 80 mm y una sola copia."""
        height_mm = height_mm if height_mm is not None else self._ticket_height_mm()
        printer_name = None
        try:
            printer_name = self._choose_ticket_printer_name()
            if printer_name:
                printer.setPrinterName(printer_name)
        except Exception:
            logger.exception("No se pudo seleccionar impresora de ticket")
        try:
            printer.setFullPage(True)
            printer.setPaperSize(QSizeF(self.TICKET_WIDTH_MM, height_mm), QPrinter.Millimeter)
            printer.setPageMargins(0.0, 0.0, 0.0, 0.0, QPrinter.Millimeter)
            printer.setCopyCount(1)
            printer.setFromTo(1, 1)
            printer.setPrintRange(QPrinter.PageRange)
        except Exception:
            logger.exception("No se pudo aplicar tamaño de ticket a la impresora")
        return printer_name

    def _build_ticket_document(self, height_mm: Optional[float] = None) -> QTextDocument:
        """Prepara el documento con el alto justo que ocupa el ticket."""
        height_mm = height_mm if height_mm is not None else self._ticket_height_mm()
        doc = self._create_ticket_document()
        try:
            doc.setPageSize(QSizeF(self._logical_width(), self._logical_height(height_mm)))
        except Exception:
            pass
        return doc

    def _render_ticket_document(self, printer: QPrinter):
        """Dibuja la vista previa o la impresión final con la misma configuración."""
        ticket_height_mm = self._ticket_height_mm()
        printer_name = self._configure_ticket_printer(printer, ticket_height_mm)
        printer.setCopyCount(1)
        doc = self._build_ticket_document(ticket_height_mm)
        try:
            ticket_width = self._logical_width()
            ticket_height = self._logical_height(ticket_height_mm)
            painter = QPainter()
            if not painter.begin(printer):
                raise RuntimeError(f"Windows no permitió abrir la impresora: {printer_name or 'sin nombre'}")
            try:
                painter.setWindow(0, 0, int(ticket_width), int(ticket_height))
                content_height = max(float(doc.size().height()), 1.0)
                scale = min(1.0, ticket_height / content_height)
                if scale < 1.0:
                    painter.translate((ticket_width - ticket_width * scale) / 2.0, 0)
                    painter.scale(scale, scale)
                doc.drawContents(painter)
            finally:
                painter.end()
        except Exception:
            logger.exception("Fallo render optimizado de ticket; se usa impresión directa de QTextDocument")
            doc.print_(printer)


# =====================================================================================
# ESQUEMA / BORRADO LÓGICO
# =====================================================================================
def _safe_exec_ddl(sql: str):
    """Ejecuta un DDL de forma segura abriendo una conexión dedicada fuera del pool, con commit automático."""
    conn = _create_new_connection()
    cur = None
    try:
        cur = conn.cursor()
        cur.execute(sql)
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            logger.exception("No se pudo revertir DDL fallido")
        raise
    finally:
        try:
            if cur is not None:
                cur.close()
        except Exception:
            logger.exception("No se pudo cerrar cursor DDL")
        try:
            conn.close()
        except Exception:
            logger.exception("No se pudo cerrar conexion DDL")


def reseed_identity_to_max(table_name: str, id_col: str):
    """Reestablece el contador de identidad de una tabla al valor máximo del ID actual para evitar saltos innecesarios."""
    try:
        with get_db_cursor(commit=True) as (_, cur):
            cur.execute(f"SELECT ISNULL(MAX({id_col}), 0) FROM {table_name};")
            max_id = int((cur.fetchone() or [0])[0] or 0)
            cur.execute(f"DBCC CHECKIDENT ('{table_name}', RESEED, {max_id}) WITH NO_INFOMSGS;")
            logger.info("Identity reseed aplicado en %s a %s", table_name, max_id)
    except Exception:
        logger.exception("No se pudo aplicar reseed a %s", table_name)


def normalize_non_product_identities():
    # Esto NO renumera registros existentes; solo evita que el próximo ID salte más de lo necesario.
    """Aplica reseed de identidad a todas las tablas principales excepto productos, para evitar saltos en IDs tras borrados lógicos."""
    targets = [
        ("dbo.categoria", "id_categoria"),
        ("dbo.cliente", "id_cliente"),
        ("dbo.proveedor", "id_proveedor"),
        ("dbo.empleado", "id_empleado"),
        ("dbo.promocion", "id_promocion"),
        ("dbo.venta", "id_venta"),
        ("dbo.compra", "id_compra"),
        ("dbo.corte_caja", "id_corte"),
        ("dbo.inventario_ajuste", "id_ajuste"),
    ]
    for table_name, id_col in targets:
        reseed_identity_to_max(table_name, id_col)


def ensure_schema():
    """Bootstrap desactivado: la base de datos ya esta creada."""
    logger.info("ensure_schema omitido; no se ejecutan CREATE/ALTER/VIEW/TRIGGER/PROCEDURE.")
    return


# =====================================================================================
# AUTENTICACIÓN
# =====================================================================================
def validar_login_bd(usuario: str, password: str):
    """Valida credenciales del empleado contra bcrypt y devuelve permisos o None."""
    row = db_fetchone("""
        SELECT
            id_empleado, nombre, rol,
            puede_ver_productos,
            puede_ver_stock,
            puede_ver_ventas,
            puede_crear_ventas,
            puede_crear_compras,
            puede_editar_inventario,
            puede_gestionar_promociones,
            puede_gestionar_empleados,
            ISNULL(puede_gestionar_categorias,0),
            ISNULL(puede_ajustar_inventario,0),
            ISNULL(puede_exportar_reportes,0),
            password_hash
        FROM dbo.empleado
        WHERE usuario=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;
    """, (usuario,))
    if not row:
        # Comparar contra un hash ficticio cuesta lo mismo que un usuario real:
        # sin esto, el tiempo de respuesta revela si el usuario existe.
        verify_password(password, _DUMMY_PASSWORD_HASH)
        logger.warning("Login fallido: usuario no encontrado '%s'", usuario)
        return None

    password_hash = row[14]
    login_ok = verify_password(password, password_hash)

    if not login_ok:
        logger.warning("Login fallido: contraseña inválida para usuario '%s'", usuario)
        return None

    logger.info("Login exitoso para usuario '%s'", usuario)
    return {
        "id_empleado": int(row[0]),
        "nombre": str(row[1]),
        "rol": str(row[2]).strip().upper(),
        "usuario": usuario,
        "puede_ver_productos": bool(row[3]),
        "puede_ver_stock": bool(row[4]),
        "puede_ver_ventas": bool(row[5]),
        "puede_crear_ventas": bool(row[6]),
        "puede_crear_compras": bool(row[7]),
        "puede_editar_inventario": bool(row[8]),
        "puede_gestionar_promociones": bool(row[9]),
        "puede_gestionar_empleados": bool(row[10]),
        "puede_gestionar_categorias": bool(row[11]),
        "puede_ajustar_inventario": bool(row[12]),
        "puede_exportar_reportes": bool(row[13]),
    }


# =====================================================================================
# COMPONENTES DE INTERFAZ
# =====================================================================================
class StatusBarLite(QLabel):
    """Barra de estado ligera para mostrar mensajes rápidos en pantalla."""
    def __init__(self, parent=None):
        """Inicializa la clase `StatusBarLite`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.setText("Listo.")
        self.setStyleSheet(f"color:{DARK_TEXT}; padding:6px; background:transparent;")

    def info(self, msg: str):
        """Implementa la operación `info` dentro de la clase `StatusBarLite`."""
        self.setText(msg)


def enhance_table_visuals(table: Optional[QTableWidget], row_height: int = 34):
    """Aplica estilo y desplazamiento a tablas con contenido ancho."""
    if table is None:
        return
    try:
        table.setStyleSheet(f"font-size:16px;")
        table.verticalHeader().setDefaultSectionSize(row_height)
        table.horizontalHeader().setMinimumHeight(38)
        table.horizontalHeader().setDefaultAlignment(Qt.AlignCenter)
        table.setWordWrap(False)
        table.setTextElideMode(Qt.ElideRight)
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    except Exception:
        logger.exception("No se pudo mejorar el estilo de la tabla")


class SearchableComboBox(QComboBox):
    """Combo que abre una ventana de busqueda cuando las opciones no caben."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._picker_title = "Seleccionar opcion"
        self._dialog_min_items = 8
        self._dialog_min_chars = 24
        self._dialog_enabled = True
        self.setMaxVisibleItems(18)
        self.setMinimumContentsLength(14)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.currentIndexChanged.connect(self._sync_current_tooltip)

    def set_picker_title(self, title: str):
        title = str(title or "").strip().rstrip(":")
        if title:
            self._picker_title = title

    def set_dialog_picker_enabled(self, enabled: bool = True, min_items: Optional[int] = None, min_chars: Optional[int] = None):
        self._dialog_enabled = bool(enabled)
        if min_items is not None:
            self._dialog_min_items = max(1, int(min_items))
        if min_chars is not None:
            self._dialog_min_chars = max(1, int(min_chars))

    def _text_width(self, text: str) -> int:
        metrics = self.fontMetrics()
        try:
            return metrics.horizontalAdvance(text)
        except AttributeError:
            return metrics.width(text)

    def _item_is_enabled(self, index: int) -> bool:
        try:
            model_index = self.model().index(index, self.modelColumn(), self.rootModelIndex())
            return bool(self.model().flags(model_index) & Qt.ItemIsEnabled)
        except Exception:
            return True

    def _sync_current_tooltip(self, *_):
        text = self.currentText()
        self.setToolTip(text if text else "")

    def _should_open_dialog(self) -> bool:
        if not self._dialog_enabled or self.count() <= 0:
            return False
        longest_text = ""
        longest_width = 0
        for i in range(self.count()):
            txt = self.itemText(i)
            width = self._text_width(txt)
            if width > longest_width:
                longest_width = width
                longest_text = txt
        available_width = max(80, self.width() - 44)
        return (
            self.count() > self._dialog_min_items
            or len(longest_text) >= self._dialog_min_chars
            or longest_width > available_width
        )

    def showPopup(self):
        if self._should_open_dialog():
            self._open_picker_dialog()
            return
        super().showPopup()

    def _open_picker_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(self._picker_title)
        dlg.setSizeGripEnabled(True)
        layout = QVBoxLayout(dlg)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Buscar:"))
        search = QLineEdit()
        search.setPlaceholderText("Escribe para filtrar")
        search_row.addWidget(search)
        layout.addLayout(search_row)

        options = QListWidget()
        options.setAlternatingRowColors(True)
        options.setSelectionMode(QAbstractItemView.SingleSelection)
        options.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        options.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        options.setTextElideMode(Qt.ElideNone)
        layout.addWidget(options, 1)

        empty_label = QLabel("Sin opciones")
        empty_label.setAlignment(Qt.AlignCenter)
        empty_label.hide()
        layout.addWidget(empty_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        ok_btn = buttons.button(QDialogButtonBox.Ok)
        cancel_btn = buttons.button(QDialogButtonBox.Cancel)
        if ok_btn is not None:
            ok_btn.setText("Seleccionar")
        if cancel_btn is not None:
            cancel_btn.setText("Cancelar")
        layout.addWidget(buttons)

        def fill_options():
            query = search.text().strip().casefold()
            options.clear()
            selected_row = -1
            for i in range(self.count()):
                text = self.itemText(i)
                if query and query not in text.casefold():
                    continue
                item = QListWidgetItem(text)
                item.setData(Qt.UserRole, i)
                item.setToolTip(text)
                if not self._item_is_enabled(i):
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
                if i == self.currentIndex():
                    selected_row = options.count()
                options.addItem(item)
            empty_label.setVisible(options.count() == 0)
            options.setVisible(options.count() > 0)
            if selected_row >= 0:
                options.setCurrentRow(selected_row)
            elif options.count() > 0:
                options.setCurrentRow(0)

        def accept_selected():
            item = options.currentItem()
            if item is None:
                return
            idx = item.data(Qt.UserRole)
            if idx is None or not self._item_is_enabled(int(idx)):
                return
            self.setCurrentIndex(int(idx))
            dlg.accept()

        search.textChanged.connect(fill_options)
        search.returnPressed.connect(accept_selected)
        options.itemDoubleClicked.connect(lambda *_: accept_selected())
        buttons.accepted.connect(accept_selected)
        buttons.rejected.connect(dlg.reject)

        fill_options()
        longest_width = max((self._text_width(self.itemText(i)) for i in range(self.count())), default=360)
        geometry = _available_screen_geometry(self)
        if geometry is not None:
            width = min(max(520, longest_width + 120), int(geometry.width() * 0.82))
            height = min(max(360, 120 + min(self.count(), 12) * 34), int(geometry.height() * 0.72))
        else:
            width = max(520, min(900, longest_width + 120))
            height = max(360, min(620, 120 + min(self.count(), 12) * 34))
        dlg.resize(width, height)
        center_window_on_screen(dlg)
        search.setFocus()
        search.selectAll()
        dlg.exec_()


class TableView(QWidget):
    """Componente reutilizable para tablas con filtros, renderizado y acciones configurables."""
    def __init__(self, parent=None):
        """Inicializa la clase `TableView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self._all_cols: List[str] = []
        self._all_rows: List[Tuple[Any, ...]] = []
        self._action_handler = None

        layout = QVBoxLayout()
        self.title = QLabel("Tabla")
        self.title.setStyleSheet(PAGE_TITLE_STYLE)
        layout.addWidget(build_submenu_header(self.title))

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Buscar por nombre:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Escribe un nombre")
        self.search.textChanged.connect(self._apply_filter)
        search_row.addWidget(self.search)
        self.action_btn = QPushButton("Acción")
        self.action_btn.setObjectName("mainButton")
        self.action_btn.hide()
        self.action_btn.clicked.connect(self._run_action)
        search_row.addWidget(self.action_btn)
        layout.addLayout(search_row)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table)

        self.setLayout(layout)

    def set_data(self, title: str, cols: List[str], rows: List[Tuple[Any, ...]]):
        """Asigna y prepara datos para su visualización en `TableView`."""
        self.title.setText(title)
        self._all_cols = cols
        self._all_rows = rows
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.configure_action(None, None)
        self._render_rows(rows)

    def configure_action(self, text: Optional[str], handler=None):
        """Implementa la operación `configure_action` dentro de la clase `TableView`."""
        self._action_handler = handler
        if text and callable(handler):
            self.action_btn.setText(text)
            self.action_btn.show()
        else:
            self.action_btn.hide()

    def _run_action(self):
        """Implementa la operación `_run_action` dentro de la clase `TableView`."""
        if callable(self._action_handler):
            self._action_handler()

    def _render_rows(self, rows: List[Tuple[Any, ...]]):
        """Implementa la operación `_render_rows` dentro de la clase `TableView`."""
        cols = self._all_cols
        self.table._data = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
        visible = [(i, c) for i, c in enumerate(cols) if not c.startswith('_')]
        visible_idx = [i for i, _ in visible]
        visible_cols = [c for _, c in visible]

        self.table.clear()
        self.table.setColumnCount(len(visible_cols))
        self.table.setHorizontalHeaderLabels(pretty_cols(visible_cols))
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            row_values = [row[i] for i in visible_idx]
            row_map = {cols[i]: row[i] for i in range(len(cols))}
            for c, src_idx in enumerate(visible_idx):
                col = cols[src_idx]
                val = row[src_idx]
                shown = format_table_cell_value(col, val, row_map)
                self.table.setItem(r, c, QTableWidgetItem(shown))
            apply_low_stock_alert(self.table, visible_cols, r, row_values)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)

    def _apply_filter(self):
        """Implementa la operación `_apply_filter` dentro de la clase `TableView`."""
        q = self.search.text().strip().lower()
        if not q:
            self._render_rows(self._all_rows)
            return

        nombre_idxs = [i for i, c in enumerate(self._all_cols) if c.lower() == 'nombre']
        if not nombre_idxs:
            nombre_idxs = [i for i, c in enumerate(self._all_cols) if 'nombre' in c.lower()]

        if not nombre_idxs:
            filtered = self._all_rows
        else:
            idx = nombre_idxs[0]
            filtered = [row for row in self._all_rows if idx < len(row) and q in str(row[idx]).lower()]
        self._render_rows(filtered)


class RecordPickerDialog(QDialog):
    """Diálogo genérico para buscar y seleccionar registros desde una tabla."""
    def __init__(self, title: str, cols: List[str], rows: List[Tuple[Any, ...]], parent=None):
        """Inicializa la clase `RecordPickerDialog`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(980, 620)
        self._all_cols = cols
        self._all_rows = rows

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Buscar:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Escribe para filtrar")
        self.search.textChanged.connect(self._apply_filter)
        top.addWidget(self.search)
        layout.addLayout(top)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.cellDoubleClicked.connect(lambda *_: self._accept_selected())
        layout.addWidget(self.table)

        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_ok = QPushButton("Seleccionar")
        self.btn_ok.setObjectName("mainButton")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok.clicked.connect(self._accept_selected)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_ok)
        layout.addLayout(btns)

        self._render_rows(rows)

    def _render_rows(self, rows: List[Tuple[Any, ...]]):
        """Implementa la operación `_render_rows` dentro de la clase `RecordPickerDialog`."""
        self.table._data = [{self._all_cols[i]: row[i] for i in range(len(self._all_cols))} for row in rows]
        visible = [(i, c) for i, c in enumerate(self._all_cols) if not c.startswith('_')]
        visible_idx = [i for i, _ in visible]
        visible_cols = [c for _, c in visible]

        self.table.clear()
        self.table.setColumnCount(len(visible_cols))
        self.table.setHorizontalHeaderLabels(pretty_cols(visible_cols))
        self.table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            row_values = [row[i] for i in visible_idx]
            row_map = {self._all_cols[i]: row[i] for i in range(len(self._all_cols))}
            for c, src_idx in enumerate(visible_idx):
                col = self._all_cols[src_idx]
                val = row[src_idx]
                shown = format_table_cell_value(col, val, row_map)
                self.table.setItem(r, c, QTableWidgetItem(shown))
            apply_low_stock_alert(self.table, visible_cols, r, row_values)
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setStretchLastSection(True)

    def _apply_filter(self):
        """Implementa la operación `_apply_filter` dentro de la clase `RecordPickerDialog`."""
        q = self.search.text().strip().lower()
        if not q:
            self._render_rows(self._all_rows)
            return
        visible_idx = [i for i, c in enumerate(self._all_cols) if not c.startswith('_')]
        filtered = []
        for row in self._all_rows:
            blob = ' '.join('' if row[i] is None else str(row[i]) for i in visible_idx).lower()
            if q in blob:
                filtered.append(row)
        self._render_rows(filtered)

    def selected_record(self) -> Optional[Dict[str, Any]]:
        """Implementa la operación `selected_record` dentro de la clase `RecordPickerDialog`."""
        sel = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not sel:
            return None
        idx = sel[0].row()
        data = getattr(self.table, '_data', [])
        return data[idx] if 0 <= idx < len(data) else None

    def _accept_selected(self):
        """Implementa la operación `_accept_selected` dentro de la clase `RecordPickerDialog`."""
        if not self.selected_record():
            show_warn(self, "Selecciona un registro", "Selecciona una fila de la tabla.")
            return
        self.accept()


class FormView(QWidget):
    """Formulario base reutilizable para altas, edición y captura de datos."""
    def __init__(self, parent=None):
        """Inicializa la clase `FormView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self._on_save = None
        self._on_cancel = None
        self.fields: Dict[str, QWidget] = {}

        root = QVBoxLayout()
        root.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel("Formulario")
        self.title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(self.title))

        # Contenedor con scroll para que todos los campos sean visibles
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(12)
        self.form_widget = QWidget()
        self.form_widget.setLayout(self.form)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QScrollArea.NoFrame)
        self._scroll.setWidget(self.form_widget)
        root.addWidget(self._scroll, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_cancel = QPushButton("Cancelar")
        self.btn_save = QPushButton("Guardar")
        self.btn_save.setObjectName("mainButton")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_save.clicked.connect(self._save)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_save)
        root.addLayout(btns)

        self.setLayout(root)

    def clear_fields(self):
        """Limpia los campos capturados en `FormView`."""
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}

    def set_handlers(self, on_save, on_cancel):
        """Implementa la operación `set_handlers` dentro de la clase `FormView`."""
        self._on_save = on_save
        self._on_cancel = on_cancel

    def get_field(self, key: str):
        """Implementa la operación `get_field` dentro de la clase `FormView`."""
        return self.fields.get(key)

    def add_lineedit(self, key: str, label: str, placeholder: str = "", default: str = "", is_password: bool = False, read_only: bool = False):
        """Implementa la operación `add_lineedit` dentro de la clase `FormView`."""
        w = QLineEdit()
        w.setPlaceholderText(placeholder)
        w.setText(default)
        if is_password:
            w.setEchoMode(QLineEdit.Password)
        w.setReadOnly(read_only)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_combobox(self, key: str, label: str, items: List[Tuple[str, Any]], default_value=None, enabled: bool = True):
        """Implementa la operación `add_combobox` dentro de la clase `FormView`."""
        w = SearchableComboBox()
        if hasattr(w, "set_picker_title"):
            w.set_picker_title(label.rstrip(":"))
        for text, val in items:
            w.addItem(text, val)
        if default_value is not None:
            matched = False
            for i in range(w.count()):
                if w.itemData(i) == default_value:
                    w.setCurrentIndex(i)
                    matched = True
                    break
            if not matched:
                for i in range(w.count()):
                    if w.itemText(i) == str(default_value):
                        w.setCurrentIndex(i)
                        break
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_spinint(self, key: str, label: str, default: int = 0, minv: int = 0, maxv: int = 10**9, enabled: bool = True):
        """Implementa la operación `add_spinint` dentro de la clase `FormView`."""
        w = QSpinBox()
        w.setRange(minv, maxv)
        w.setValue(default)
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_spindouble(self, key: str, label: str, default: float = 0.0, minv: float = 0.0, maxv: float = 1e12, decimals: int = 2, enabled: bool = True):
        """Implementa la operación `add_spindouble` dentro de la clase `FormView`."""
        blank_value = 0.0 if minv <= 0.0 <= maxv else float(minv)
        allow_blank_visual = minv <= 0.0 <= maxv and blank_value == float(minv)

        class _BlankableDoubleSpinBox(QDoubleSpinBox):
            def __init__(self, empty_value: float, keep_blank_visual: bool, parent=None):
                super().__init__(parent)
                self._empty_value = float(empty_value)
                self._keep_blank_visual = bool(keep_blank_visual)

            def _raw_text(self) -> str:
                le = self.lineEdit()
                return le.text().strip() if le is not None else ""

            def _empty_tokens(self) -> set:
                decimal = str(self.locale().decimalPoint() or ".")
                negative = str(self.locale().negativeSign() or "-")
                return {
                    "",
                    "-",
                    ".",
                    "-.",
                    ",",
                    "-,",
                    decimal,
                    f"{negative}{decimal}",
                    f"-{decimal}",
                }

            def _normalize_empty_state(self):
                self.blockSignals(True)
                self.setValue(self._empty_value)
                self.blockSignals(False)

            def focusOutEvent(self, event):
                if self._raw_text() in self._empty_tokens():
                    self._normalize_empty_state()
                super().focusOutEvent(event)
                if self._keep_blank_visual and abs(float(self.value()) - self._empty_value) < 1e-12:
                    le = self.lineEdit()
                    if le is not None:
                        le.clear()

        w = _BlankableDoubleSpinBox(blank_value, allow_blank_visual)
        w.setRange(minv, maxv)
        w.setDecimals(decimals)
        if allow_blank_visual:
            w.setSpecialValueText("")
        w.setValue(default)
        w.setEnabled(enabled)

        self.form.addRow(label, w)
        self.fields[key] = w

    def add_date(self, key: str, label: str, default: Optional[QDate] = None, enabled: bool = True):
        """Implementa la operación `add_date` dentro de la clase `FormView`."""
        w = QDateEdit()
        w.setCalendarPopup(True)
        w.setDisplayFormat("dd/MM/yyyy")
        w.setDate(default if default is not None else QDate.currentDate())
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def add_checkbox(self, key: str, label: str, default_checked: bool = False, enabled: bool = True):
        """Implementa la operación `add_checkbox` dentro de la clase `FormView`."""
        w = QCheckBox()
        w.setChecked(default_checked)
        w.setEnabled(enabled)
        self.form.addRow(label, w)
        self.fields[key] = w

    def values(self) -> Dict[str, Any]:
        """Implementa la operación `values` dentro de la clase `FormView`."""
        out = {}
        for k, w in self.fields.items():
            if isinstance(w, QLineEdit):
                out[k] = w.text().strip()
            elif isinstance(w, QComboBox):
                out[k] = w.currentData()
            elif isinstance(w, QSpinBox):
                out[k] = int(w.value())
            elif isinstance(w, QDoubleSpinBox):
                out[k] = float(w.value())
            elif isinstance(w, QDateEdit):
                out[k] = w.date().toString("yyyy-MM-dd")
            elif isinstance(w, QCheckBox):
                out[k] = bool(w.isChecked())
        return out

    def _save(self):
        """Implementa la operación `_save` dentro de la clase `FormView`."""
        if callable(self._on_save):
            self._on_save(self.values())

    def _cancel(self):
        """Implementa la operación `_cancel` dentro de la clase `FormView`."""
        if callable(self._on_cancel):
            self._on_cancel()


# =====================================================================================
# VISTA DE INVENTARIO
# =====================================================================================
# =====================================================================================
# VISTAS OPERATIVAS DEL SISTEMA
# =====================================================================================
class InventoryView(QWidget):
    """Vista de consulta de inventario con filtros, alertas y exportación."""
    def __init__(self, parent=None, status: Optional[StatusBarLite] = None, defer_load: bool = False):
        """Inicializa la clase `InventoryView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.status = status
        self.stock_filter = "ALL"
        self._loaded = False
        self._worker_inv = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self.refresh)

        root = QVBoxLayout()
        title = QLabel("📦 Inventario")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        top = QHBoxLayout()
        top.addWidget(QLabel("Buscar:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / marca / código de barras")
        self.search.textChanged.connect(self.schedule_refresh)
        top.addWidget(self.search, 4)
        top.addWidget(QLabel("Filtro:"))
        self.cmb_stock = SearchableComboBox()
        self.cmb_stock.addItem("Todos", "ALL")
        self.cmb_stock.addItem("Stock bajo (1-5)", "LOW")
        self.cmb_stock.addItem("Agotados (0)", "OUT")
        self.cmb_stock.currentIndexChanged.connect(self._on_filter_changed)
        top.addWidget(self.cmb_stock)
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        top.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        top.addWidget(self.btn_export)
        root.addLayout(top)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self.setLayout(root)
        if not defer_load:
            self.refresh()

    def _on_filter_changed(self):
        """Implementa la operación `_on_filter_changed` dentro de la clase `InventoryView`."""
        self.stock_filter = str(self.cmb_stock.currentData())
        self.refresh()

    def set_stock_filter(self, mode: str):
        """Implementa la operación `set_stock_filter` dentro de la clase `InventoryView`."""
        for i in range(self.cmb_stock.count()):
            if self.cmb_stock.itemData(i) == mode:
                self.cmb_stock.setCurrentIndex(i)
                break
        self.stock_filter = mode
        self.refresh()

    def schedule_refresh(self, *_):
        """Agrupa cambios rapidos de busqueda para no consultar SQL por cada tecla."""
        self._refresh_timer.start()

    def refresh(self):
        """Recarga el inventario en un hilo secundario para no congelar la UI."""
        self._loaded = True
        q     = (self.search.text() or "").strip()
        like  = f"%{q}%"
        extra = ""
        if self.stock_filter == "LOW":
            extra = " AND p.stock BETWEEN 1 AND 5"
        elif self.stock_filter == "OUT":
            extra = " AND p.stock = 0"

        sql = f"""
            SELECT TOP 1000
                p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
                c.nombre AS categoria,
                p.precio_venta, p.stock, p.activo
            FROM dbo.producto p
            LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
            WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
              AND (? = '' OR p.nombre LIKE ? OR p.marca LIKE ? OR p.codigo_barras LIKE ?){extra}
            ORDER BY p.nombre;
        """
        if self.status:
            self.status.info("Cargando inventario…")
        worker = DataWorker(db_fetchall, sql, (q, like, like, like))
        start_coalesced_worker(
            self,
            "_worker_inv",
            worker,
            self._apply_inventory_data,
            lambda e: show_error(self, "Error ❌", e),
        )

    def _apply_inventory_data(self, result):
        """Rellena la tabla de inventario con los datos del worker."""
        cols, rows = result
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_values = list(row)
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.table.setItem(r, c, QTableWidgetItem(shown))
                apply_low_stock_alert(self.table, cols, r, row_values)
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)
        if self.status:
            self.status.info("Inventario actualizado.")

    def export_excel(self):
        """Exporta la información actual de `InventoryView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "inventario", [("Inventario", headers, rows, False)])


# =====================================================================================
# VISTA DE MOVIMIENTOS
# =====================================================================================
class MovementView(QWidget):
    """Vista de movimientos de inventario para seguimiento de entradas, salidas y ajustes."""
    def __init__(self, parent=None, status: Optional[StatusBarLite] = None, defer_load: bool = False):
        """Inicializa la clase `MovementView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.status = status
        self._loaded = False
        self._all_rows: List[Tuple] = []
        self._all_cols: List[str] = []

        root = QVBoxLayout()
        title = QLabel("🔁 Movimiento de inventario")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        # ── fila de filtros ────────────────────────────────────────────────────
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("dd/MM/yyyy")
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        filter_row.addWidget(self.date_from)

        filter_row.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("dd/MM/yyyy")
        self.date_to.setDate(QDate.currentDate())
        filter_row.addWidget(self.date_to)

        filter_row.addWidget(QLabel("Producto:"))
        self.txt_producto = QLineEdit()
        self.txt_producto.setPlaceholderText("Buscar por nombre…")
        self.txt_producto.setMinimumWidth(160)
        self.txt_producto.textChanged.connect(self._apply_filters)
        filter_row.addWidget(self.txt_producto, 2)

        filter_row.addWidget(QLabel("Tipo:"))
        self.cmb_tipo = SearchableComboBox()
        self.cmb_tipo.addItem("Todos", "")
        self.cmb_tipo.addItem("E – Entrada", "E")
        self.cmb_tipo.addItem("S – Salida", "S")
        self.cmb_tipo.addItem("A – Ajuste", "A")
        self.cmb_tipo.currentIndexChanged.connect(self._apply_filters)
        filter_row.addWidget(self.cmb_tipo)

        filter_row.addWidget(QLabel("Referencia:"))
        self.cmb_ref = SearchableComboBox()
        self.cmb_ref.addItem("Todos", "")
        self.cmb_ref.addItem("VENTA", "VENTA")
        self.cmb_ref.addItem("COMPRA", "COMPRA")
        self.cmb_ref.addItem("AJUSTE", "AJUSTE")
        self.cmb_ref.currentIndexChanged.connect(self._apply_filters)
        filter_row.addWidget(self.cmb_ref)

        filter_row.addStretch()
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        filter_row.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        filter_row.addWidget(self.btn_export)
        root.addLayout(filter_row)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self.setLayout(root)
        # conectar fechas DESPUÉS de construir la tabla
        self.date_from.dateChanged.connect(self._apply_filters)
        self.date_to.dateChanged.connect(self._apply_filters)
        if not defer_load:
            self.refresh()

    def refresh(self):
        """Recarga los movimientos de inventario en un hilo secundario."""
        self._loaded = True
        if self.status:
            self.status.info("Cargando movimientos…")

        def _load():
            return fetch_first_working([
                ("""
                    SELECT TOP 3000
                        ROW_NUMBER() OVER (ORDER BY fecha DESC, id_movimiento DESC) AS id_movimiento,
                        fecha, producto, unidad_medida, tipo, cantidad,
                        referencia_tipo, referencia_id, empleado, nota
                    FROM dbo.v_movimientos_inventario
                    ORDER BY fecha DESC, referencia_id DESC;
                """, ()),
                ("""
                    SELECT TOP 3000
                        ROW_NUMBER() OVER (ORDER BY mi.fecha DESC, mi.id_movimiento DESC) AS id_movimiento,
                        mi.fecha, p.nombre AS producto, p.unidad_medida, mi.tipo, mi.cantidad,
                        mi.referencia_tipo, mi.referencia_id, e.nombre AS empleado, mi.nota
                    FROM dbo.movimiento_inventario mi
                    LEFT JOIN dbo.producto p ON p.id_producto = mi.id_producto
                    LEFT JOIN dbo.empleado e ON e.id_empleado = mi.id_empleado
                    ORDER BY mi.fecha DESC, mi.referencia_id DESC;
                """, ()),
            ], ["id_movimiento", "fecha", "producto", "unidad_medida", "tipo", "cantidad",
                "referencia_tipo", "referencia_id", "empleado", "nota"])

        worker = DataWorker(_load)
        start_coalesced_worker(
            self,
            "_worker_mov",
            worker,
            self._apply_movement_data,
            lambda e: show_error(self, "Error ❌", e),
        )

    def _apply_movement_data(self, result):
        """Almacena los datos del worker y aplica los filtros activos."""
        cols, rows = result
        self._all_cols = list(cols)
        self._all_rows = list(rows)
        self._apply_filters()
        if self.status:
            self.status.info("Movimientos actualizados.")

    def _apply_filters(self):
        """Filtra la tabla de movimientos según los controles activos."""
        cols = self._all_cols
        rows = self._all_rows
        if not cols:
            self.table.clearContents()
            self.table.setRowCount(0)
            return

        def _normalize_text(value: Any) -> str:
            return str(value or "").strip().casefold()

        def _to_date(value: Any) -> Optional[date]:
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, date):
                return value
            txt = str(value or "").strip()
            if not txt:
                return None
            candidates = [txt]
            if "T" in txt:
                candidates.append(txt.replace("T", " "))
            if txt.endswith("Z"):
                candidates.append(txt[:-1] + "+00:00")
                candidates.append(txt[:-1])
            normalized_candidates = []
            seen_candidates = set()
            for candidate in candidates:
                for variant in (candidate, candidate.split(".")[0], candidate[:19], candidate[:10]):
                    variant = variant.strip()
                    if variant and variant not in seen_candidates:
                        seen_candidates.add(variant)
                        normalized_candidates.append(variant)
            for candidate in normalized_candidates:
                try:
                    return datetime.fromisoformat(candidate).date()
                except Exception:
                    pass
                for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
                    try:
                        return datetime.strptime(candidate, fmt).date()
                    except Exception:
                        continue
            return None

        fecha_desde = self.date_from.date().toPyDate()
        fecha_hasta = self.date_to.date().toPyDate()
        txt_prod = _normalize_text(self.txt_producto.text())
        tipo_sel = _normalize_text(self.cmb_tipo.currentData())
        ref_sel = _normalize_text(self.cmb_ref.currentData())

        idx_fecha = cols.index("fecha") if "fecha" in cols else None
        idx_prod  = cols.index("producto") if "producto" in cols else None
        idx_tipo  = cols.index("tipo") if "tipo" in cols else None
        idx_ref   = cols.index("referencia_tipo") if "referencia_tipo" in cols else None
        idx_unit  = cols.index("unidad_medida") if "unidad_medida" in cols else None
        idx_qty   = cols.index("cantidad") if "cantidad" in cols else None

        filtered = []
        for row in rows:
            if idx_fecha is not None:
                row_date = _to_date(row[idx_fecha])
                if row_date is None or not (fecha_desde <= row_date <= fecha_hasta):
                    continue
            if txt_prod and idx_prod is not None:
                if txt_prod not in _normalize_text(row[idx_prod]):
                    continue
            if tipo_sel and idx_tipo is not None:
                if _normalize_text(row[idx_tipo]) != tipo_sel:
                    continue
            if ref_sel and idx_ref is not None:
                if _normalize_text(row[idx_ref]) != ref_sel:
                    continue
            filtered.append(row)

        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(filtered))
            for r, row in enumerate(filtered):
                unit = row[idx_unit] if idx_unit is not None else None
                for c, val in enumerate(row):
                    shown = format_qty_value(val, unit) if idx_qty is not None and c == idx_qty else val
                    self.table.setItem(r, c, QTableWidgetItem("" if shown is None else str(shown)))
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)

    def export_excel(self):
        """Exporta la información actual de `MovementView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "movimientos", [("Movimientos", headers, rows, False)])


# =====================================================================================
# VISTA DE COMPRAS
# =====================================================================================
class PurchaseCreateView(QWidget):
    """Vista para registrar compras, manejar carrito de captura y consultar historial."""
    def __init__(self, parent=None, status: Optional[StatusBarLite] = None, id_empleado: Optional[int] = None, defer_load: bool = False):
        """Inicializa la clase `PurchaseCreateView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.status = status
        self.id_empleado = id_empleado
        self.cart: Dict[int, Dict[str, Any]] = {}
        self._loaded = False

        root = QVBoxLayout()
        title = QLabel("🛒 Compras")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        split = QSplitter(Qt.Vertical)

        hist_wrap = QWidget()
        hist_l = QVBoxLayout()
        rowh = QHBoxLayout()
        rowh.addWidget(QLabel("Historial"))
        rowh.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("dd/MM/yyyy")
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        rowh.addWidget(self.date_from)
        rowh.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("dd/MM/yyyy")
        self.date_to.setDate(QDate.currentDate())
        rowh.addWidget(self.date_to)
        rowh.addStretch()
        self.btn_refresh_hist = QPushButton("Actualizar historial")
        self.btn_refresh_hist.clicked.connect(self.refresh_history)
        rowh.addWidget(self.btn_refresh_hist)
        self.btn_export_hist = QPushButton("Exportar a Excel")
        self.btn_export_hist.clicked.connect(self.export_excel)
        rowh.addWidget(self.btn_export_hist)
        hist_l.addLayout(rowh)

        self.tbl_hist = QTableWidget()
        enhance_table_visuals(self.tbl_hist)
        self.tbl_hist.setAlternatingRowColors(True)
        self.tbl_hist.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_hist.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_hist.verticalHeader().setVisible(False)
        self.tbl_hist.cellDoubleClicked.connect(self._show_purchase_detail_popup)
        hist_l.addWidget(self.tbl_hist)
        hist_wrap.setLayout(hist_l)
        split.addWidget(hist_wrap)

        create_wrap = QWidget()
        create_l = QVBoxLayout()

        title_row = QHBoxLayout()
        self.lbl_new_purchase = QLabel("Nueva compra")
        self.lbl_new_purchase.setStyleSheet(SECTION_TITLE_STYLE)
        title_row.addWidget(self.lbl_new_purchase)
        title_row.addStretch()
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        title_row.addWidget(self.btn_refresh)
        create_l.addLayout(title_row)

        top = QHBoxLayout()
        top.addWidget(QLabel("Proveedor:"))
        self.cmb_prov = SearchableComboBox()
        top.addWidget(self.cmb_prov, 2)

        top.addWidget(QLabel("N° Factura proveedor:"))
        self.txt_factura = QLineEdit()
        self.txt_factura.setPlaceholderText("Ej. FAC-2024-001 o C:\\ruta\\factura.pdf (opcional)")
        self.txt_factura.setMinimumWidth(120)
        top.addWidget(self.txt_factura, 2)
        self.btn_attach_pdf = QPushButton("📄 Adjuntar PDF")
        self.btn_attach_pdf.setToolTip("Selecciona un archivo PDF y copia su ruta absoluta en el campo de factura.")

        def _attach_invoice_pdf():
            current_value = self.txt_factura.text().strip()
            if current_value.lower().endswith(".pdf"):
                start_dir = os.path.dirname(current_value) or os.path.expanduser("~")
            elif os.path.isdir(current_value):
                start_dir = current_value
            else:
                start_dir = os.path.expanduser("~")
            pdf_path, _ = QFileDialog.getOpenFileName(
                self,
                "Seleccionar factura PDF",
                start_dir,
                "Archivos PDF (*.pdf)",
            )
            if pdf_path:
                self.txt_factura.setText(os.path.abspath(pdf_path))

        self.btn_attach_pdf.clicked.connect(_attach_invoice_pdf)
        top.addWidget(self.btn_attach_pdf)

        top.addWidget(QLabel("Buscar producto:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / código de barras / marca")
        self.search.setMinimumWidth(140)
        self.search.textChanged.connect(self._filter_catalog)
        self.search.returnPressed.connect(self._handle_product_lookup)
        self._scanner_timer = QTimer(self)
        self._scanner_timer.setSingleShot(True)
        self._scanner_timer.timeout.connect(self._handle_scanner_auto_lookup)
        self._scanner_last_processed = ("", 0.0)
        self.search.textEdited.connect(self._schedule_scanner_lookup)
        top.addWidget(self.search, 3)

        top.addWidget(QLabel("Tipo unidad:"))
        self.cmb_tipo_unidad = SearchableComboBox()
        for _u in ["pieza", "caja", "bulto", "costal", "paquete", "docena", "cartón", "kilogramo", "litro", "otro"]:
            self.cmb_tipo_unidad.addItem(_u, _u)
        top.addWidget(self.cmb_tipo_unidad)

        top.addWidget(QLabel("Cantidad:"))
        self.qty_int = QSpinBox()
        self.qty_int.setRange(0, 10000)
        self.qty_int.setSpecialValueText("")
        self.qty_int.setValue(0)
        top.addWidget(self.qty_int)
        _clear_spinbox_display(self.qty_int, "Cantidad")

        self.lbl_grams = QLabel("Gramos:")
        self.lbl_grams.setFixedWidth(62)
        self.lbl_grams.setStyleSheet("color: transparent; background: transparent;")
        top.addWidget(self.lbl_grams)

        self.grams = QSpinBox()
        self.grams.setRange(0, 50000)
        self.grams.setSingleStep(50)
        self.grams.setSpecialValueText("")
        self.grams.setValue(0)
        self.grams.setSuffix(" g")
        self.grams.hide()
        top.addWidget(self.grams)
        _clear_spinbox_display(self.grams, "Gramos")

        self.btn_250g = QPushButton("250 g")
        self.btn_500g = QPushButton("500 g")
        self.btn_1000g = QPushButton("1 kg")
        for _btn, _grams in ((self.btn_250g, 250), (self.btn_500g, 500), (self.btn_1000g, 1000)):
            _btn.hide()
            _btn.clicked.connect(lambda _, g=_grams: self.grams.setValue(g))
            top.addWidget(_btn)

        self.lbl_cost = QLabel("Costo unitario (fijo):")
        top.addWidget(self.lbl_cost)
        self.cost = QDoubleSpinBox()
        self.cost.setRange(0.0, 1e12)
        self.cost.setDecimals(2)
        self.cost.setSpecialValueText("")
        self.cost.setValue(0.0)
        self.cost.setReadOnly(True)
        self.cost.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.cost.setToolTip("Se toma automáticamente del producto seleccionado")
        top.addWidget(self.cost)
        _clear_spinbox_display(self.cost, "Costo unitario")

        self.btn_add = QPushButton("➕ Agregar")
        self.btn_add.setObjectName("mainButton")
        self.btn_add.setFixedWidth(120)
        self.btn_add.clicked.connect(self._add_selected)
        top.addWidget(self.btn_add, 0)
        create_l.addLayout(top)

        inner = QSplitter(Qt.Horizontal)
        self.tbl_catalog = QTableWidget()
        enhance_table_visuals(self.tbl_catalog)
        self.tbl_catalog.setAlternatingRowColors(True)
        self.tbl_catalog.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_catalog.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_catalog.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_catalog.verticalHeader().setVisible(False)
        self.tbl_catalog.itemSelectionChanged.connect(self._sync_cost_from_selected)
        self.tbl_catalog.cellClicked.connect(lambda *_: self._sync_cost_from_selected())
        self.tbl_catalog.itemClicked.connect(lambda *_: self._sync_cost_from_selected())
        inner.addWidget(self.tbl_catalog)

        cart_wrap = QWidget()
        cart_layout = QVBoxLayout()
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Carrito"))
        row2.addStretch()
        self.btn_remove = QPushButton("🗑 Quitar")
        self.btn_remove.clicked.connect(self._remove_cart)
        row2.addWidget(self.btn_remove)
        cart_layout.addLayout(row2)

        self.tbl_cart = QTableWidget()
        enhance_table_visuals(self.tbl_cart)
        self.tbl_cart.setAlternatingRowColors(True)
        self.tbl_cart.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_cart.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_cart.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_cart.verticalHeader().setVisible(False)
        cart_layout.addWidget(self.tbl_cart)

        totals = QHBoxLayout()
        totals.addStretch()
        self.lbl_total = QLabel("Total: $0.00")
        self.lbl_total.setStyleSheet("font-size:16px; font-weight:bold;")
        totals.addWidget(self.lbl_total)
        cart_layout.addLayout(totals)

        btm = QHBoxLayout()
        btm.addStretch()
        self.btn_save = QPushButton("Guardar compra")
        self.btn_save.setObjectName("mainButton")
        self.btn_save.clicked.connect(self._save_purchase)
        btm.addWidget(self.btn_save)
        cart_layout.addLayout(btm)

        cart_wrap.setLayout(cart_layout)
        inner.addWidget(cart_wrap)
        inner.setStretchFactor(0, 3)
        inner.setStretchFactor(1, 2)
        create_l.addWidget(inner)
        create_wrap.setLayout(create_l)
        split.addWidget(create_wrap)

        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        root.addWidget(split)
        self.setLayout(root)

        self._catalog_all: List[Dict[str, Any]] = []
        self._catalog_filtered: List[Dict[str, Any]] = []
        if not defer_load:
            self._ensure_loaded()
        QTimer.singleShot(0, self._focus_scanner_input)

    def _focus_scanner_input(self):
        """Deja listo el campo donde escribe el lector USB."""
        try:
            self.search.setFocus()
            self.search.selectAll()
        except Exception:
            pass
        self._render_cart()

    def _set_qty_mode(self, unidad: Optional[str]):
        """Implementa la operación `_set_qty_mode` dentro de la clase `PurchaseCreateView`."""
        granel = is_granel_unit(unidad)
        self.qty_int.setVisible(not granel)
        self.lbl_grams.setVisible(granel)
        self.grams.setVisible(granel)
        self.btn_250g.setVisible(granel)
        self.btn_500g.setVisible(granel)
        self.btn_1000g.setVisible(granel)
        self.lbl_cost.setText("Costo por kg (fijo):" if granel else "Costo unitario (fijo):")
        self.cost.setPrefix("$ ")
        _clear_spinbox_display(self.cost, "Costo por kg" if granel else "Costo unitario")
        # Siempre resetear AMBOS controles de cantidad al cambiar de modo,
        # para no heredar el dígito del modo anterior (granel→pieza o pieza→granel)
        if granel:
            _set_blank_numeric_input(self.grams, "Gramos")
            _set_blank_numeric_input(self.qty_int, "Cantidad")
        else:
            _set_blank_numeric_input(self.qty_int, "Cantidad")
            _set_blank_numeric_input(self.grams, "Gramos")

    def _current_qty_value(self) -> int:
        """Implementa la operación `_current_qty_value` dentro de la clase `PurchaseCreateView`."""
        d = self._selected_catalog()
        if d and is_granel_product(d):
            return int(self.grams.value())
        return int(self.qty_int.value())

    def _reset_capture_after_save(self):
        """Implementa la operación `_reset_capture_after_save` dentro de la clase `PurchaseCreateView`."""
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._catalog_filtered = list(self._catalog_all)
        self._render_catalog()
        self.tbl_catalog.clearSelection()
        _set_blank_numeric_input(self.qty_int, "Cantidad")
        _set_blank_numeric_input(self.grams, "Gramos")
        _set_blank_numeric_input(self.cost, "Costo unitario")
        self._set_qty_mode(None)

    def _ensure_loaded(self):
        """Implementa la operación `_ensure_loaded` dentro de la clase `PurchaseCreateView`."""
        if self._loaded:
            return
        self._load_providers()
        self._load_catalog()
        self.refresh_history()
        self._loaded = True

    def refresh(self):
        """Recarga la información visible de `PurchaseCreateView`."""
        self._ensure_loaded()
        self._load_providers()
        self._load_catalog()
        self.refresh_history()
        if self.status:
            self.status.info("Compras actualizado.")

    def refresh_history(self):
        """Implementa la operación `refresh_history` dentro de la clase `PurchaseCreateView`."""
        try:
            fecha_ini = self.date_from.date().toString("yyyy-MM-dd")
            fecha_fin = self.date_to.date().toString("yyyy-MM-dd")
            cols, rows = fetch_purchase_history(fecha_ini, fecha_fin)
            self.tbl_hist._data = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
            self.tbl_hist.setColumnCount(len(cols))
            self.tbl_hist.setHorizontalHeaderLabels(pretty_cols(cols))
            self.tbl_hist.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.tbl_hist.setItem(r, c, QTableWidgetItem(shown))
            self.tbl_hist.resizeColumnsToContents()
            self.tbl_hist.horizontalHeader().setStretchLastSection(True)
        except Exception as e:
            logger.exception("Error al cargar historial de compras")
            show_error(self, "Error ❌", str(e))

    def _show_purchase_detail_popup(self, *_):
        """Implementa la operación `_show_purchase_detail_popup` dentro de la clase `PurchaseCreateView`."""
        id_compra = selected_row_id(self.tbl_hist, "_id_compra_real")
        if id_compra is None:
            show_warn(self, "Selecciona una compra", "Selecciona una fila del historial de compras.")
            return
        try:
            cols, rows = fetch_purchase_detail(id_compra)
            show_detail_popup(self, f"Detalle de compra #{id_compra}", cols, rows)
        except Exception as e:
            logger.exception("No se pudo mostrar detalle de compra")
            show_error(self, "Error ❌", str(e))

    def _load_providers(self):
        """Implementa la operación `_load_providers` dentro de la clase `PurchaseCreateView`."""
        _, rows = db_fetchall("SELECT id_proveedor, nombre FROM dbo.proveedor WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;")
        cur = self.cmb_prov.currentData()
        self.cmb_prov.clear()
        self.cmb_prov.addItem("— Selecciona proveedor —", None)
        idx_set = 0
        for i, r in enumerate(rows, start=1):
            self.cmb_prov.addItem(str(r[1]), int(r[0]))
            if cur is not None and r[0] is not None and int(r[0]) == int(cur):
                idx_set = i
        if self.cmb_prov.count() > 0:
            self.cmb_prov.setCurrentIndex(idx_set)

    def _load_catalog(self):
        """Implementa la operación `_load_catalog` dentro de la clase `PurchaseCreateView`."""
        cols, rows = db_fetchall("""
            SELECT TOP 2000
                id_producto, nombre, unidad_medida, codigo_barras, marca,
                precio_compra, precio_venta, stock, activo, costo_promedio
            FROM dbo.producto
            WHERE activo = 1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY id_producto DESC;
        """)
        self._catalog_all = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
        self._filter_catalog()

    def _filter_catalog(self):
        """Implementa la operación `_filter_catalog` dentro de la clase `PurchaseCreateView`."""
        q = (self.search.text() or "").strip().lower()
        out = []
        for d in self._catalog_all:
            blob = f"{d.get('nombre','')} {d.get('codigo_barras','')} {d.get('marca','')}".lower()
            if q == "" or q in blob:
                out.append(d)
        self._catalog_filtered = out
        self._render_catalog()

    def _find_product_by_barcode(self, barcode: str) -> Optional[Dict[str, Any]]:
        code = str(barcode or "").strip()
        if not code:
            return None
        for d in self._catalog_all:
            if str(d.get("codigo_barras") or "").strip() == code:
                return d
        try:
            cols, rows = db_fetchall("""
                SELECT TOP 1
                    id_producto, nombre, unidad_medida, codigo_barras, marca,
                    precio_compra, precio_venta, stock, activo
                FROM dbo.producto
                WHERE LTRIM(RTRIM(ISNULL(codigo_barras,'')))=?
                  AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
                ORDER BY id_producto DESC;
            """, (code,))
            if rows:
                return {cols[i]: rows[0][i] for i in range(len(cols))}
        except Exception:
            logger.exception("No se pudo buscar producto por código de barras en compras")
        return None

    def _select_catalog_product(self, product: Dict[str, Any]) -> bool:
        pid = safe_int(product.get("id_producto"))
        if not pid:
            return False
        self._catalog_filtered = [d for d in self._catalog_all if safe_int(d.get("id_producto")) == pid]
        if not self._catalog_filtered:
            self._catalog_all.insert(0, product)
            self._catalog_filtered = [product]
        self._render_catalog()
        if not self._catalog_filtered:
            return False
        self.tbl_catalog.selectRow(0)
        self.tbl_catalog.setCurrentCell(0, 0)
        self._sync_cost_from_selected()
        self._focus_purchase_quantity()
        return True

    def _is_probable_barcode(self, text: str) -> bool:
        value = str(text or "").strip()
        compact = "".join(ch for ch in value if ch.isalnum())
        return len(compact) >= 5 and compact.isalnum()

    def _schedule_scanner_lookup(self, text: str):
        """Programa selección automática del escáner aunque no envíe Enter."""
        value = str(text or "").strip()
        timer = getattr(self, "_scanner_timer", None)
        if timer is None:
            return
        if not value or not self._is_probable_barcode(value):
            timer.stop()
            return
        timer.start(180)

    def _handle_scanner_auto_lookup(self):
        query = (self.search.text() or "").strip()
        if not query or not self._is_probable_barcode(query):
            return
        now = time.monotonic()
        last_query, last_time = getattr(self, "_scanner_last_processed", ("", 0.0))
        if query == last_query and (now - float(last_time or 0)) < 0.80:
            return
        product = self._find_product_by_barcode(query)
        if not product:
            return
        self._scanner_last_processed = (query, now)
        self._select_catalog_product(product)

    def _handle_product_lookup(self):
        """Selecciona por código de barras desde compras."""
        query = (self.search.text() or "").strip()
        if not query:
            return
        product = self._find_product_by_barcode(query)
        if product:
            self._scanner_last_processed = (query, time.monotonic())
            self._select_catalog_product(product)
            return
        if self._is_probable_barcode(query):
            show_warn(self, "Producto no encontrado", "No encontré un producto con ese código de barras.")
            return
        if len(self._catalog_filtered) == 1:
            self._select_catalog_product(self._catalog_filtered[0])

    def _focus_purchase_quantity(self):
        """En compras, después del escaneo deja listo el campo de cantidad."""
        try:
            d = self._selected_catalog()
            if d and is_granel_product(d):
                self.grams.setFocus()
                self.grams.selectAll()
            else:
                self.qty_int.setFocus()
                self.qty_int.selectAll()
        except Exception:
            logger.exception("No se pudo enfocar cantidad después del escaneo en compras")

    def _render_catalog(self):
        """Implementa la operación `_render_catalog` dentro de la clase `PurchaseCreateView`."""
        cols = ["id_producto", "nombre", "unidad_medida", "codigo_barras", "marca", "precio_compra", "precio_venta", "stock", "activo"]
        self.tbl_catalog._data = self._catalog_filtered
        self.tbl_catalog.setColumnCount(len(cols))
        self.tbl_catalog.setHorizontalHeaderLabels(pretty_cols(cols))
        self.tbl_catalog.setRowCount(len(self._catalog_filtered))
        for r, d in enumerate(self._catalog_filtered):
            row_values = []
            for c, col in enumerate(cols):
                val = d.get(col)
                if col == "nombre":
                    unidad = d.get("unidad_medida") or "pieza"
                    display = f"{val} ({'granel' if is_granel_unit(unidad) else unidad})"
                elif col == "unidad_medida":
                    display = "granel" if is_granel_unit(d.get("unidad_medida")) else val
                elif col == "stock":
                    display = format_stock_value(val, d.get("unidad_medida"))
                else:
                    display = format_table_cell_value(col, val, d)
                row_values.append(val)
                self.tbl_catalog.setItem(r, c, QTableWidgetItem("" if display is None else str(display)))
            apply_low_stock_alert(self.tbl_catalog, cols, r, row_values)
        self.tbl_catalog.resizeColumnsToContents()
        self.tbl_catalog.horizontalHeader().setStretchLastSection(True)

    def _selected_catalog(self):
        """Implementa la operación `_selected_catalog` dentro de la clase `PurchaseCreateView`."""
        sel = self.tbl_catalog.selectionModel().selectedRows()
        if not sel:
            return None
        idx = sel[0].row()
        data = getattr(self.tbl_catalog, "_data", [])
        return data[idx] if 0 <= idx < len(data) else None

    def _sync_cost_from_selected(self):
        """Implementa la operación `_sync_cost_from_selected` dentro de la clase `PurchaseCreateView`."""
        d = self._selected_catalog()
        if not d:
            _set_blank_numeric_input(self.cost, "Costo unitario")
            return
        try:
            self._set_qty_mode(d.get("unidad_medida"))
            candidatos = [d.get("precio_compra"), d.get("costo_promedio"), d.get("precio_venta")]
            precio_base = 0.0
            for cand in candidatos:
                try:
                    val = float(cand)
                    if val > 0:
                        precio_base = val
                        break
                except Exception:
                    continue
            self.cost.blockSignals(True)
            self.cost.setValue(float(precio_base or 0))
            self.cost.blockSignals(False)
        except Exception:
            logger.exception("No se pudo sincronizar costo desde catálogo")

    def _add_selected(self):
        """Implementa la operación `_add_selected` dentro de la clase `PurchaseCreateView`."""
        d = self._selected_catalog()
        if not d:
            return

        pid = int(d["id_producto"])
        qty = int(self._current_qty_value())
        cost = float(self.cost.value())

        if qty <= 0:
            show_warn(self, "Cantidad inválida", "Ingresa una cantidad mayor a 0.")
            return

        if cost <= 0:
            show_warn(self, "Costo inválido", "El costo debe ser mayor a 0.")
            return

        if pid in self.cart:
            self.cart[pid]["cantidad"] += qty
            self.cart[pid]["costo"] = cost
            self.cart[pid]["tipo_unidad_compra"] = self.cmb_tipo_unidad.currentData() or "pieza"
        else:
            self.cart[pid] = {
                "id_producto": pid,
                "nombre": d.get("nombre", ""),
                "unidad_medida": str(d.get("unidad_medida") or "pieza"),
                "cantidad": qty,
                "costo": cost,
                "tipo_unidad_compra": self.cmb_tipo_unidad.currentData() or "pieza",
            }
        self._render_cart()

    def _selected_cart_pid(self):
        """Implementa la operación `_selected_cart_pid` dentro de la clase `PurchaseCreateView`."""
        sel = self.tbl_cart.selectionModel().selectedRows()
        if not sel:
            return None
        r = sel[0].row()
        data = getattr(self.tbl_cart, "_data", [])
        return int(data[r]["id_producto"]) if 0 <= r < len(data) else None

    def _remove_cart(self):
        """Implementa la operación `_remove_cart` dentro de la clase `PurchaseCreateView`."""
        pid = self._selected_cart_pid()
        if pid is not None:
            self.cart.pop(pid, None)
            self._render_cart()

    def _clear_cart(self):
        """Implementa la operación `_clear_cart` dentro de la clase `PurchaseCreateView`."""
        if not self.cart:
            return
        if confirm_action(self, "vaciar el carrito", "Se quitarán todos los productos capturados."):
            self.cart = {}
            self._render_cart()

    def _edit_cart_qty(self, row, _column):
        """Implementa la operación `_edit_cart_qty` dentro de la clase `PurchaseCreateView`."""
        data = getattr(self.tbl_cart, "_data", [])
        if not (0 <= row < len(data)):
            return
        try:
            pid = int(data[row]["id_producto"])
        except Exception:
            logger.exception("No se pudo obtener id_producto de la fila seleccionada")
            return
        item = self.cart.get(pid)
        if not item:
            return
        unidad = item.get("unidad_medida", "pieza")
        actual = safe_int(item.get("cantidad"), 1)
        titulo = "Editar cantidad"
        etiqueta = f"Nueva cantidad para {item.get('nombre', 'producto')}:"
        nuevo, ok = QInputDialog.getInt(self, titulo, etiqueta, actual, 0, 50000, 1)
        if not ok:
            return
        if nuevo <= 0:
            if confirm_action(
                self,
                "quitar el producto del carrito",
                f"Producto: {item.get('nombre', 'producto')}",
            ):
                self.cart.pop(pid, None)
                self._render_cart()
            return

        # En compras NO se limita por stock — se está comprando para aumentarlo
        item["cantidad"] = int(nuevo)
        self._render_cart()

    def _render_cart(self):
        """Implementa la operación `_render_cart` dentro de la clase `PurchaseCreateView`."""
        cols = ["Producto", "Unidad", "Tipo compra", "Cantidad", "Costo", "Importe"]
        data = []
        total = 0.0
        for pid, it in self.cart.items():
            unidad = it.get("unidad_medida", "pieza")
            imp = calc_line_amount(it["cantidad"], unidad, it["costo"])
            total += imp
            cantidad_txt = format_qty_value(it["cantidad"], unidad)
            data.append({
                "id_producto": pid,
                "Producto": it["nombre"],
                "Unidad": "granel" if is_granel_unit(unidad) else unidad,
                "Tipo compra": it.get("tipo_unidad_compra", "pieza"),
                "Cantidad": cantidad_txt,
                "Costo": format_compact_numeric(it['costo']),
                "Importe": format_compact_numeric(imp),
            })
        self.tbl_cart._data = data
        self.tbl_cart.setColumnCount(len(cols))
        self.tbl_cart.setHorizontalHeaderLabels(cols)
        self.tbl_cart.setRowCount(len(data))
        for r, d in enumerate(data):
            for c, col in enumerate(cols):
                self.tbl_cart.setItem(r, c, QTableWidgetItem(str(d.get(col, ""))))
        self.tbl_cart.resizeColumnsToContents()
        self.tbl_cart.horizontalHeader().setStretchLastSection(True)
        self.lbl_total.setText(f"Total: ${total:.2f}")

    def export_excel(self):
        """Exporta la información actual de `PurchaseCreateView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.tbl_hist)
        export_tables_to_excel(self, "compras", [("Historial compras", headers, rows, True)])

    def _save_purchase(self):
        """Guarda la compra actual y sus partidas, actualizando el inventario."""
        if not self.cart:
            show_warn(self, "Carrito vacío", "Agrega productos a la compra.")
            return

        for _, it in self.cart.items():
            if float(it["costo"]) <= 0:
                show_warn(self, "Costo inválido", f"El costo debe ser mayor a 0 para: {it['nombre']}")
                return

        id_proveedor = self.cmb_prov.currentData()
        if id_proveedor is None:
            show_warn(self, "Dato faltante", "Selecciona un proveedor para guardar la compra.")
            return

        detalle = []
        for pid, it in self.cart.items():
            tipo_unidad_compra = str(it.get("tipo_unidad_compra") or "pieza").strip() or "pieza"
            detalle.append({
                "id_producto": int(pid),
                "cantidad": int(round(float(it["cantidad"]))),
                "costo": ui_price_to_db(it["costo"], it.get("unidad_medida")),
                "tipo_unidad_compra": tipo_unidad_compra,
            })
        detalle_json = json.dumps(detalle, ensure_ascii=False)

        numero_factura = self.txt_factura.text().strip() or None
        fecha_cdmx = get_cdmx_now_naive()
        try:
            row = db_exec_sp_return_one(
                "EXEC dbo.sp_crear_compra_json @id_proveedor=?, @id_empleado=?, @detalle_json=?, @fecha=?, @numero_factura=?;",
                (int(id_proveedor) if id_proveedor is not None else None, int(self.id_empleado or 0), detalle_json, fecha_cdmx, numero_factura)
            )
        except Exception as e:
            logger.exception("Error al guardar compra")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))
            return

        id_compra = row[0] if row else None
        logger.info("Compra creada ID=%s", id_compra)
        self.cart = {}
        self._render_cart()
        self.refresh()
        self.cmb_prov.setCurrentIndex(0)
        self.txt_factura.clear()
        self._reset_capture_after_save()
        if self.status:
            self.status.info(f"Compra creada: ID Compra = {id_compra}")


# =====================================================================================
# VISTA DE VENTAS
# =====================================================================================
class SalesView(QWidget):
    """Vista principal de ventas con buscador, carrito, métodos de pago y generación de ticket."""
    def __init__(self, parent=None, status: Optional[StatusBarLite] = None, id_empleado: Optional[int] = None, cashier_name: str = "", defer_load: bool = False):
        """Inicializa la clase `SalesView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.status = status
        self.id_empleado = id_empleado
        self.nombre_cajero = cashier_name or "Cajero"
        self.cart: Dict[int, Dict[str, Any]] = {}
        self._loaded = False

        root = QVBoxLayout()
        title = QLabel("💰 Ventas")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        split = QSplitter(Qt.Vertical)

        hist_wrap = QWidget()
        hist_l = QVBoxLayout()
        rowh = QHBoxLayout()
        rowh.addWidget(QLabel("Historial"))
        rowh.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("dd/MM/yyyy")
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        rowh.addWidget(self.date_from)
        rowh.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("dd/MM/yyyy")
        self.date_to.setDate(QDate.currentDate())
        rowh.addWidget(self.date_to)
        rowh.addStretch()
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh_all)
        rowh.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        rowh.addWidget(self.btn_export)
        hist_l.addLayout(rowh)

        self.tbl_hist = QTableWidget()
        enhance_table_visuals(self.tbl_hist)
        self.tbl_hist.setAlternatingRowColors(True)
        self.tbl_hist.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_hist.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_hist.verticalHeader().setVisible(False)
        self.tbl_hist.cellDoubleClicked.connect(self._show_sale_detail_popup)
        hist_l.addWidget(self.tbl_hist)
        hist_wrap.setLayout(hist_l)
        split.addWidget(hist_wrap)

        create_wrap = QWidget()
        create_l = QVBoxLayout()

        section_row = QHBoxLayout()
        self.lbl_new_sale = QLabel("Nueva venta")
        self.lbl_new_sale.setStyleSheet(SECTION_TITLE_STYLE)
        section_row.addWidget(self.lbl_new_sale)
        section_row.addStretch()
        create_l.addLayout(section_row)

        top = QHBoxLayout()
        top.addWidget(QLabel("Cliente:"))
        self.cmb_cliente = SearchableComboBox()
        top.addWidget(self.cmb_cliente, 2)

        top.addWidget(QLabel("Método de pago:"))
        self.cmb_pago = SearchableComboBox()
        self.cmb_pago.addItem("Efectivo", "EFECTIVO")
        self.cmb_pago.addItem("Tarjeta", "TARJETA")
        self.cmb_pago.addItem("Transferencia", "TRANSFERENCIA")
        self.cmb_pago.addItem("Otro", "OTRO")
        self.cmb_pago.currentIndexChanged.connect(self._toggle_pago_widgets)
        self.cmb_pago.setFixedWidth(120)
        top.addWidget(self.cmb_pago, 0)

        top.addWidget(QLabel("Buscar producto:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / código de barras / marca")
        self.search.textChanged.connect(self._filter_catalog)
        self.search.returnPressed.connect(self._handle_product_lookup)
        self._scanner_timer = QTimer(self)
        self._scanner_timer.setSingleShot(True)
        self._scanner_timer.timeout.connect(self._handle_scanner_auto_lookup)
        self._scanner_last_processed = ("", 0.0)
        self.search.textEdited.connect(self._schedule_scanner_lookup)
        top.addWidget(self.search, 3)

        self.lbl_qty_mode = QLabel("Cantidad:")
        self.lbl_qty_mode.setFixedWidth(62)
        top.addWidget(self.lbl_qty_mode)

        self.qty_stack = QStackedWidget()
        self.qty_stack.setMinimumWidth(0)
        self.qty_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.qty = QSpinBox()
        self.qty.setRange(1, 10000)
        self.qty.setSingleStep(1)
        self.qty.setValue(1)
        self.qty.setFixedWidth(110)
        self.qty_stack.addWidget(self.qty)

        grams_wrap = QWidget()
        grams_row = QHBoxLayout(grams_wrap)
        grams_row.setContentsMargins(0, 0, 0, 0)
        grams_row.setSpacing(6)

        self.grams = QSpinBox()
        self.grams.setRange(1, 50000)
        self.grams.setSingleStep(50)
        self.grams.setValue(250)
        self.grams.setSuffix(" g")
        self.grams.setFixedWidth(110)
        self.grams.valueChanged.connect(self._sync_grams_to_qty)
        grams_row.addWidget(self.grams)

        self.lbl_disponible = QLabel("")
        self.lbl_disponible.setMinimumWidth(110)
        self.lbl_disponible.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        grams_row.addWidget(self.lbl_disponible)

        self.btn_250g = QPushButton("250 g")
        self.btn_500g = QPushButton("500 g")
        self.btn_1000g = QPushButton("1 kg")
        for _btn, _grams in ((self.btn_250g, 250), (self.btn_500g, 500), (self.btn_1000g, 1000)):
            _btn.setFixedWidth(60)
            _btn.clicked.connect(lambda _, g=_grams: self._set_sales_grams(g))
            grams_row.addWidget(_btn)

        self.qty_stack.addWidget(grams_wrap)
        self.qty_stack.setCurrentIndex(0)
        top.addWidget(self.qty_stack)

        self.lbl_price = QLabel("Precio fijo:")
        self.lbl_price.setFixedWidth(150)
        top.addWidget(self.lbl_price)
        self.price = QDoubleSpinBox()
        self.price.setRange(0.0, 1e12)
        self.price.setDecimals(2)
        self.price.setSpecialValueText("")
        self.price.setValue(0.0)
        self.price.setReadOnly(True)
        self.price.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.price.setToolTip("Se toma automáticamente del producto seleccionado")
        self.price.setFixedWidth(110)
        top.addWidget(self.price, 0)
        _clear_spinbox_display(self.price)

        self.btn_add = QPushButton("➕ Agregar")
        self.btn_add.setObjectName("mainButton")
        self.btn_add.clicked.connect(self._add_selected)
        top.addWidget(self.btn_add)
        create_l.addLayout(top)

        inner = QSplitter(Qt.Horizontal)

        self.tbl_catalog = QTableWidget()
        enhance_table_visuals(self.tbl_catalog)
        self.tbl_catalog.setAlternatingRowColors(True)
        self.tbl_catalog.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_catalog.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_catalog.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_catalog.verticalHeader().setVisible(False)
        self.tbl_catalog.itemSelectionChanged.connect(self._sync_price_from_selected)
        inner.addWidget(self.tbl_catalog)

        cart_side = QWidget()
        cart_l = QVBoxLayout()
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("Carrito"))
        r2.addStretch()
        self.btn_remove = QPushButton("🗑 Quitar")
        self.btn_remove.clicked.connect(self._remove_cart)
        r2.addWidget(self.btn_remove)
        self.btn_clear = QPushButton("🗑 Vaciar todo")
        self.btn_clear.clicked.connect(self._clear_cart)
        r2.addWidget(self.btn_clear)
        cart_l.addLayout(r2)

        self.tbl_cart = QTableWidget()
        enhance_table_visuals(self.tbl_cart)
        self.tbl_cart.setAlternatingRowColors(True)
        self.tbl_cart.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl_cart.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tbl_cart.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_cart.verticalHeader().setVisible(False)
        self.tbl_cart.cellDoubleClicked.connect(self._edit_cart_qty)
        cart_l.addWidget(self.tbl_cart)

        tot = QHBoxLayout()
        tot.addStretch()
        self.lbl_total = QLabel("Total: $0.00")
        self.lbl_total.setStyleSheet("font-size:16px; font-weight:bold;")
        tot.addWidget(self.lbl_total)
        cart_l.addLayout(tot)

        # ── Pago recibido (solo visible en efectivo) ──
        self.pago_row = QHBoxLayout()
        self.pago_row.addStretch()
        self.lbl_pago_label = QLabel("Pago recibido: $")
        self.lbl_pago_label.setFixedWidth(110)
        self.pago_row.addWidget(self.lbl_pago_label)
        self.spin_pago = QLineEdit()
        self.spin_pago.setFixedWidth(120)
        self.spin_pago.setPlaceholderText("Pagó con")
        self.spin_pago.setToolTip("Escribe cuánto entrega el cliente")
        self.spin_pago.clear()
        self.spin_pago.textChanged.connect(self._update_cambio)
        self.pago_row.addWidget(self.spin_pago)
        cart_l.addLayout(self.pago_row)

        # ── Cambio ──
        self.cambio_row = QHBoxLayout()
        self.cambio_row.addStretch()
        self.lbl_cambio = QLabel("Cambio: $0.00")
        self.lbl_cambio.setFixedWidth(190)
        self.lbl_cambio.setStyleSheet(f"font-size:15px; font-weight:bold; color:{DARK_ACCENT};")
        self.cambio_row.addWidget(self.lbl_cambio)
        cart_l.addLayout(self.cambio_row)

        btm = QHBoxLayout()
        btm.addStretch()
        self.btn_save = QPushButton("Guardar venta")
        self.btn_save.setObjectName("mainButton")
        self.btn_save.clicked.connect(self._save_sale)
        self.spin_pago.returnPressed.connect(self.btn_save.click)
        btm.addWidget(self.btn_save)
        cart_l.addLayout(btm)

        cart_side.setLayout(cart_l)
        inner.addWidget(cart_side)
        inner.setStretchFactor(0, 3)
        inner.setStretchFactor(1, 2)

        create_l.addWidget(inner)
        create_wrap.setLayout(create_l)
        split.addWidget(create_wrap)

        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 3)
        root.addWidget(split)
        self.setLayout(root)

        self._catalog_all: List[Dict[str, Any]] = []
        self._catalog_filtered: List[Dict[str, Any]] = []
        self._render_cart()
        # Estado inicial: mostrar pago/cambio solo si es efectivo
        self._toggle_pago_widgets()
        if not defer_load:
            self._ensure_loaded()

    def _ensure_loaded(self):
        """Implementa la operación `_ensure_loaded` dentro de la clase `SalesView`."""
        if self._loaded:
            return
        self._load_clients()
        self._load_catalog()
        self.refresh_history()
        self._loaded = True

    def _current_total(self) -> float:
        """Implementa la operación `_current_total` dentro de la clase `SalesView`."""
        total = 0.0
        for it in self.cart.values():
            subtotal = calc_line_amount(it["cantidad"], it.get("unidad_medida"), it["precio"])
            descuento = safe_float(it.get("descuento_aplicado", 0.0))
            total += max(0.0, subtotal - descuento)
        return total

    def _get_active_promo_for_product(self, id_producto: int, cantidad: int, precio_ui: float, unidad: Optional[str]) -> Optional[Dict[str, Any]]:
        """Implementa la operación `_get_active_promo_for_product` dentro de la clase `SalesView`."""
        try:
            cols, rows = db_fetchall("""
                SELECT id_promocion, promo_nombre, tipo, valor, cantidad_min
                FROM dbo.v_promos_activas_producto
                WHERE id_producto=? AND ? >= ISNULL(cantidad_min,1)
                ORDER BY cantidad_min DESC, id_promocion DESC;
            """, (int(id_producto), int(cantidad)))
        except Exception:
            try:
                cols, rows = db_fetchall("""
                    SELECT p.id_promocion, p.nombre AS promo_nombre, p.tipo, p.valor, pd.cantidad_min
                    FROM dbo.promocion p
                    INNER JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
                    WHERE pd.id_producto=?
                      AND p.activa=1
                      AND ISNULL(p.id_estatus,1)=1
                      AND ISNULL(p.eliminado,0)=0
                      AND CONVERT(date, GETDATE()) BETWEEN p.fecha_inicio AND p.fecha_fin
                      AND ? >= ISNULL(pd.cantidad_min,1)
                    ORDER BY pd.cantidad_min DESC, p.id_promocion DESC;
                """, (int(id_producto), int(cantidad)))
            except Exception:
                logger.exception("No se pudieron consultar promociones activas")
                return None

        if not rows:
            return None

        subtotal = calc_line_amount(cantidad, unidad, precio_ui)
        mejor = None
        mejor_desc = 0.0
        for row in rows:
            rec = {cols[i]: row[i] for i in range(len(cols))}
            tipo = str(rec.get("tipo") or "").strip().upper()
            valor = safe_float(rec.get("valor"), 0.0)
            descuento = 0.0
            if subtotal <= 0 or valor <= 0:
                descuento = 0.0
            elif tipo == "PORCENTAJE":
                descuento = round(subtotal * (valor / 100.0), 2)
            elif tipo == "FIJO":
                descuento = round(min(valor, subtotal), 2)
            else:
                continue
            if descuento > mejor_desc + 1e-9:
                mejor_desc = descuento
                mejor = {
                    "id_promocion": safe_int(rec.get("id_promocion")) or None,
                    "promo_nombre": str(rec.get("promo_nombre") or "").strip(),
                    "tipo": tipo,
                    "valor": valor,
                    "cantidad_min": safe_int(rec.get("cantidad_min"), 1),
                    "descuento_aplicado": descuento,
                }
        return mejor if mejor_desc > 0 else None

    def _decorate_cart_item_with_promo(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """Implementa la operación `_decorate_cart_item_with_promo` dentro de la clase `SalesView`."""
        pid = safe_int(item.get("id_producto"))
        cantidad = safe_int(item.get("cantidad"))
        unidad = item.get("unidad_medida")
        precio = safe_float(item.get("precio"))
        promo = self._get_active_promo_for_product(pid, cantidad, precio, unidad)
        if promo:
            item["id_promocion"] = promo.get("id_promocion")
            item["descuento_aplicado"] = safe_float(promo.get("descuento_aplicado"), 0.0)
            item["promo_nombre"] = promo.get("promo_nombre") or "Promoción"
            item["promo_tipo"] = promo.get("tipo")
            item["promo_valor"] = promo.get("valor")
        else:
            item["id_promocion"] = None
            item["descuento_aplicado"] = 0.0
            item["promo_nombre"] = ""
            item["promo_tipo"] = None
            item["promo_valor"] = 0.0
        return item

    def _toggle_pago_widgets(self):
        """Mantiene estable la fila de pago al alternar entre efectivo y otros métodos."""
        if not all(hasattr(self, attr) for attr in ("cmb_pago", "lbl_pago_label", "spin_pago", "lbl_cambio")):
            return
        efectivo = self.cmb_pago.currentData() == "EFECTIVO"
        self.lbl_pago_label.setVisible(efectivo)
        self.spin_pago.setVisible(efectivo)
        self.lbl_cambio.setVisible(efectivo)
        if efectivo:
            self._update_cambio()
        else:
            self.spin_pago.blockSignals(True)
            self.spin_pago.clear()
            self.spin_pago.blockSignals(False)
            self.lbl_cambio.setText("Cambio: —")

    def _update_cambio(self):
        """Recalcula y muestra el cambio al cliente en tiempo real."""
        # Solo actúa si el método de pago es efectivo
        if self.cmb_pago.currentData() != "EFECTIVO":
            return
        total = self._current_total()
        pago = safe_float(self.spin_pago.text())
        cambio = pago - total
        if cambio < 0:
            self.lbl_cambio.setText(f"Cambio: —  (faltan ${abs(cambio):.2f})")
            self.lbl_cambio.setStyleSheet(f"font-size:15px; font-weight:bold; color:{DANGER};")
        else:
            self.lbl_cambio.setText(f"Cambio: ${cambio:.2f}")
            self.lbl_cambio.setStyleSheet(f"font-size:15px; font-weight:bold; color:{DARK_ACCENT};")

    def export_excel(self):
        """Exporta la información actual de `SalesView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.tbl_hist)
        export_tables_to_excel(self, "ventas", [("Historial ventas", headers, rows, True)])

    def refresh_all(self):
        """Implementa la operación `refresh_all` dentro de la clase `SalesView`."""
        self._ensure_loaded()
        self._load_clients()
        self._load_catalog()
        self.refresh_history()
        if self.status:
            self.status.info("Ventas actualizado.")
        QTimer.singleShot(0, self._focus_scanner_input)

    def _focus_scanner_input(self):
        """Deja listo el campo donde escribe el lector USB."""
        try:
            self.search.setFocus()
            self.search.selectAll()
        except Exception:
            pass

    def _schedule_scanner_lookup(self, text: str):
        """Programa la lectura automática del escáner incluso si no envía Enter."""
        value = str(text or "").strip()
        timer = getattr(self, "_scanner_timer", None)
        if timer is None:
            return
        if not value or not self._is_probable_barcode(value):
            timer.stop()
            return
        timer.start(180)

    def _handle_scanner_auto_lookup(self):
        """Agrega automáticamente un producto cuando el lector termina de escribir el código."""
        query = (self.search.text() or "").strip()
        if not query or not self._is_probable_barcode(query):
            return
        now = time.monotonic()
        last_query, last_time = getattr(self, "_scanner_last_processed", ("", 0.0))
        if query == last_query and (now - float(last_time or 0)) < 0.80:
            return
        product = self._find_product_by_barcode(query)
        if not product:
            return
        self._scanner_last_processed = (query, now)
        if self._select_catalog_product(product):
            self._add_selected()

    def _reset_capture_after_save(self):
        """Implementa la operación `_reset_capture_after_save` dentro de la clase `SalesView`."""
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._catalog_filtered = list(self._catalog_all)
        self._render_catalog()
        self.tbl_catalog.clearSelection()
        self.qty.setValue(1)
        self.grams.setValue(250)
        _set_blank_numeric_input(self.price)
        self.lbl_price.setText("Precio fijo:")
        self.spin_pago.clear()
        self._set_sales_qty_mode(None)
        self._update_cambio()
        QTimer.singleShot(0, self._focus_scanner_input)

    def _load_clients(self):
        """Implementa la operación `_load_clients` dentro de la clase `SalesView`."""
        _, rows = db_fetchall("SELECT id_cliente, nombre FROM dbo.cliente WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;")
        self.cmb_cliente.clear()
        default_id = None
        for r in rows:
            cid = int(r[0])
            name = str(r[1])
            self.cmb_cliente.addItem(name, cid)
            if name.strip().lower() in ("público general", "publico general"):
                default_id = cid
        if default_id is not None:
            for i in range(self.cmb_cliente.count()):
                if self.cmb_cliente.itemData(i) == default_id:
                    self.cmb_cliente.setCurrentIndex(i)
                    break

    def _load_catalog(self):
        """Implementa la operación `_load_catalog` dentro de la clase `SalesView`."""
        cols, rows = db_fetchall("""
            SELECT TOP 2000 id_producto, nombre, unidad_medida, codigo_barras, marca, precio_venta, stock, activo
            FROM dbo.producto
            WHERE activo = 1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY id_producto DESC;
        """)
        self._catalog_all = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
        self._filter_catalog()

    def _filter_catalog(self):
        """Implementa la operación `_filter_catalog` dentro de la clase `SalesView`."""
        q = (self.search.text() or "").strip().lower()
        out = []
        for d in self._catalog_all:
            blob = f"{d.get('nombre','')} {d.get('codigo_barras','')} {d.get('marca','')}".lower()
            if q == "" or q in blob:
                out.append(d)
        self._catalog_filtered = out
        self._render_catalog()

    def _find_product_by_barcode(self, barcode: str) -> Optional[Dict[str, Any]]:
        code = str(barcode or "").strip()
        if not code:
            return None
        for d in self._catalog_all:
            if str(d.get("codigo_barras") or "").strip() == code:
                return d
        try:
            cols, rows = db_fetchall("""
                SELECT TOP 1 id_producto, nombre, unidad_medida, codigo_barras, marca, precio_venta, stock, activo
                FROM dbo.producto
                WHERE LTRIM(RTRIM(ISNULL(codigo_barras,'')))=?
                  AND activo=1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
                ORDER BY id_producto DESC;
            """, (code,))
            if rows:
                return {cols[i]: rows[0][i] for i in range(len(cols))}
        except Exception:
            logger.exception("No se pudo buscar producto por codigo de barras en BD")
        return None

    def _select_catalog_product(self, product: Dict[str, Any]) -> bool:
        pid = safe_int(product.get("id_producto"))
        if not pid:
            return False
        self._catalog_filtered = [d for d in self._catalog_all if safe_int(d.get("id_producto")) == pid]
        if not self._catalog_filtered:
            self._catalog_all.insert(0, product)
            self._catalog_filtered = [product]
        self._render_catalog()
        if not self._catalog_filtered:
            return False
        self.tbl_catalog.selectRow(0)
        self.tbl_catalog.setCurrentCell(0, 0)
        self._sync_price_from_selected()
        return True

    def _handle_product_lookup(self):
        """Agrega por código de barras o abre alta rápida si el código no existe."""
        query = (self.search.text() or "").strip()
        if not query:
            return

        product = self._find_product_by_barcode(query)
        if product:
            self._scanner_last_processed = (query, time.monotonic())
            if self._select_catalog_product(product):
                self._add_selected()
            return

        if self._is_probable_barcode(query):
            self._open_quick_product_dialog(query)
            return

        if len(self._catalog_filtered) == 1:
            if self._select_catalog_product(self._catalog_filtered[0]):
                self._add_selected()
            return

        show_warn(
            self,
            "Producto no encontrado",
            "No encontré un producto exacto. Escanea el código de barras o selecciona un producto de la lista."
        )

    def _is_probable_barcode(self, text: str) -> bool:
        value = str(text or "").strip()
        compact = "".join(ch for ch in value if ch.isalnum())
        return len(compact) >= 5 and compact.isalnum()

    def _quick_category_items(self) -> List[Tuple[str, Any]]:
        items: List[Tuple[str, Any]] = []
        try:
            _, rows = db_fetchall(
                "SELECT id_categoria, nombre FROM dbo.categoria "
                "WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;"
            )
            for row in rows:
                items.append((str(row[1]), int(row[0])))
        except Exception:
            logger.exception("No se pudieron cargar categorías para alta rápida")
        if items:
            return items
        try:
            db_execute("IF NOT EXISTS (SELECT 1 FROM dbo.categoria WHERE nombre='General') INSERT INTO dbo.categoria(nombre) VALUES('General');")
            _, rows = db_fetchall("SELECT TOP 1 id_categoria, nombre FROM dbo.categoria WHERE nombre='General' ORDER BY id_categoria;")
            for row in rows:
                items.append((str(row[1]), int(row[0])))
        except Exception:
            logger.exception("No se pudo crear/cargar categoría General")
        return items

    def _insert_product_from_scan(self, vals: Dict[str, Any]) -> int:
        with get_db_cursor(commit=True) as (_, cur):
            ident_row = None
            try:
                cur.execute("SELECT COLUMNPROPERTY(OBJECT_ID('dbo.producto'),'id_producto','IsIdentity');")
                ident_row = cur.fetchone()
            except Exception:
                logger.exception("No se pudo detectar si id_producto es identity")
            is_identity = bool(ident_row and ident_row[0] == 1)
            common = (
                vals["nombre"].strip(),
                vals.get("codigo_barras") or None,
                vals.get("marca") or None,
                int(vals["id_categoria"]) if vals.get("id_categoria") is not None else None,
                float(vals.get("precio_compra") or 0),
                float(vals.get("precio_venta") or 0),
                int(round(float(vals.get("stock") or 0))),
                1,
                vals.get("unidad_medida") or "pieza",
                0.0,
                None,
                None,
                None,
                float(vals.get("precio_compra") or 0),
                None,
                None,
            )
            if is_identity:
                cur.execute("""
                    INSERT INTO dbo.producto(
                        nombre, codigo_barras, marca, id_categoria, precio_compra, precio_venta, stock, activo, unidad_medida,
                        stock_minimo, stock_maximo, ubicacion, contenido_neto, costo_promedio, fecha_caducidad, id_proveedor_principal
                    )
                    OUTPUT INSERTED.id_producto
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, common)
                if not _advance_to_resultset(cur):
                    raise RuntimeError("No se pudo recuperar el ID del producto insertado.")
                row = cur.fetchone()
                return safe_int(row[0] if row else 0)

            cur.execute("SELECT ISNULL(MAX(id_producto),0)+1 FROM dbo.producto;")
            row = cur.fetchone()
            next_id = safe_int(row[0] if row else 1, 1)
            cur.execute("""
                INSERT INTO dbo.producto(
                    id_producto, nombre, codigo_barras, marca, id_categoria, precio_compra, precio_venta, stock, activo, unidad_medida,
                    stock_minimo, stock_maximo, ubicacion, contenido_neto, costo_promedio, fecha_caducidad, id_proveedor_principal
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """, (next_id,) + common)
            return next_id

    def _open_quick_product_dialog(self, barcode: str):
        """Alta rápida desde ventas con el código escaneado ya capturado."""
        existing = db_fetchone(
            "SELECT TOP 1 nombre FROM dbo.producto WHERE codigo_barras=? AND ISNULL(eliminado,0)=0;",
            (barcode,)
        )
        if existing:
            show_warn(self, "Código ya registrado", f"El código pertenece a un producto no disponible: {existing[0]}")
            return

        categories = self._quick_category_items()
        if not categories:
            show_warn(self, "Categoría faltante", "No hay categorías disponibles para guardar el producto.")
            return

        dlg = QDialog(self)
        dlg.setWindowTitle("Alta rápida de producto")
        dlg.resize(420, 360)
        layout = QVBoxLayout(dlg)
        info = QLabel(f"Código no encontrado:\n{barcode}")
        info.setStyleSheet("font-weight:bold;")
        layout.addWidget(info)

        form = QFormLayout()
        txt_nombre = QLineEdit()
        txt_nombre.setPlaceholderText("Nombre del producto")
        txt_codigo = QLineEdit(barcode)
        txt_codigo.setReadOnly(True)
        txt_marca = QLineEdit()
        cmb_categoria = SearchableComboBox()
        for label, value in categories:
            cmb_categoria.addItem(label, value)
        cmb_unidad = SearchableComboBox()
        cmb_unidad.addItem("pieza", "pieza")
        cmb_unidad.addItem("granel", "granel")
        precio_venta = QDoubleSpinBox()
        precio_venta.setRange(0, 1e12)
        precio_venta.setDecimals(2)
        precio_venta.setPrefix("$")
        precio_compra = QDoubleSpinBox()
        precio_compra.setRange(0, 1e12)
        precio_compra.setDecimals(2)
        precio_compra.setPrefix("$")
        stock = QSpinBox()
        stock.setRange(0, 1000000)
        stock.setValue(1)

        form.addRow("Nombre:", txt_nombre)
        form.addRow("Código:", txt_codigo)
        form.addRow("Marca:", txt_marca)
        form.addRow("Categoría:", cmb_categoria)
        form.addRow("Unidad:", cmb_unidad)
        form.addRow("Precio venta:", precio_venta)
        form.addRow("Precio compra:", precio_compra)
        form.addRow("Stock inicial:", stock)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Guardar y agregar")
        buttons.button(QDialogButtonBox.Cancel).setText("Cancelar")
        layout.addWidget(buttons)

        def save_quick_product():
            nombre = txt_nombre.text().strip()
            if not nombre:
                show_warn(dlg, "Dato faltante", "Escribe el nombre del producto.")
                txt_nombre.setFocus()
                return
            if precio_venta.value() <= 0:
                show_warn(dlg, "Dato faltante", "Captura el precio de venta.")
                precio_venta.setFocus()
                return
            vals = {
                "nombre": nombre,
                "codigo_barras": barcode,
                "marca": txt_marca.text().strip() or None,
                "id_categoria": cmb_categoria.currentData(),
                "unidad_medida": cmb_unidad.currentData() or "pieza",
                "precio_compra": precio_compra.value(),
                "precio_venta": precio_venta.value(),
                "stock": stock.value(),
            }
            try:
                new_id = self._insert_product_from_scan(vals)
            except Exception as exc:
                logger.exception("No se pudo guardar producto desde escáner")
                msg = friendly_db_error_message(exc)
                show_error(dlg, "Error al guardar", msg or str(exc))
                return
            dlg.done(int(new_id) if new_id else QDialog.Accepted)

        buttons.accepted.connect(save_quick_product)
        buttons.rejected.connect(dlg.reject)
        txt_nombre.setFocus()

        result = dlg.exec_()
        if result == QDialog.Rejected:
            self.search.setFocus()
            self.search.selectAll()
            return

        new_id = safe_int(result)
        self._load_catalog()
        product = None
        for d in self._catalog_all:
            if safe_int(d.get("id_producto")) == new_id or str(d.get("codigo_barras") or "").strip() == barcode:
                product = d
                break
        if product and self._select_catalog_product(product):
            self._add_selected()
        else:
            self.search.setFocus()
            self.search.selectAll()

    def _render_catalog(self):
        """Implementa la operación `_render_catalog` dentro de la clase `SalesView`."""
        cols = ["id_producto", "nombre", "unidad_medida", "codigo_barras", "marca", "precio_venta", "stock"]
        self.tbl_catalog._data = self._catalog_filtered
        self.tbl_catalog.setColumnCount(len(cols))
        self.tbl_catalog.setHorizontalHeaderLabels(pretty_cols(cols))
        self.tbl_catalog.setRowCount(len(self._catalog_filtered))
        for r, d in enumerate(self._catalog_filtered):
            row_values = []
            for c, col in enumerate(cols):
                val = d.get(col)

                if col == "nombre":
                    unidad_real = d.get("unidad_medida") or "pieza"
                    unidad_mostrar = "granel" if is_granel_product(d) else unidad_real
                    display = f"{val} ({unidad_mostrar})"
                elif col == "unidad_medida":
                    display = "granel" if is_granel_product(d) else val
                elif col == "stock":
                    display = format_stock_value(val, d.get("unidad_medida"))
                else:
                    display = format_table_cell_value(col, val, d)

                row_values.append(val)
                self.tbl_catalog.setItem(r, c, QTableWidgetItem("" if display is None else str(display)))
            apply_low_stock_alert(self.tbl_catalog, cols, r, row_values)
        self.tbl_catalog.resizeColumnsToContents()
        self.tbl_catalog.horizontalHeader().setStretchLastSection(True)

    def _selected_catalog(self):
        """Implementa la operación `_selected_catalog` dentro de la clase `SalesView`."""
        sel = self.tbl_catalog.selectionModel().selectedRows()
        if not sel:
            return None
        idx = sel[0].row()
        data = getattr(self.tbl_catalog, "_data", [])
        return data[idx] if 0 <= idx < len(data) else None

    def _sync_grams_to_qty(self):
        """Implementa la operación `_sync_grams_to_qty` dentro de la clase `SalesView`."""
        d = self._selected_catalog()
        if is_granel_product(d):
            self.qty.blockSignals(True)
            self.qty.setValue(max(1, int(self.grams.value())))
            self.qty.blockSignals(False)

    def _set_sales_grams(self, grams: int):
        """Implementa la operación `_set_sales_grams` dentro de la clase `SalesView`."""
        d = self._selected_catalog()
        value = max(1, int(grams))
        if is_granel_product(d):
            stock = max(0, safe_int((d or {}).get("stock", 0) or 0))
            if stock > 0:
                value = min(value, stock)
        self.grams.setValue(value)

    def _update_sales_available(self, prod: Optional[Dict[str, Any]] = None):
        """Implementa la operación `_update_sales_available` dentro de la clase `SalesView`."""
        if not hasattr(self, 'lbl_disponible'):
            return
        d = prod or self._selected_catalog()
        if is_granel_product(d):
            stock = max(0, safe_int((d or {}).get('stock', 0) or 0))
            self.lbl_disponible.setText(f"Disponible: {format_qty_value(stock, 'granel')}")
        else:
            self.lbl_disponible.setText("")

    def _set_sales_qty_mode(self, prod: Optional[Dict[str, Any]]):
        """Implementa la operación `_set_sales_qty_mode` dentro de la clase `SalesView`."""
        if is_granel_product(prod):
            stock = max(0, safe_int((prod or {}).get('stock', 0) or 0))
            self.lbl_qty_mode.setText("Gramos:")
            self.qty_stack.setCurrentIndex(1)
            self.grams.blockSignals(True)
            self.grams.setRange(1, max(1, stock if stock > 0 else 50000))
            sugerido = 250 if stock >= 250 else max(1, stock)
            self.grams.setValue(sugerido)
            self.grams.blockSignals(False)
            self._sync_grams_to_qty()
            self._update_sales_available(prod)
            return

        self.lbl_qty_mode.setText("Cantidad:")
        self.qty_stack.setCurrentIndex(0)
        self.grams.setRange(1, 50000)
        self.lbl_disponible.setText("")
        # Siempre resetear a 1 al cambiar a modo pieza,
        # para no heredar el número de gramos del producto anterior
        self.qty.blockSignals(True)
        self.qty.setValue(1)
        self.qty.blockSignals(False)

    def _sync_price_from_selected(self):
        """Implementa la operación `_sync_price_from_selected` dentro de la clase `SalesView`."""
        d = self._selected_catalog()
        if not d:
            _set_blank_numeric_input(self.price)
            self.lbl_price.setText("Precio fijo:")
            return
        if d.get("precio_venta") is not None:
            try:
                self.price.setValue(float(d["precio_venta"]))
                self.lbl_price.setText("Precio por kg (fijo):" if is_granel_product(d) else "Precio fijo:")
                self.lbl_price.setToolTip("Precio por kg" if is_granel_product(d) else "Precio fijo")
                self._set_sales_qty_mode(d)
                self._update_sales_available(d)
            except Exception:
                logger.exception("No se pudo sincronizar precio desde catálogo")

    def _cart_qty_for(self, pid: int) -> int:
        """Implementa la operación `_cart_qty_for` dentro de la clase `SalesView`."""
        return safe_int(self.cart[pid]["cantidad"]) if pid in self.cart else 0

    def _add_selected(self):
        """Agrega el producto seleccionado al carrito respetando inventario y reglas de captura."""
        d = self._selected_catalog()
        if not d:
            show_warn(self, "Selecciona un producto", "Primero selecciona un producto del catálogo para agregarlo.")
            return
        pid = int(d["id_producto"])
        name = str(d.get("nombre", ""))
        unidad = str(d.get("unidad_medida") or "pieza")
        stock = max(0, safe_int(d.get("stock", 0) or 0))
        qty_add = int(self.grams.value()) if is_granel_product(d) else int(self.qty.value())

        if stock <= 0:
            show_warn(self, "Sin stock", f"El producto '{name}' no tiene stock disponible.")
            return

        already = self._cart_qty_for(pid)
        wanted = already + qty_add
        if wanted > stock:
            disponible = max(stock - already, 0)
            if is_granel_product(d) and disponible > 0:
                self._set_sales_grams(disponible)
            unidad_txt = format_display_value("unidad_medida", "granel" if is_granel_product(d) else unidad)
            show_warn(
                self,
                "Cantidad insuficiente en inventario",
                f"No puedes vender más de la existencia disponible.\n\n"
                f"Producto: {name}\n"
                f"Unidad: {unidad_txt}\n"
                f"Disponible: {format_qty_value(stock, unidad)}\n"
                f"Ya en carrito: {format_qty_value(already, unidad)}\n"
                f"Intentas agregar: {format_qty_value(qty_add, unidad)}"
            )
            return
        price = float(self.price.value())
        if pid in self.cart:
            item = self.cart[pid]
            item["cantidad"] = wanted
            item["precio"] = price
        else:
            item = {"id_producto": pid, "nombre": name, "unidad_medida": unidad, "cantidad": qty_add, "precio": price}
            self.cart[pid] = item
        self._decorate_cart_item_with_promo(item)
        self._render_cart()
        self.search.clear()
        QTimer.singleShot(0, self._focus_scanner_input)

    def _selected_cart_pid(self):
        """Implementa la operación `_selected_cart_pid` dentro de la clase `SalesView`."""
        sel = self.tbl_cart.selectionModel().selectedRows()
        if not sel:
            return None
        r = sel[0].row()
        data = getattr(self.tbl_cart, "_data", [])
        return int(data[r]["id_producto"]) if 0 <= r < len(data) else None

    def _remove_cart(self):
        """Implementa la operación `_remove_cart` dentro de la clase `SalesView`."""
        pid = self._selected_cart_pid()
        if pid is not None:
            self.cart.pop(pid, None)
            self._render_cart()

    def _clear_cart(self):
        """Vacía por completo el carrito de venta previa confirmación del usuario."""
        if not self.cart:
            return
        if confirm_action(self, "vaciar el carrito", "Se quitarán todos los productos capturados."):
            self.cart = {}
            self._render_cart()
            self._update_cambio()

    def _edit_cart_qty(self, row, _column):
        """Permite editar la cantidad de un producto ya capturado dentro del carrito."""
        data = getattr(self.tbl_cart, "_data", [])
        if not (0 <= row < len(data)):
            return
        try:
            pid = int(data[row]["id_producto"])
        except Exception:
            return
        item = self.cart.get(pid)
        if not item:
            return
        unidad = str(item.get("unidad_medida") or "pieza")
        actual = safe_int(item.get("cantidad"), 0)
        if is_granel_unit(unidad):
            titulo = "Editar gramos"
            etiqueta = f"Nueva cantidad para {item.get('nombre', 'producto')} (gramos):"
            minimo = 1
            maximo = 50000
            paso = 50
        else:
            titulo = "Editar cantidad"
            etiqueta = f"Nueva cantidad para {item.get('nombre', 'producto')}:"
            minimo = 0
            maximo = 100000
            paso = 1
        nuevo, ok = QInputDialog.getInt(self, titulo, etiqueta, actual, minimo, maximo, paso)
        if not ok:
            return
        if nuevo <= 0:
            quitar = confirm_action(
                self,
                "quitar el producto del carrito",
                f"Producto: {item.get('nombre', 'producto')}",
            )
            if quitar:
                self.cart.pop(pid, None)
                self._render_cart()
                self._update_cambio()
            return
        item["cantidad"] = nuevo
        self._decorate_cart_item_with_promo(item)
        self._render_cart()
        self._update_cambio()

    def _render_cart(self):
        """Redibuja la tabla del carrito con cantidades, importes y promociones aplicadas."""
        cols = ["Producto", "Unidad", "Cantidad", "Precio", "Promo", "Valor promo", "Ahorro", "Importe"]
        data = []
        total = 0.0
        for pid, it in self.cart.items():
            unidad = it.get("unidad_medida", "pieza")
            self._decorate_cart_item_with_promo(it)
            subtotal = calc_line_amount(it["cantidad"], unidad, it["precio"])
            descuento = safe_float(it.get("descuento_aplicado", 0.0))
            imp = max(0.0, subtotal - descuento)
            total += imp

            cantidad_txt = format_qty_value(it["cantidad"], unidad)
            promo_nombre = str(it.get("promo_nombre") or "")
            promo_tipo = str(it.get("promo_tipo") or "").strip().upper()
            promo_valor = safe_float(it.get("promo_valor"), 0.0)
            if promo_nombre:
                if promo_tipo == "PORCENTAJE":
                    valor_promo_txt = f"{format_compact_numeric(promo_valor)}%"
                elif promo_tipo == "FIJO":
                    valor_promo_txt = f"${format_compact_numeric(promo_valor)}"
                else:
                    valor_promo_txt = ""
            else:
                valor_promo_txt = ""

            data.append({
                "id_producto": pid,
                "Producto": it["nombre"],
                "Unidad": "granel" if is_granel_unit(unidad) else unidad,
                "Cantidad": cantidad_txt,
                "Precio": format_compact_numeric(it['precio']),
                "Promo": promo_nombre,
                "Valor promo": valor_promo_txt,
                "Ahorro": format_compact_numeric(descuento),
                "Importe": format_compact_numeric(imp),
            })
        self.tbl_cart._data = data
        self.tbl_cart.setColumnCount(len(cols))
        self.tbl_cart.setHorizontalHeaderLabels(cols)
        self.tbl_cart.setRowCount(len(data))
        for r, d in enumerate(data):
            for c, col in enumerate(cols):
                self.tbl_cart.setItem(r, c, QTableWidgetItem(str(d.get(col, ""))))
        self.tbl_cart.resizeColumnsToContents()
        self.tbl_cart.horizontalHeader().setStretchLastSection(True)
        self.lbl_total.setText(f"Total: ${total:.2f}")
        self._update_cambio()

    def refresh_history(self):
        """Implementa la operación `refresh_history` dentro de la clase `SalesView`."""
        try:
            fecha_ini = self.date_from.date().toString("yyyy-MM-dd")
            fecha_fin = self.date_to.date().toString("yyyy-MM-dd")
            cols, rows = fetch_sales_history(fecha_ini, fecha_fin)
            self.tbl_hist._data = [{cols[i]: row[i] for i in range(len(cols))} for row in rows]
            self.tbl_hist.setColumnCount(len(cols))
            self.tbl_hist.setHorizontalHeaderLabels(pretty_cols(cols))
            self.tbl_hist.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.tbl_hist.setItem(r, c, QTableWidgetItem(shown))
            self.tbl_hist.resizeColumnsToContents()
            self.tbl_hist.horizontalHeader().setStretchLastSection(True)
        except Exception as e:
            logger.exception("Error al cargar historial de ventas")
            show_error(self, "Error ❌", str(e))

    def _show_sale_detail_popup(self, *_):
        """Implementa la operación `_show_sale_detail_popup` dentro de la clase `SalesView`."""
        id_venta = selected_row_id(self.tbl_hist, "_id_venta_real")
        if id_venta is None:
            show_warn(self, "Selecciona una venta", "Selecciona una fila del historial de ventas.")
            return
        try:
            open_sale_ticket_dialog(self, int(id_venta), self.nombre_cajero, title=f"Ticket de venta #{id_venta}")
        except Exception as e:
            logger.exception("No se pudo mostrar detalle de venta")
            show_error(self, "Error ❌", str(e))

    def _save_sale(self):
        """Valida el carrito, prepara el pago, guarda la venta en base de datos y emite el ticket."""
        if not self.cart:
            show_warn(self, "Carrito vacío", "Agrega productos a la venta.")
            return

        # Validar pago en efectivo suficiente
        metodo = str(self.cmb_pago.currentData())
        if metodo == "EFECTIVO":
            total = self._current_total()
            pago = safe_float(self.spin_pago.text()) or 0.0
            if pago < total - 0.001:
                show_warn(
                    self,
                    "Pago insuficiente 💵",
                    f"El pago recibido (${pago:.2f}) es menor al total (${total:.2f}).\n"
                    f"Faltan: ${total - pago:.2f}"
                )
                return

        for pid, it in self.cart.items():
            row = db_fetchone("SELECT stock FROM dbo.producto WHERE id_producto=?;", (int(pid),))
            stock_db = safe_int(row[0]) if row else 0
            if int(round(float(it["cantidad"]))) > stock_db:
                show_warn(self, "Cantidad insuficiente en inventario", f"No puedes vender más de la existencia disponible.\n\nProducto: {it['nombre']}\nStock: {stock_db}\nIntentas vender: {it['cantidad']}")
                return
        id_cliente = self.cmb_cliente.currentData()
        if id_cliente is None:
            row_cliente = db_fetchone("SELECT TOP 1 id_cliente FROM dbo.cliente WHERE nombre IN ('Público general','Publico general') AND ISNULL(eliminado,0)=0 ORDER BY id_cliente;")
            id_cliente = int(row_cliente[0]) if row_cliente else None
        if id_cliente is None:
            show_warn(self, "Cliente faltante", "No hay un cliente disponible para registrar la venta. Revisa que exista 'Público general'.")
            return

        metodo = str(self.cmb_pago.currentData())
        detalle = []
        for pid, it in self.cart.items():
            self._decorate_cart_item_with_promo(it)
            detalle.append({
                "id_producto": int(pid),
                "cantidad": int(round(float(it["cantidad"]))),
                "precio": ui_price_to_db(it["precio"], it.get("unidad_medida")),
                "id_promocion": safe_int(it.get("id_promocion")) or None,
                "descuento_aplicado": round(safe_float(it.get("descuento_aplicado", 0.0)), 2)
            })
        detalle_json = json.dumps(detalle, ensure_ascii=False)
        fecha_cdmx = get_cdmx_now_naive()
        try:
            row = db_exec_sp_return_one("EXEC dbo.sp_crear_venta_json @id_empleado=?, @id_cliente=?, @metodo_pago=?, @detalle_json=?, @fecha=?;", (int(self.id_empleado or 0), id_cliente, metodo, detalle_json, fecha_cdmx))
        except Exception as e:
            logger.exception("Error al guardar venta")
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))
            return
        id_venta = row[0] if row else None
        logger.info("Venta creada ID=%s", id_venta)
        total_venta_final = self._current_total()
        pago_recibido_final = (safe_float(self.spin_pago.text()) or 0.0) if metodo == "EFECTIVO" else total_venta_final
        cambio_final = max(0.0, pago_recibido_final - total_venta_final) if metodo == "EFECTIVO" else 0.0
        if id_venta is not None:
            try:
                db_execute(
                    "UPDATE dbo.venta SET pago_recibido=?, cambio=?, actualizado_en=SYSDATETIME() WHERE id_venta=?;",
                    (round(float(pago_recibido_final), 2), round(float(cambio_final), 2), int(id_venta))
                )
            except Exception:
                logger.exception("No se pudo guardar pago_recibido/cambio en la venta %s", id_venta)
        self.cart = {}
        self._render_cart()
        self.refresh_all()
        self._reset_capture_after_save()
        if self.status:
            self.status.info(f"Venta creada: ID Venta = {id_venta}")
        if id_venta is not None:
            try:
                printed = print_sale_ticket_direct(self, int(id_venta), self.nombre_cajero)
                if not printed:
                    raise RuntimeError("La impresora de ticket no confirmo la impresion.")
                if metodo == "EFECTIVO":
                    QMessageBox.information(
                        self,
                        "💵 Cambio al cliente",
                        f"Cambio a entregar:\n\n  ${cambio_final:.2f}",
                        QMessageBox.Ok,
                    )
            except Exception as exc:
                logger.exception("No se pudo imprimir ticket de venta")
                show_warn(
                    self,
                    "Ticket no impreso",
                    "La venta se guardo, pero no se pudo mandar el ticket a la impresora termica.\n\n"
                    f"{exc}\n\nSe abrira el ticket para que puedas reintentar la impresion."
                )
                try:
                    open_sale_ticket_dialog(self, int(id_venta), self.nombre_cajero, title=f"Ticket de venta #{id_venta}")
                except Exception:
                    logger.exception("No se pudo abrir ticket despues de error de impresion")


# =====================================================================================
# VISTA DE CONSULTA EMPLEADO
# =====================================================================================
class EmployeeConsultView(QWidget):
    """Vista de consulta de empleados con exportación y filtros."""
    def __init__(self, parent=None, status: Optional[StatusBarLite] = None, defer_load: bool = False):
        """Inicializa la clase `EmployeeConsultView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.status = status
        self._loaded = False
        self._worker_consult = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self.refresh)

        root = QVBoxLayout()
        title = QLabel("Consulta de empleados")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        top = QHBoxLayout()
        top.addWidget(QLabel("Buscar:"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("nombre / usuario / rol")
        self.search.textChanged.connect(self.schedule_refresh)
        top.addWidget(self.search, 4)
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        top.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        top.addWidget(self.btn_export)
        root.addLayout(top)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self.setLayout(root)
        if not defer_load:
            self.refresh()

    def schedule_refresh(self, *_):
        """Agrupa busquedas rapidas para no bloquear la UI por cada tecla."""
        self._refresh_timer.start()

    def refresh(self):
        """Recarga la información visible de `EmployeeConsultView`."""
        self._loaded = True
        q = (self.search.text() or "").strip()
        like = f"%{q}%"
        sql = """
            SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca, precio_venta, stock, activo
            FROM dbo.producto
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 AND (? = '' OR nombre LIKE ? OR marca LIKE ? OR codigo_barras LIKE ?)
            ORDER BY nombre;
        """
        worker = DataWorker(db_fetchall, sql, (q, like, like, like))
        start_coalesced_worker(
            self,
            "_worker_consult",
            worker,
            self._apply_consult_data,
            lambda e: show_error(self, "Error ❌", e),
        )

    def _apply_consult_data(self, result):
        """Rellena la consulta en tabla sin repintar por cada celda."""
        cols, rows = result
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.table.setItem(r, c, QTableWidgetItem(shown))
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)

        if self.status:
            self.status.info("Consulta actualizada.")

    def export_excel(self):
        """Exporta la información actual de `EmployeeConsultView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "consulta_productos", [("Consulta productos", headers, rows, False)])



# =====================================================================================
# PANEL PRINCIPAL / REPORTES / CORTE DE CAJA
# =====================================================================================
# =====================================================================================
# DASHBOARD, REPORTES Y ANALÍTICA
# =====================================================================================
class SimpleBarChart(QWidget):
    """Widget de gráfica de barras simple dibujado manualmente con QPainter."""
    def __init__(self, title: str = '', money: bool = False, parent=None):
        """Inicializa la clase `SimpleBarChart`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.title = title
        self.money = money
        self.series: List[Tuple[str, float]] = []
        self.setMinimumHeight(220)
        self.setStyleSheet(f"background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; border-radius:12px;")

    def set_series(self, title: str, series: List[Tuple[str, float]], money: bool = False):
        """Implementa la operación `set_series` dentro de la clase `SimpleBarChart`."""
        self.title = title
        self.series = list(series or [])
        self.money = money
        self.update()

    def paintEvent(self, event):
        """Dibuja la gráfica de barras con ejes, cuadrícula y etiquetas inteligentes."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        # Fondo con borde redondeado
        outer = self.rect().adjusted(4, 4, -4, -4)
        painter.setPen(QPen(QColor(DARK_BORDER)))
        painter.setBrush(QBrush(QColor(DARK_FIELD)))
        painter.drawRoundedRect(outer, 12, 12)

        # Título
        font_title = painter.font()
        font_title.setBold(True)
        font_title.setPointSize(10)
        painter.setFont(font_title)
        painter.setPen(QColor(DARK_TEXT))
        painter.drawText(outer.adjusted(14, 8, -14, -outer.height() + 32),
                         Qt.AlignLeft | Qt.AlignVCenter, self.title)

        if not self.series:
            font_no = painter.font()
            font_no.setBold(False)
            font_no.setPointSize(10)
            painter.setFont(font_no)
            painter.setPen(QColor(DARK_TEXT))
            painter.drawText(outer.adjusted(0, 36, 0, 0), Qt.AlignCenter,
                             "Sin datos para el periodo seleccionado")
            return

        # Área de dibujo: margen izq para eje Y, margen inf para etiquetas X
        MARGIN_LEFT  = 68
        MARGIN_RIGHT = 16
        MARGIN_TOP   = 44
        MARGIN_BOTTOM= 38
        ca_x = outer.left()   + MARGIN_LEFT
        ca_y = outer.top()    + MARGIN_TOP
        ca_w = outer.width()  - MARGIN_LEFT - MARGIN_RIGHT
        ca_h = outer.height() - MARGIN_TOP  - MARGIN_BOTTOM
        base_y = ca_y + ca_h

        max_val = max((float(v) for _, v in self.series), default=1.0)
        max_val = max(max_val, 1.0)

        # ── Cuadrícula horizontal + eje Y ──────────────────────────────────────
        grid_steps = [0.25, 0.5, 0.75, 1.0]
        font_small = painter.font()
        font_small.setBold(False)
        font_small.setPointSize(8)
        painter.setFont(font_small)

        for frac in grid_steps:
            gy = int(base_y - frac * ca_h)
            # Línea de cuadrícula
            pen_grid = QPen(QColor("#e0e0e0"))
            pen_grid.setStyle(Qt.DashLine)
            painter.setPen(pen_grid)
            painter.drawLine(ca_x, gy, ca_x + ca_w, gy)
            # Etiqueta del eje Y
            y_val = max_val * frac
            if self.money:
                if y_val >= 1_000:
                    y_lbl = f"${y_val/1000:.1f}k"
                else:
                    y_lbl = f"${y_val:.0f}"
            else:
                y_lbl = f"{y_val:,.0f}"
            painter.setPen(QColor(DARK_TEXT))
            painter.drawText(outer.left(), gy - 9, MARGIN_LEFT - 6, 18,
                             Qt.AlignRight | Qt.AlignVCenter, y_lbl)

        # Eje base
        painter.setPen(QPen(QColor(DARK_BORDER), 1))
        painter.drawLine(ca_x, base_y, ca_x + ca_w, base_y)
        # Eje vertical izquierdo
        painter.drawLine(ca_x, ca_y, ca_x, base_y)

        # ── Barras ──────────────────────────────────────────────────────────────
        count  = len(self.series)
        gap    = max(2, min(8, int(ca_w / count / 5)))
        bw     = max(6, int((ca_w - gap * (count + 1)) / count))
        # Si las barras son muy estrechas, reducir gap
        if bw < 6:
            gap = 2
            bw  = max(4, int((ca_w - gap * (count + 1)) / count))

        show_labels = bw >= 22           # Mostrar etiquetas X sólo si hay espacio
        show_vals   = bw >= 26           # Mostrar valor encima de la barra
        # Si hay muchas barras, mostrar sólo cada N etiquetas
        label_step  = max(1, count // 12) if not show_labels else 1

        BAR_COLOR      = QColor("#1a73e8")
        BAR_COLOR_DARK = QColor("#1558b0")

        for i, (label, value) in enumerate(self.series):
            fval   = float(value)
            x_bar  = ca_x + gap + i * (bw + gap)
            height = int((fval / max_val) * ca_h) if max_val > 0 else 0
            height = max(height, 3)
            y_bar  = base_y - height

            # Barra con gradiente visual (más oscuro abajo)
            radius = min(5, bw // 3)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(BAR_COLOR))
            painter.drawRoundedRect(x_bar, y_bar, bw, height, radius, radius)
            # Franja inferior más oscura para profundidad
            stripe_h = min(height // 3, 12)
            if stripe_h > 0:
                painter.setBrush(QBrush(BAR_COLOR_DARK))
                painter.drawRect(x_bar, base_y - stripe_h, bw, stripe_h)
                # Repasar esquinas superiores con color normal para no romper bordes
                painter.setBrush(QBrush(BAR_COLOR))
                painter.drawRect(x_bar, base_y - stripe_h, bw, radius)

            # Valor encima de la barra
            if show_vals and height > 14:
                if self.money:
                    v_lbl = f"${fval:,.0f}" if fval < 1_000 else f"${fval/1000:.1f}k"
                else:
                    v_lbl = f"{fval:,.0f}"
                painter.setPen(QColor(DARK_TEXT))
                painter.setFont(font_small)
                painter.drawText(x_bar - 4, y_bar - 18, bw + 8, 16,
                                 Qt.AlignCenter, v_lbl)

            # Etiqueta eje X
            painter.setPen(QColor(DARK_TEXT))
            painter.setFont(font_small)
            if i % label_step == 0:
                lbl_txt = str(label)[:10]
                painter.drawText(x_bar - 2, base_y + 4, bw + 4, 30,
                                 Qt.AlignHCenter | Qt.AlignTop, lbl_txt)



class DashboardMetricCard(QFrame):
    """Tarjeta visual de indicador para el dashboard principal."""
    def __init__(self, icon: str, parent=None):
        """Inicializa la clase `DashboardMetricCard`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self._click_handler = None
        self._bg = DARK_FIELD
        self._border = DARK_BORDER
        self.setObjectName("dashboardMetricCard")
        self.setCursor(Qt.ArrowCursor)
        self.setMinimumHeight(150)
        self.setMinimumWidth(160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(6)

        self.lbl_icon = QLabel(icon)
        self.lbl_icon.setAlignment(Qt.AlignCenter)
        self.lbl_icon.setStyleSheet("font-size:30px; background:transparent; border:none;")

        self.lbl_value = QLabel("0")
        self.lbl_value.setAlignment(Qt.AlignCenter)
        self.lbl_value.setStyleSheet(f"font-size:28px; font-weight:800; color:{DARK_TEXT}; background:transparent; border:none;")

        self.lbl_subtext = QLabel("")
        self.lbl_subtext.setAlignment(Qt.AlignCenter)
        self.lbl_subtext.setWordWrap(True)
        self.lbl_subtext.setStyleSheet(f"font-size:12px; color:{DARK_TEXT}; background:transparent; border:none;")

        lay.addWidget(self.lbl_icon)
        lay.addWidget(self.lbl_value)
        lay.addWidget(self.lbl_subtext)
        self._apply_style()

    def _apply_style(self):
        """Implementa la operación `_apply_style` dentro de la clase `DashboardMetricCard`."""
        self.setStyleSheet(
            f"QFrame#dashboardMetricCard {{"
            f"background:{self._bg};"
            f"border:1px solid {self._border};"
            f"border-radius:16px;"
            f"}}"
        )

    def set_click_handler(self, handler):
        """Implementa la operación `set_click_handler` dentro de la clase `DashboardMetricCard`."""
        self._click_handler = handler
        self.setCursor(Qt.PointingHandCursor if callable(handler) else Qt.ArrowCursor)

    def set_content(self, value_text: str, subtext: str, bg: Optional[str] = None, border: Optional[str] = None):
        """Actualiza el contenido visual mostrado por `DashboardMetricCard`."""
        self.lbl_value.setText(value_text)
        self.lbl_subtext.setText(subtext)
        self._bg = bg or DARK_FIELD
        self._border = border or DARK_BORDER
        self._apply_style()

    def mousePressEvent(self, event):
        """Atiende la interacción de clic del usuario sobre `DashboardMetricCard`."""
        if event.button() == Qt.LeftButton and callable(self._click_handler):
            self._click_handler()
        super().mousePressEvent(event)


class ReportSummaryCard(QFrame):
    """Tarjeta visual para mostrar métricas resumidas dentro de reportes."""
    def __init__(self, title: str, parent=None):
        """Inicializa la clase `ReportSummaryCard`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.setObjectName("reportSummaryCard")
        self._bg = DARK_FIELD
        self._border = DARK_BORDER

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(8)

        self.lbl_title = QLabel(title)
        self.lbl_title.setWordWrap(True)
        self.lbl_title.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.lbl_title.setStyleSheet(f"font-size:12px; font-weight:700; color:{DARK_TEXT}; background:transparent; border:none;")

        self.lbl_value = QLabel("$0.00")
        self.lbl_value.setWordWrap(True)
        self.lbl_value.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.lbl_value.setStyleSheet(f"font-size:24px; font-weight:800; color:{DARK_TEXT}; background:transparent; border:none;")

        self.lbl_footer = QLabel("")
        self.lbl_footer.setWordWrap(True)
        self.lbl_footer.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.lbl_footer.setStyleSheet(f"font-size:11px; color:{DARK_TEXT}; background:transparent; border:none;")

        lay.addWidget(self.lbl_title)
        lay.addWidget(self.lbl_value)
        lay.addWidget(self.lbl_footer)
        lay.addStretch()
        self._apply_style()

    def _apply_style(self):
        """Implementa la operación `_apply_style` dentro de la clase `ReportSummaryCard`."""
        self.setStyleSheet(
            f"QFrame#reportSummaryCard {{"
            f"background:{self._bg};"
            f"border:1px solid {self._border};"
            f"border-radius:14px;"
            f"}}"
        )

    def set_content(self, title: str, value_text: str, footer_text: str = "", bg: Optional[str] = None, border: Optional[str] = None):
        """Actualiza el contenido visual mostrado por `ReportSummaryCard`."""
        self.lbl_title.setText(title)
        self.lbl_value.setText(value_text)
        self.lbl_footer.setText(footer_text)
        self._bg = bg or DARK_FIELD
        self._border = border or DARK_BORDER
        self._apply_style()


class DashboardView(QWidget):
    """Panel ejecutivo con métricas, tablas y gráficas rápidas del día."""

    def __init__(self, parent=None, status: Optional[StatusBarLite] = None, goto_inventory_low=None, goto_inventory_out=None, goto_sales_today=None, defer_load: bool = False):
        """Inicializa la clase `DashboardView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.status = status
        self.goto_inventory_low = goto_inventory_low
        self.goto_inventory_out = goto_inventory_out
        self.goto_sales_today = goto_sales_today
        self._loaded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        title = QLabel("📊 Mini Super Doña Delfi Y Don Martin")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(title)

        cards = QGridLayout()
        cards.setHorizontalSpacing(12)
        cards.setVerticalSpacing(12)

        self.card_total = DashboardMetricCard("💰")
        self.card_sales = DashboardMetricCard("🧾")
        self.card_low = DashboardMetricCard("⚠️")
        self.card_out = DashboardMetricCard("🚫")
        self.card_total.set_click_handler(self._go_sales_today)
        self.card_sales.set_click_handler(self._go_sales_today)
        self.card_low.set_click_handler(self._go_low_stock)
        self.card_out.set_click_handler(self._go_out_stock)

        cards.addWidget(self.card_total, 0, 0)
        cards.addWidget(self.card_sales, 0, 1)
        cards.addWidget(self.card_low, 0, 2)
        cards.addWidget(self.card_out, 0, 3)
        root.addLayout(cards)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_update = QPushButton("Actualizar")
        self.btn_update.setObjectName("mainButton")
        self.btn_update.clicked.connect(self.refresh)
        btn_row.addWidget(self.btn_update)
        root.addLayout(btn_row)

        self.chart_week = SimpleBarChart("📅 Ventas de los últimos 7 días", money=True)
        root.addWidget(self.chart_week)

        tables_row = QHBoxLayout()
        tables_row.setSpacing(12)

        _box_style = (
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 6px; padding-top: 6px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }"
        )

        box_pay = QGroupBox("💳 Top métodos de pago")
        box_pay.setStyleSheet(_box_style)
        lay_pay = QVBoxLayout(box_pay)
        lay_pay.setContentsMargins(6, 10, 6, 6)
        self.tbl_pay = QTableWidget()
        enhance_table_visuals(self.tbl_pay)
        self.tbl_pay.setAlternatingRowColors(True)
        self.tbl_pay.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_pay.verticalHeader().setVisible(False)
        self.tbl_pay.setSelectionMode(QAbstractItemView.NoSelection)
        self.tbl_pay.setFocusPolicy(Qt.NoFocus)
        self.tbl_pay.setMinimumHeight(200)
        lay_pay.addWidget(self.tbl_pay)
        tables_row.addWidget(box_pay, 3)

        box_top = QGroupBox("🏅 Productos más vendidos hoy")
        box_top.setStyleSheet(_box_style)
        lay_top = QVBoxLayout(box_top)
        lay_top.setContentsMargins(6, 10, 6, 6)
        self.tbl_top = QTableWidget()
        enhance_table_visuals(self.tbl_top)
        self.tbl_top.setAlternatingRowColors(True)
        self.tbl_top.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_top.verticalHeader().setVisible(False)
        self.tbl_top.setSelectionMode(QAbstractItemView.NoSelection)
        self.tbl_top.setFocusPolicy(Qt.NoFocus)
        self.tbl_top.setMinimumHeight(200)
        lay_top.addWidget(self.tbl_top)
        tables_row.addWidget(box_top, 3)

        box_last = QGroupBox("🕐 Últimas 5 ventas del día")
        box_last.setStyleSheet(_box_style)
        lay_last = QVBoxLayout(box_last)
        lay_last.setContentsMargins(6, 10, 6, 6)
        self.tbl_last = QTableWidget()
        enhance_table_visuals(self.tbl_last)
        self.tbl_last.setAlternatingRowColors(True)
        self.tbl_last.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_last.verticalHeader().setVisible(False)
        self.tbl_last.setSelectionMode(QAbstractItemView.NoSelection)
        self.tbl_last.setFocusPolicy(Qt.NoFocus)
        self.tbl_last.setMinimumHeight(200)
        lay_last.addWidget(self.tbl_last)
        tables_row.addWidget(box_last, 4)

        root.addLayout(tables_row)

        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(5 * 60 * 1000)
        self._auto_timer.timeout.connect(self.refresh)
        self._auto_timer.start()

        if not defer_load:
            self.refresh()



    def _populate_dashboard_table(self, table: QTableWidget, cols: List[str], rows: List[Tuple[Any, ...]]):
        """Rellena la tabla del dashboard sin provocar saltos visuales al actualizar."""
        # Congela la UI y guarda posición del scroll para que no salte
        table.setUpdatesEnabled(False)
        v_pos = table.verticalScrollBar().value()
        h_pos = table.horizontalScrollBar().value()
        table.setSortingEnabled(False)

        table.setColumnCount(len(cols))
        table.setHorizontalHeaderLabels(pretty_cols(cols))
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            row_map = {cols[i]: row[i] for i in range(len(cols))}
            for c, val in enumerate(row):
                shown = format_table_cell_value(cols[c], val, row_map)
                item = QTableWidgetItem(shown)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                table.setItem(r, c, item)

        # Ajustar columnas solo la primera vez (cuando aún no tienen ancho)
        header = table.horizontalHeader()
        if header.sectionSize(0) <= header.defaultSectionSize():
            table.resizeColumnsToContents()
        header.setStretchLastSection(True)

        # Restaurar posición y reactivar dibujo
        table.verticalScrollBar().setValue(v_pos)
        table.horizontalScrollBar().setValue(h_pos)
        table.setUpdatesEnabled(True)

    def _go_low_stock(self):
        """Implementa la operación `_go_low_stock` dentro de la clase `DashboardView`."""
        if callable(self.goto_inventory_low):
            self.goto_inventory_low()

    def _go_out_stock(self):
        if callable(self.goto_inventory_out):
            self.goto_inventory_out()

    def _go_sales_today(self):
        if callable(self.goto_sales_today):
            self.goto_sales_today()

    def refresh(self):
        """Recarga métricas, tablas y gráficas del dashboard en un hilo secundario."""
        self._loaded = True
        if self.status:
            self.status.info("Cargando dashboard…")
        worker = DataWorker(fetch_dashboard_metrics)
        start_coalesced_worker(
            self,
            "_worker_dash",
            worker,
            self._apply_dashboard_data,
            lambda e: (
                logger.error("Error al cargar dashboard: %s", e),
                show_error(self, "Error ❌", e)
            ),
        )

    def _apply_dashboard_data(self, data):
        """Actualiza los widgets del dashboard con los datos recibidos del worker."""
        try:
            pct       = safe_float(data.get('comparativa_pct', 0.0))
            low_stock = safe_int(data.get('stock_bajo', 0))
            out_stock = safe_int(data.get('agotados', 0))

            self.card_total.set_content(
                f"${safe_float(data.get('total_hoy', 0.0)):,.2f}",
                f"Total vendido hoy · vs ayer {pct:+.2f}%"
            )
            self.card_sales.set_content(
                str(safe_int(data.get('ventas_hoy', 0))),
                "Ventas registradas hoy"
            )
            self.card_low.set_content(
                str(low_stock),
                "Productos con stock bajo",
                bg="#fff4ce" if low_stock > 0 else DARK_FIELD,
                border="#d6b656" if low_stock > 0 else DARK_BORDER
            )
            self.card_out.set_content(
                str(out_stock),
                "Productos agotados",
                bg="#fde7e9" if out_stock > 0 else DARK_FIELD,
                border="#d13438" if out_stock > 0 else DARK_BORDER
            )

            self.chart_week.set_series("📅 Ventas de los últimos 7 días", data.get('chart_week', []), money=True)
            self._populate_dashboard_table(self.tbl_pay,  data.get('pay_cols', []), data.get('pay_rows', []))
            self._populate_dashboard_table(self.tbl_top,  data.get('top_cols', []), data.get('top_rows', []))
            self._populate_dashboard_table(self.tbl_last, data.get('ult_cols', []), data.get('ult_rows', []))

            if self.status:
                self.status.info("Panel principal actualizado.")
        except Exception as e:
            logger.exception("Error al aplicar datos del dashboard")
            show_error(self, "Error ❌", str(e))



class SalesVsPurchasesChart(QWidget):
    """Widget visual que compara ventas vs compras del periodo con barras horizontales."""

    def __init__(self, parent=None):
        """Inicializa el widget con valores en cero."""
        super().__init__(parent)
        self._ventas   = 0.0
        self._compras  = 0.0
        self._utilidad = 0.0
        self._label    = ""
        self.setMinimumHeight(175)
        self.setStyleSheet(
            f"background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; border-radius:12px;"
        )

    def set_values(self, ventas: float, compras: float, utilidad: float, label: str = ""):
        """Actualiza los valores y redibuja el widget."""
        self._ventas   = max(ventas,  0.0)
        self._compras  = max(compras, 0.0)
        self._utilidad = utilidad
        self._label    = label
        self.update()

    def paintEvent(self, event):
        """Dibuja las dos barras horizontales con etiquetas y el resultado de utilidad."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        outer = self.rect().adjusted(4, 4, -4, -4)
        p.setPen(QPen(QColor(DARK_BORDER)))
        p.setBrush(QBrush(QColor(DARK_FIELD)))
        p.drawRoundedRect(outer, 12, 12)

        # Título del periodo
        font_t = p.font(); font_t.setBold(True); font_t.setPointSize(10)
        p.setFont(font_t); p.setPen(QColor(DARK_TEXT))
        title_txt = f"💰 Ventas vs 🛒 Compras  —  {self._label}" if self._label else "💰 Ventas vs 🛒 Compras"
        p.drawText(outer.adjusted(14, 10, -14, -outer.height() + 36),
                   Qt.AlignLeft | Qt.AlignVCenter, title_txt)

        # Sin datos
        if self._ventas == 0 and self._compras == 0:
            font_nd = p.font(); font_nd.setBold(False); font_nd.setPointSize(10)
            p.setFont(font_nd); p.setPen(QColor(DARK_TEXT))
            p.drawText(outer.adjusted(0, 36, 0, 0), Qt.AlignCenter,
                       "Sin datos para el periodo seleccionado")
            return

        # Geometría
        BAR_H    = 32
        LEFT_LBL = 90    # ancho reservado para la etiqueta izquierda
        RIGHT_W  = 120   # ancho reservado para el valor monetario derecho
        SPACING  = 20
        ca_x  = outer.left()  + LEFT_LBL + 10
        ca_w  = outer.width() - LEFT_LBL - RIGHT_W - 24
        row1_y = outer.top()  + 46
        row2_y = row1_y + BAR_H + SPACING

        max_val = max(self._ventas, self._compras, 1.0)

        font_lbl = p.font(); font_lbl.setBold(True); font_lbl.setPointSize(9)
        font_val = p.font(); font_val.setBold(True); font_val.setPointSize(9)
        font_mono= p.font(); font_mono.setBold(False); font_mono.setPointSize(9)

        rows = [
            ("Ventas",   self._ventas,  QColor("#1a73e8"), QColor("#e8f0fe")),
            ("Compras",  self._compras, QColor("#ea4335"), QColor("#fce8e6")),
        ]

        for idx, (lbl, val, color_bar, color_bg) in enumerate(rows):
            row_y = row1_y if idx == 0 else row2_y

            # Etiqueta izquierda
            p.setFont(font_lbl); p.setPen(QColor(DARK_TEXT))
            p.drawText(outer.left() + 10, row_y, LEFT_LBL - 4, BAR_H,
                       Qt.AlignRight | Qt.AlignVCenter, lbl)

            # Fondo de pista
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(color_bg))
            p.drawRoundedRect(ca_x, row_y, ca_w, BAR_H, BAR_H // 2, BAR_H // 2)

            # Barra rellena
            fill_w = max(int((val / max_val) * ca_w), 8 if val > 0 else 0)
            if fill_w > 0:
                p.setBrush(QBrush(color_bar))
                p.drawRoundedRect(ca_x, row_y, fill_w, BAR_H, BAR_H // 2, BAR_H // 2)

            # Valor a la derecha
            val_txt = f"${val:,.2f}"
            p.setFont(font_val); p.setPen(color_bar)
            p.drawText(ca_x + ca_w + 8, row_y,
                       RIGHT_W - 10, BAR_H,
                       Qt.AlignLeft | Qt.AlignVCenter, val_txt)

        # Línea separadora y resultado utilidad
        sep_y = row2_y + BAR_H + 6
        p.setPen(QPen(QColor(DARK_BORDER)))
        p.drawLine(outer.left() + 10, sep_y, outer.right() - 10, sep_y)

        util_color = QColor("#34a853") if self._utilidad >= 0 else QColor("#ea4335")
        icon = "✅" if self._utilidad >= 0 else "⚠️"
        util_txt = (
            f"{icon}  Utilidad estimada del periodo:  "
            f"${self._utilidad:,.2f}"
        )
        font_u = p.font(); font_u.setBold(True); font_u.setPointSize(10)
        p.setFont(font_u); p.setPen(util_color)
        p.drawText(outer.adjusted(14, sep_y - outer.top() + 4, -14, -4),
                   Qt.AlignLeft | Qt.AlignVCenter, util_txt)

class ReportsView(QWidget):
    """Vista de reportes por periodo con resumen, tablas analíticas y exportaciones."""
    def __init__(self, parent=None, status: Optional[StatusBarLite] = None, defer_load: bool = False):
        """Inicializa la clase `ReportsView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.status = status
        self.current_data = None
        self._loaded = False

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(16)

        title = QLabel("📊 Reportes")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        top = QHBoxLayout()
        top.addWidget(QLabel("Periodo:"))
        self.cmb_period = SearchableComboBox()
        self.cmb_period.addItem("Hoy", "HOY")
        self.cmb_period.addItem("Esta semana", "SEMANA")
        self.cmb_period.addItem("Quincena actual", "QUINCENA")
        self.cmb_period.addItem("Este mes", "MES")
        self.cmb_period.addItem("Mes anterior", "MES_ANTERIOR")
        self.cmb_period.addItem("Rango personalizado", "CUSTOM")
        self.cmb_period.currentIndexChanged.connect(self._toggle_custom)
        top.addWidget(self.cmb_period)
        top.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDate(QDate.currentDate().addDays(-7))
        top.addWidget(self.date_from)
        top.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDate(QDate.currentDate())
        top.addWidget(self.date_to)
        self.btn_run = QPushButton("Generar")
        self.btn_run.setObjectName("mainButton")
        self.btn_run.clicked.connect(self.refresh)
        top.addWidget(self.btn_run)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        top.addWidget(self.btn_export)
        self.btn_pdf = QPushButton("Exportar PDF")
        self.btn_pdf.clicked.connect(self.export_pdf)
        top.addWidget(self.btn_pdf)
        top.addStretch()
        root.addLayout(top)

        self.sales_vs_purchases = SalesVsPurchasesChart()
        root.addWidget(self.sales_vs_purchases)

        # Gráfica diaria removida por solicitud del usuario.

        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        cards_row.setSpacing(16)
        self.card_total_vendido = ReportSummaryCard("💰 Total vendido")
        self.card_total_comprado = ReportSummaryCard("🛒 Total comprado")
        self.card_utilidad = ReportSummaryCard("📈 Utilidad estimada")
        self.card_corte = ReportSummaryCard("🏦 Corte de caja vs periodo anterior")
        for card in (self.card_total_vendido, self.card_total_comprado, self.card_utilidad, self.card_corte):
            cards_row.addWidget(card, 1)
        root.addLayout(cards_row)

        # ── Fila superior: Top ventas  |  Stock bajo ─────────────────────────────
        tables_top = QHBoxLayout()
        tables_top.setSpacing(16)

        box_left = QGroupBox("🏆 Top ventas del periodo")
        box_left.setStyleSheet(
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 10px; padding-top: 10px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
        )
        lay_left = QVBoxLayout(box_left)
        lay_left.setContentsMargins(10, 14, 10, 10)
        self.tbl_left = QTableWidget()
        enhance_table_visuals(self.tbl_left)
        self.tbl_left.setAlternatingRowColors(True)
        self.tbl_left.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_left.verticalHeader().setVisible(False)
        self.tbl_left.setMinimumHeight(180)
        lay_left.addWidget(self.tbl_left)
        tables_top.addWidget(box_left, 1)

        box_right = QGroupBox("⚠️ Productos con stock bajo")
        box_right.setStyleSheet(
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 10px; padding-top: 10px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
        )
        lay_right = QVBoxLayout(box_right)
        lay_right.setContentsMargins(10, 14, 10, 10)
        self.tbl_right = QTableWidget()
        enhance_table_visuals(self.tbl_right)
        self.tbl_right.setAlternatingRowColors(True)
        self.tbl_right.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_right.verticalHeader().setVisible(False)
        self.tbl_right.setMinimumHeight(180)
        lay_right.addWidget(self.tbl_right)
        tables_top.addWidget(box_right, 1)

        root.addLayout(tables_top)

        # ── Fila inferior: Proveedores (ancho completo) ────────────────────────
        box_extra = QGroupBox("🏭 Proveedores por monto comprado")
        box_extra.setStyleSheet(
            "QGroupBox { font-weight: bold; font-size: 14px; border: 1px solid #d0d0d0;"
            " border-radius: 8px; margin-top: 10px; padding-top: 10px; }"
            " QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 6px; }"
        )
        lay_extra = QVBoxLayout(box_extra)
        lay_extra.setContentsMargins(10, 14, 10, 10)
        self.tbl_extra = QTableWidget()
        enhance_table_visuals(self.tbl_extra)
        self.tbl_extra.setAlternatingRowColors(True)
        self.tbl_extra.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl_extra.verticalHeader().setVisible(False)
        self.tbl_extra.setMinimumHeight(180)
        lay_extra.addWidget(self.tbl_extra)
        root.addWidget(box_extra)

        self._toggle_custom()
        if not defer_load:
            self.refresh()

    def _toggle_custom(self):
        """Implementa la operación `_toggle_custom` dentro de la clase `ReportsView`."""
        custom = self.cmb_period.currentData() == "CUSTOM"
        self.date_from.setEnabled(custom)
        self.date_to.setEnabled(custom)

    def _populate_table(self, table: QTableWidget, cols: List[str], rows: List[Tuple[Any, ...]]):
        """Implementa la operación `_populate_table` dentro de la clase `ReportsView`."""
        table.setColumnCount(len(cols))
        table.setHorizontalHeaderLabels(pretty_cols(cols))
        table.setRowCount(len(rows))
        for r_idx, row in enumerate(rows):
            for c_idx, val in enumerate(row):
                shown = format_report_cell(cols[c_idx] if c_idx < len(cols) else "", val)
                table.setItem(r_idx, c_idx, QTableWidgetItem(shown))
        table.resizeColumnsToContents()
        table.horizontalHeader().setStretchLastSection(True)

    def refresh(self):
        """Reconstruye el reporte del periodo en un hilo secundario."""
        self._loaded = True
        if self.status:
            self.status.info("Generando reportes…")
        start_date, end_date, label = get_period_dates(
            self.cmb_period.currentData(), self.date_from.date(), self.date_to.date()
        )
        fecha_ini, fecha_fin = daterange_to_str(start_date, end_date)
        prev_ini, prev_fin   = previous_period_range(start_date, end_date)
        prev_ini_s, prev_fin_s = daterange_to_str(prev_ini, prev_fin)

        def _load():
            sales     = fetch_sales_summary(fecha_ini, fecha_fin)
            purchases = fetch_purchase_summary(fecha_ini, fecha_fin)
            inventory = fetch_inventory_summary(fecha_ini, fecha_fin)
            cash      = fetch_cash_summary(fecha_ini, fecha_fin)
            cash_prev = fetch_cash_summary(prev_ini_s, prev_fin_s)
            chart_cols, chart_rows = db_fetchall("""
                SELECT CAST(fecha AS date) AS dia, ISNULL(SUM(total), 0) AS total
                FROM dbo.venta
                WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
                GROUP BY CAST(fecha AS date)
                ORDER BY dia;
            """, (fecha_ini, fecha_fin))
            return dict(
                sales=sales, purchases=purchases, inventory=inventory,
                cash=cash, cash_prev=cash_prev,
                chart_rows=chart_rows,
                start_date=start_date, end_date=end_date,
                fecha_ini=fecha_ini, fecha_fin=fecha_fin, label=label,
            )

        worker = DataWorker(_load)
        start_coalesced_worker(
            self,
            "_worker_rep",
            worker,
            self._apply_report_data,
            lambda e: (
                logger.error("Error al generar reportes: %s", e),
                show_error(self, "Error ❌", e)
            ),
        )

    def _apply_report_data(self, d):
        """Actualiza widgets de reportes con los datos del worker."""
        try:
            sales, purchases, inventory = d['sales'], d['purchases'], d['inventory']
            cash, cash_prev = d['cash'], d['cash_prev']
            cmp_pct = percent_change(cash['total'], cash_prev['total'])

            self.sales_vs_purchases.set_values(
                ventas=sales['total'],
                compras=purchases['total'],
                utilidad=sales['utilidad'],
                label=d.get('label', '')
            )

            self.card_total_vendido.set_content(
                "💰 Total vendido",
                f"${sales['total']:,.2f}",
                f"{sales['transacciones']} transacciones · ticket promedio ${sales['ticket_promedio']:,.2f}"
            )
            self.card_total_comprado.set_content(
                "🛒 Total comprado",
                f"${purchases['total']:,.2f}",
                f"{purchases['ordenes']} órdenes registradas"
            )
            self.card_utilidad.set_content(
                "📈 Utilidad estimada",
                f"${sales['utilidad']:,.2f}",
                f"Método de pago más usado: {sales['metodo_pago']}"
            )
            self.card_corte.set_content(
                "🏦 Corte de caja vs periodo anterior",
                f"${cash['total']:,.2f}",
                f"Anterior ${cash_prev['total']:,.2f} · variación {cmp_pct:+.2f}%"
            )

            fi, ff, lbl = d['fecha_ini'], d['fecha_fin'], d['label']
            # Formato mexicano dd/MM/yyyy para el resumen
            fi_mx = _format_fecha_mx(fi)
            ff_mx = _format_fecha_mx(ff)
            summary = (
                f"Periodo: {lbl} ({fi_mx} a {ff_mx})\n\n"
                f"Reporte de ventas\n"
                f"- Total vendido: ${sales['total']:,.2f}\n"
                f"- Transacciones: {sales['transacciones']}\n"
                f"- Ticket promedio: ${sales['ticket_promedio']:,.2f}\n"
                f"- Método de pago más usado: {sales['metodo_pago']}\n"
                f"- Utilidad estimada: ${sales['utilidad']:,.2f}\n\n"
                f"Reporte de compras\n"
                f"- Total comprado: ${purchases['total']:,.2f}\n"
                f"- Órdenes: {purchases['ordenes']}\n\n"
                f"Reporte de inventario\n"
                f"- Valor total inventario: ${inventory['valor_total']:,.2f}\n"
                f"- Productos stock bajo: {len(inventory['low_rows'])}\n"
                f"- Productos sin movimiento: {len(inventory['no_move_rows'])}\n\n"
                f"Corte de caja\n"
                f"- Total periodo: ${cash['total']:,.2f}\n"
                f"- Comparativa vs periodo anterior: {cmp_pct:.2f}%\n"
            )
            self.current_data = {
                "sales": sales, "purchases": purchases,
                "inventory": inventory, "cash": cash, "summary": summary
            }
            self._populate_table(self.tbl_left,  sales['top_cols'],      sales['top_rows'])
            self._populate_table(self.tbl_right, inventory['low_cols'],  inventory['low_rows'])
            self._populate_table(self.tbl_extra, purchases['prov_cols'], purchases['prov_rows'])

            if self.status:
                self.status.info("Reportes actualizados.")
        except Exception as e:
            logger.exception("Error al aplicar datos de reportes")
            show_error(self, "Error ❌", str(e))

    def export_excel(self):
        """Exporta la información actual de `ReportsView` a un archivo Excel.

        La hoja 'Resumen' se construye desde los datos estructurados (sales, purchases,
        inventory, cash), no desde el texto de pantalla, para evitar que el bloque
        multilinea quede en una sola celda. Las hojas de detalle se pasan tal cual.
        """
        if not self.current_data:
            self.refresh()
        data = self.current_data
        # Hojas de detalle: sin la hoja "Resumen" de texto plano.
        # El resumen estructurado lo escribe export_report_to_excel internamente.
        detail_sheets = [
            ("Top ventas",     pretty_cols(data['sales']['top_cols']),          data['sales']['top_rows'],          True),
            ("Proveedores",    pretty_cols(data['purchases']['prov_cols']),      data['purchases']['prov_rows'],     True),
            ("Stock bajo",     pretty_cols(data['inventory']['low_cols']),       data['inventory']['low_rows'],      False),
            ("Sin movimiento", pretty_cols(data['inventory']['no_move_cols']),   data['inventory']['no_move_rows'],  False),
            ("Corte",          pretty_cols(data['cash']['cols']),                data['cash']['rows'],               True),
        ]
        export_report_to_excel(self, data, detail_sheets)

    def export_pdf(self):
        """Exporta la información actual de `ReportsView` a un archivo PDF."""
        if not self.current_data:
            self.refresh()
        export_text_to_pdf(self, "reportes", "Reporte de tienda", self.current_data.get('summary', ''))



# =====================================================================================
# CORTE DE CAJA Y AJUSTES
# =====================================================================================

class CashClosureView(QWidget):

    """Vista para revisar y ejecutar cortes de caja."""
    def __init__(self, id_empleado: int, parent=None, status: Optional[StatusBarLite] = None, defer_load: bool = False):
        """Inicializa la clase `CashClosureView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.id_empleado = id_empleado
        self.status = status
        self._loaded = False
        root = QVBoxLayout(self)
        title = QLabel("🏪 Corte de Caja")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        self.lbl_summary = QLabel("Resumen del turno")
        self.lbl_summary.setStyleSheet(f"background:{DARK_FIELD}; color:{DARK_TEXT}; border:1px solid {DARK_BORDER}; border-radius:8px; padding:10px;")
        root.addWidget(self.lbl_summary)

        form = QHBoxLayout()
        form.addWidget(QLabel("Monto físico contado:"))
        self.total_fisico = QDoubleSpinBox()
        self.total_fisico.setRange(0.0, 1e12)
        self.total_fisico.setDecimals(2)
        form.addWidget(self.total_fisico)
        form.addWidget(QLabel("Nota:"))
        self.nota = QLineEdit()
        form.addWidget(self.nota, 3)
        self.btn_cut = QPushButton("Realizar Corte")
        self.btn_cut.setObjectName("mainButton")
        self.btn_cut.clicked.connect(self.perform_cut)
        form.addWidget(self.btn_cut)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        form.addWidget(self.btn_export)
        root.addLayout(form)

        hist_row = QHBoxLayout()
        hist_row.addWidget(QLabel("Desde:"))
        self.date_from = QDateEdit(); self.date_from.setCalendarPopup(True); self.date_from.setDate(QDate.currentDate().addMonths(-1))
        hist_row.addWidget(self.date_from)
        hist_row.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit(); self.date_to.setCalendarPopup(True); self.date_to.setDate(QDate.currentDate())
        hist_row.addWidget(self.date_to)
        self.btn_refresh = QPushButton("Actualizar historial")
        self.btn_refresh.clicked.connect(self.refresh)
        hist_row.addWidget(self.btn_refresh)
        hist_row.addStretch()
        root.addLayout(hist_row)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)
        if not defer_load:
            self.refresh()

    def _today_summary(self):
        """Implementa la operación `_today_summary` dentro de la clase `CashClosureView`."""
        hoy = date.today().isoformat()
        rows = db_fetchall("SELECT metodo_pago, ISNULL(SUM(total),0) total FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date)) GROUP BY metodo_pago;", (hoy, hoy))[1]
        breakdown = {str(r[0]).upper(): safe_float(r[1]) for r in rows}
        sales_count = safe_int((db_fetchone("SELECT COUNT(*) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));", (hoy, hoy)) or [0])[0])
        first_last = db_fetchone("SELECT MIN(fecha), MAX(fecha) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));", (hoy, hoy))
        return breakdown, sales_count, first_last

    def refresh(self):
        """Recarga la información visible de `CashClosureView`."""
        self._loaded = True
        breakdown, sales_count, first_last = self._today_summary()
        self.lbl_summary.setText(
            f"Efectivo: ${breakdown.get('EFECTIVO',0):.2f} | Tarjeta: ${breakdown.get('TARJETA',0):.2f} | Transferencia: ${breakdown.get('TRANSFERENCIA',0):.2f} | Ventas: {sales_count}\n"
            f"Primera venta: {first_last[0] if first_last and first_last[0] else 'N/D'} | Última venta: {first_last[1] if first_last and first_last[1] else 'N/D'}"
        )
        fecha_ini = self.date_from.date().toString("yyyy-MM-dd")
        fecha_fin = self.date_to.date().toString("yyyy-MM-dd")
        cols, rows = db_fetchall("""
            SELECT id_corte, fecha, id_empleado, total_sistema, total_fisico, diferencia, nota
            FROM dbo.corte_caja
            WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY id_corte DESC;
        """, (fecha_ini, fecha_fin))
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.table.setItem(r, c, QTableWidgetItem(shown))
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)
        if self.status:
            self.status.info("Corte de caja actualizado.")

    def perform_cut(self):
        """Ejecuta el corte de caja y registra el resultado."""
        breakdown, _, _ = self._today_summary()
        total_sistema = breakdown.get('EFECTIVO', 0.0)
        total_fisico = float(self.total_fisico.value())
        diferencia = total_fisico - total_sistema
        try:
            db_execute("INSERT INTO dbo.corte_caja(fecha, id_empleado, total_sistema, total_fisico, diferencia, nota) VALUES(SYSDATETIME(), ?, ?, ?, ?, ?);",
                       (self.id_empleado, round(total_sistema,2), round(total_fisico,2), round(diferencia,2), self.nota.text().strip() or None))
            QMessageBox.information(self, "Corte guardado", f"Corte realizado. Diferencia: ${diferencia:.2f}")
            self.refresh()
        except Exception as e:
            logger.exception("Error al realizar corte")
            show_error(self, "Error ❌", str(e))

    def export_excel(self):
        """Exporta la información actual de `CashClosureView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "corte_caja", [("Cortes", headers, rows, True)])



class InventoryAdjustmentView(QWidget):
    """Vista para aplicar ajustes manuales de inventario con trazabilidad."""
    # Descripción de cada tipo de ajuste: visible en pantalla para orientar al usuario
    _TIPO_INFO = {
        "ENTRADA":    ("📦  Entrada manual",
                       "Recibiste mercancía sin compra formal (donación, corrección de conteo, préstamo de proveedor). "
                       "Suma al stock."),
        "SALIDA":     ("📤  Salida manual",
                       "Retiraste producto sin registrarlo como venta (uso interno, muestra, préstamo). "
                       "Resta al stock."),
        "MERMA":      ("🗑️  Merma",
                       "Producto dañado, vencido, derramado o perdido que ya no puede venderse. "
                       "Resta al stock y queda registrado como pérdida."),
        "AJUSTE_POS": ("➕  Ajuste positivo",
                       "Al hacer conteo físico encontraste MÁS unidades de las que tiene el sistema. "
                       "Se suma la diferencia para cuadrar el inventario."),
        "AJUSTE_NEG": ("➖  Ajuste negativo",
                       "Al hacer conteo físico encontraste MENOS unidades de las que tiene el sistema. "
                       "Se resta la diferencia para cuadrar el inventario."),
    }
    _TIPO_COLOR = {
        "ENTRADA":    "#1a73e8",
        "SALIDA":     "#e67e22",
        "MERMA":      "#d13438",
        "AJUSTE_POS": "#27ae60",
        "AJUSTE_NEG": "#d13438",
    }

    def __init__(self, id_empleado: int, parent=None, status: Optional[StatusBarLite] = None, defer_load: bool = False):
        """Inicializa la clase `InventoryAdjustmentView`, sus widgets, señales y estado base."""
        super().__init__(parent)
        self.id_empleado = id_empleado
        self.status = status
        self._loaded = False

        root = QVBoxLayout(self)
        title = QLabel("🛠 Ajuste manual de inventario")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        root.addWidget(build_submenu_header(title))

        # ── Tarjeta de captura ────────────────────────────────────────────
        card = QFrame()
        card.setStyleSheet(
            f"QFrame {{ background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; "
            f"border-radius:10px; padding:4px; }}"
        )
        card_layout = QVBoxLayout(card)
        card_layout.setSpacing(10)
        card_layout.setContentsMargins(14, 12, 14, 12)

        # Fila 1 — Producto + stock actual
        row1 = QHBoxLayout()
        lbl_prod = QLabel("Producto:")
        lbl_prod.setFixedWidth(70)
        row1.addWidget(lbl_prod)
        self.cmb_producto = SearchableComboBox()
        self.cmb_producto.currentIndexChanged.connect(self._sync_product_info)
        row1.addWidget(self.cmb_producto, 4)
        self.lbl_stock_actual = QLabel("Stock actual: —")
        self.lbl_stock_actual.setStyleSheet(
            f"color:{DARK_ACCENT}; font-weight:bold; font-size:14px; padding-left:12px;"
        )
        row1.addWidget(self.lbl_stock_actual)
        row1.addStretch()
        card_layout.addLayout(row1)

        # Fila 2 — Tipo de ajuste
        row2 = QHBoxLayout()
        lbl_tipo = QLabel("Tipo de ajuste:")
        lbl_tipo.setFixedWidth(100)
        row2.addWidget(lbl_tipo)
        self.cmb_tipo = SearchableComboBox()
        for data, (label, _) in self._TIPO_INFO.items():
            self.cmb_tipo.addItem(label, data)
        self.cmb_tipo.currentIndexChanged.connect(self._update_tipo_desc)
        row2.addWidget(self.cmb_tipo, 2)
        row2.addStretch()
        card_layout.addLayout(row2)

        # Caja de descripción dinámica — explica qué hace cada tipo
        self.lbl_tipo_desc = QLabel()
        self.lbl_tipo_desc.setWordWrap(True)
        self.lbl_tipo_desc.setMinimumHeight(40)
        card_layout.addWidget(self.lbl_tipo_desc)

        # Fila 3 — Cantidad + nota + botón
        row3 = QHBoxLayout()
        lbl_cant = QLabel("Cantidad:")
        lbl_cant.setFixedWidth(70)
        row3.addWidget(lbl_cant)
        self.qty = QSpinBox()
        self.qty.setRange(1, 100000)
        self.qty.setValue(1)
        self.qty.setFixedWidth(110)
        row3.addWidget(self.qty)
        lbl_nota = QLabel("Nota / motivo:")
        lbl_nota.setFixedWidth(100)
        row3.addWidget(lbl_nota)
        self.txt_nota = QLineEdit()
        self.txt_nota.setPlaceholderText(
            "Ej: producto caducado, conteo físico, ajuste de apertura…"
        )
        row3.addWidget(self.txt_nota, 3)
        self.btn_apply = QPushButton("✅  Aplicar ajuste")
        self.btn_apply.setObjectName("mainButton")
        self.btn_apply.clicked.connect(self.apply_adjustment)
        row3.addWidget(self.btn_apply)
        card_layout.addLayout(row3)

        root.addWidget(card)

        # ── Historial ────────────────────────────────────────────────────
        hist = QHBoxLayout()
        hist.addWidget(QLabel("Historial — Desde:"))
        self.date_from = QDateEdit()
        self.date_from.setCalendarPopup(True)
        self.date_from.setDate(QDate.currentDate().addMonths(-1))
        hist.addWidget(self.date_from)
        hist.addWidget(QLabel("Hasta:"))
        self.date_to = QDateEdit()
        self.date_to.setCalendarPopup(True)
        self.date_to.setDate(QDate.currentDate())
        hist.addWidget(self.date_to)
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_refresh.clicked.connect(self.refresh)
        hist.addWidget(self.btn_refresh)
        self.btn_export = QPushButton("Exportar a Excel")
        self.btn_export.clicked.connect(self.export_excel)
        hist.addWidget(self.btn_export)
        hist.addStretch()
        root.addLayout(hist)

        self.table = QTableWidget()
        enhance_table_visuals(self.table)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table)

        self._update_tipo_desc()

        if not defer_load:
            self._load_products()
            self.refresh()

    def _load_products(self):
        """Implementa la operación `_load_products` dentro de la clase `InventoryAdjustmentView`."""
        current = self.cmb_producto.currentData()
        self.cmb_producto.clear()
        cols, rows = db_fetchall("""
            SELECT id_producto, nombre, unidad_medida
            FROM dbo.producto
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
        """)
        idx_set = 0
        for i, row in enumerate(rows):
            label = f"{row[1]} ({row[2] or 'pieza'})"
            self.cmb_producto.addItem(label, int(row[0]))
            if current is not None and int(row[0]) == int(current):
                idx_set = i
        if self.cmb_producto.count():
            self.cmb_producto.setCurrentIndex(idx_set)
        self._sync_qty_suffix()

    def _sync_product_info(self):
        """Actualiza el sufijo de cantidad y muestra el stock actual al cambiar de producto."""
        pid = self.cmb_producto.currentData()
        unit = None
        if pid is not None:
            row = db_fetchone(
                "SELECT unidad_medida, stock FROM dbo.producto WHERE id_producto=?;", (int(pid),)
            )
            if row:
                unit = row[0]
                stock_txt = format_stock_value(row[1], unit)
                self.lbl_stock_actual.setText(f"Stock actual: {stock_txt}")
            else:
                self.lbl_stock_actual.setText("Stock actual: —")
        else:
            self.lbl_stock_actual.setText("Stock actual: —")
        self.qty.setSuffix(" g" if is_granel_unit(unit) else "")
        self.qty.setSingleStep(50 if is_granel_unit(unit) else 1)
        if is_granel_unit(unit) and self.qty.value() < 50:
            self.qty.setValue(50)

    def _sync_qty_suffix(self):
        """Alias de compatibilidad — delega a _sync_product_info."""
        self._sync_product_info()

    def _update_tipo_desc(self):
        """Actualiza la descripción visible según el tipo de ajuste seleccionado."""
        data = str(self.cmb_tipo.currentData() or "ENTRADA")
        _, desc = self._TIPO_INFO.get(data, ("", ""))
        color = self._TIPO_COLOR.get(data, DARK_TEXT)
        self.lbl_tipo_desc.setText(desc)
        self.lbl_tipo_desc.setStyleSheet(
            f"color:{color}; font-size:13px; font-weight:500; padding:6px 10px; "
            f"background:{DARK_ALT_ROW}; border-radius:6px; border-left:3px solid {color};"
        )

    def apply_adjustment(self):
        """Valida campos, confirma ajustes destructivos y aplica el cambio de stock en la BD."""

        # 1. Validacion: producto seleccionado
        pid = self.cmb_producto.currentData()
        if pid is None:
            show_warn(self, "Dato faltante", "El producto es obligatorio.")
            self.cmb_producto.setFocus()
            return

        # 2. Validacion: tipo de ajuste
        tipo = self.cmb_tipo.currentData()
        if not tipo:
            show_warn(self, "Dato faltante", "El tipo de ajuste es obligatorio.")
            self.cmb_tipo.setFocus()
            return
        tipo = str(tipo)
        tipo_label = self._TIPO_INFO.get(tipo, (tipo, ""))[0]

        # 3. Validacion: cantidad mayor a cero
        qty = int(self.qty.value())
        if qty <= 0:
            show_warn(self, "Cantidad inválida", "La cantidad ingresada no es válida.")
            self.qty.setFocus()
            return

        # 4. Validacion: nota obligatoria para mermas y salidas
        nota = self.txt_nota.text().strip()
        if tipo in {"MERMA", "SALIDA", "AJUSTE_NEG"} and not nota:
            show_warn(
                self,
                "Nota requerida",
                "La nota o motivo es obligatorio para " + tipo_label + ".\n\n"
                "Ejemplos: producto caducado, diferencia en conteo físico,"
                " muestra para cliente.",
            )
            self.txt_nota.setFocus()
            return
        nota_db = nota or None

        # 5. Consultar estado actual del producto (fuera del bloque commit)
        try:
            row = db_fetchone(
                "SELECT stock, nombre, unidad_medida"
                " FROM dbo.producto WHERE id_producto=? AND ISNULL(id_estatus,1)=1;",
                (int(pid),),
            )
        except Exception as e:
            logger.exception("Error al consultar producto para ajuste")
            show_error(self, "Error de conexión", "No se pudo leer el producto. " + str(e))
            return

        if not row:
            show_warn(
                self,
                "Producto no encontrado",
                "El producto ya no existe o fue desactivado. La lista se actualizará.",
            )
            self._load_products()
            return

        current_stock = safe_int(row[0])
        nombre        = str(row[1])
        unit          = row[2]
        signed_qty    = qty if tipo in {"ENTRADA", "AJUSTE_POS"} else -qty
        new_stock     = current_stock + signed_qty

        # 6. Validacion: el resultado no puede quedar negativo
        if new_stock < 0:
            show_warn(
                self,
                "Cantidad insuficiente en inventario",
                "No puedes restar " + format_qty_value(qty, unit)
                + " porque el stock actual de " + nombre
                + " es " + format_stock_value(current_stock, unit)
                + ".\n\nReduce la cantidad (máximo: "
                + format_qty_value(current_stock, unit) + ").",
            )
            self.qty.setFocus()
            return

        # 7. Alerta si la cantidad es inusualmente alta
        if tipo in {"ENTRADA", "AJUSTE_POS"} and qty > max(current_stock * 3, 500):
            resp = QMessageBox.question(
                self,
                "Cantidad inusual",
                "Estás sumando " + format_qty_value(qty, unit)
                + " al producto " + nombre
                + ".\nStock actual: " + format_stock_value(current_stock, unit)
                + "\nStock resultante: " + format_stock_value(new_stock, unit)
                + "\n\n¿La cantidad es correcta?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if resp != QMessageBox.Yes:
                self.qty.setFocus()
                return

        # 8. Confirmacion obligatoria para ajustes destructivos
        if tipo in {"MERMA", "SALIDA", "AJUSTE_NEG"}:
            detalle = (
                "Tipo:             " + tipo_label + "\n"
                + "Producto:         " + nombre + "\n"
                + "Stock actual:     " + format_stock_value(current_stock, unit) + "\n"
                + "Cantidad restada: " + format_qty_value(qty, unit) + "\n"
                + "Stock resultante: " + format_stock_value(new_stock, unit)
            )
            if not confirm_action(
                self,
                "aplicar este ajuste de inventario",
                detalle,
            ):
                return

        # 9. Aplicar en base de datos
        # Los ajustes SÍ deben aparecer en movimiento_inventario igual que ventas/compras.
        # Las ventas/compras lo hacen via trigger automático; los ajustes deben insertarlo
        # manualmente aquí porque el UPDATE de stock no dispara ningún trigger.
        mov_tipo = 'A'  # A=Ajuste (E=Entrada solo para compras, S=Salida solo para ventas)
        mov_qty  = max(1, round(abs(signed_qty)))  # BD.movimiento_inventario.cantidad es INT
        try:
            with get_db_cursor(commit=True) as (_, cur):
                # 9a. Actualizar stock del producto
                cur.execute(
                    "UPDATE dbo.producto SET stock=?, actualizado_en=SYSDATETIME()"
                    " WHERE id_producto=?;",
                    (new_stock, int(pid)),
                )
                # 9b. Registrar en inventario_ajuste (tabla propia de ajustes)
                cur.execute(
                    "INSERT INTO dbo.inventario_ajuste"
                    "(fecha, id_producto, id_empleado, tipo, cantidad, nota, creado_por)"
                    " VALUES(SYSDATETIME(), ?, ?, ?, ?, ?, ?);",
                    (int(pid), self.id_empleado, tipo, signed_qty, nota_db, self.id_empleado),
                )
                # 9c. Obtener el id_ajuste recién generado para usarlo como referencia
                cur.execute("SELECT SCOPE_IDENTITY();")
                _id_row  = cur.fetchone()
                id_ajuste = int(_id_row[0]) if _id_row and _id_row[0] is not None else None

                # 9d. Registrar en movimiento_inventario para que aparezca en el historial
                #     con referencia_tipo='AJUSTE' igual que 'VENTA' o 'COMPRA'
                cur.execute(
                    "INSERT INTO dbo.movimiento_inventario"
                    "(id_producto, tipo, cantidad, referencia_tipo, referencia_id,"
                    " id_empleado, nota)"
                    " VALUES(?, ?, ?, 'AJUSTE', ?, ?, ?);",
                    (int(pid), mov_tipo, mov_qty, id_ajuste,
                     self.id_empleado, nota_db),
                )
        except Exception as e:
            logger.exception("Error al aplicar ajuste de inventario")
            msg = friendly_db_error_message(e)
            show_error(self, "Error al guardar", msg or str(e))
            return

        # 10. Retroalimentacion al usuario
        signo = "+" if signed_qty >= 0 else ""
        QMessageBox.information(
            self,
            "Ajuste aplicado",
            "Producto:       " + nombre + "\n"
            + "Tipo:           " + tipo_label + "\n"
            + "Stock anterior: " + format_stock_value(current_stock, unit) + "\n"
            + "Cantidad:       " + signo + format_qty_value(abs(signed_qty), unit) + "\n"
            + "Stock nuevo:    " + format_stock_value(new_stock, unit),
        )
        self.txt_nota.clear()
        self._sync_product_info()
        self.refresh()
        if self.status:
            self.status.info(
                "Ajuste aplicado: " + nombre
                + "  " + format_stock_value(current_stock, unit)
                + " -> " + format_stock_value(new_stock, unit)
            )
    def refresh(self):
        """Recarga la información visible de `InventoryAdjustmentView`."""
        if not self._loaded:
            self._load_products()
            self._loaded = True
        else:
            self._load_products()
        fecha_ini = self.date_from.date().toString("yyyy-MM-dd")
        fecha_fin = self.date_to.date().toString("yyyy-MM-dd")
        cols, rows = db_fetchall("""
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY ia.fecha DESC, ia.id_ajuste DESC) AS folio,
                   ia.id_ajuste, ia.fecha, p.nombre AS producto, p.unidad_medida, ia.tipo, ia.cantidad, ia.nota, ISNULL(e.nombre,'Sistema') AS empleado
            FROM dbo.inventario_ajuste ia
            LEFT JOIN dbo.producto p ON p.id_producto = ia.id_producto
            LEFT JOIN dbo.empleado e ON e.id_empleado = ia.id_empleado
            WHERE ia.fecha >= CAST(? AS date) AND ia.fecha < DATEADD(day, 1, CAST(? AS date))
            ORDER BY ia.fecha DESC, ia.id_ajuste DESC;
        """, (fecha_ini, fecha_fin))
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setColumnCount(len(cols))
            self.table.setHorizontalHeaderLabels(pretty_cols(cols))
            self.table.setRowCount(len(rows))
            for r, row in enumerate(rows):
                row_map = {cols[i]: row[i] for i in range(len(cols))}
                for c, val in enumerate(row):
                    shown = format_table_cell_value(cols[c], val, row_map)
                    self.table.setItem(r, c, QTableWidgetItem(shown))
            self.table.resizeColumnsToContents()
            self.table.horizontalHeader().setStretchLastSection(True)
        finally:
            self.table.setUpdatesEnabled(True)
        if self.status:
            self.status.info("Ajustes de inventario actualizados.")

    def export_excel(self):
        """Exporta la información actual de `InventoryAdjustmentView` a un archivo Excel."""
        headers, rows = table_widget_to_rows(self.table)
        export_tables_to_excel(self, "ajustes_inventario", [("Ajustes", headers, rows, False)])



# =====================================================================================
# INICIO DE SESIÓN / REGISTRO
# =====================================================================================
# =====================================================================================
# ACCESO, LOGIN Y PANELES POR ROL
# =====================================================================================
class RegisterWindow(QWidget):
    """Ventana de registro de nuevos empleados o usuarios del sistema."""
    def __init__(self):
        """Inicializa la clase `RegisterWindow`, sus widgets, señales y estado base."""
        super().__init__()
        self.setWindowTitle(f"Registro · {APP_TITLE}")
        self.setMinimumSize(480, 560)
        self.resize(500, 600)
        self.setStyleSheet(STYLE)

        layout = QVBoxLayout()
        layout.setContentsMargins(32, 20, 32, 24)
        layout.setSpacing(10)

        logo = build_logo_label(height=140, width=280)
        layout.addWidget(logo)

        title = QLabel("📝 Crear cuenta de consulta")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(PAGE_TITLE_STYLE)
        layout.addWidget(title)

        info = QLabel("Esta cuenta solo permite ver el inventario y stock disponible.")
        info.setAlignment(Qt.AlignCenter)
        info.setWordWrap(True)
        info.setStyleSheet("font-size:12px; color:#606060; padding:4px 0 12px 0;")
        layout.addWidget(info)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(14)

        self.txt_nombre = QLineEdit()
        self.txt_nombre.setPlaceholderText("Tu nombre completo")
        self.txt_nombre.setMinimumHeight(36)
        form.addRow("Nombre completo:", self.txt_nombre)

        self.new_user = QLineEdit()
        self.new_user.setPlaceholderText("Nombre de usuario (sin espacios)")
        self.new_user.setMinimumHeight(36)
        form.addRow("Usuario:", self.new_user)

        self.new_password = QLineEdit()
        self.new_password.setPlaceholderText("Contraseña")
        self.new_password.setEchoMode(QLineEdit.Password)
        self.new_password.setMinimumHeight(36)
        form.addRow("Contraseña:", self.new_password)

        self.confirm_password = QLineEdit()
        self.confirm_password.setPlaceholderText("Repite la contraseña")
        self.confirm_password.setEchoMode(QLineEdit.Password)
        self.confirm_password.setMinimumHeight(36)
        form.addRow("Confirmar contraseña:", self.confirm_password)

        layout.addLayout(form)
        layout.addSpacing(16)

        btn_register = QPushButton("✅ Crear cuenta")
        btn_register.setObjectName("mainButton")
        btn_register.setMinimumHeight(42)
        btn_register.clicked.connect(self.process_registration)
        layout.addWidget(btn_register)

        btn_back = QPushButton("⬅ Volver al inicio de sesión")
        btn_back.setMinimumHeight(38)
        btn_back.clicked.connect(self.close)
        layout.addWidget(btn_back)

        self.setLayout(layout)
        QTimer.singleShot(0, lambda: center_window_on_screen(self))

    def process_registration(self):
        """Valida datos del formulario y crea un nuevo usuario o empleado."""
        nombre  = self.txt_nombre.text().strip()
        usuario = self.new_user.text().strip()
        pwd     = self.new_password.text()
        pwd2    = self.confirm_password.text()

        if not nombre:
            show_warn(self, "Dato faltante", "El nombre completo es obligatorio.")
            return
        if not usuario:
            show_warn(self, "Dato faltante", "El usuario es obligatorio.")
            return
        if " " in usuario:
            show_warn(self, "Usuario inválido", "El usuario ingresado no es válido.")
            return
        if len(pwd) < 4:
            show_warn(self, "Contraseña inválida", "La contraseña ingresada no es válida. Debe tener al menos 4 caracteres.")
            return
        if pwd != pwd2:
            show_warn(self, "Contraseña inválida", "La confirmación de contraseña ingresada no es válida.")
            return

        try:
            # Verificar que el usuario no exista
            existe = db_fetchone(
                "SELECT 1 FROM dbo.empleado WHERE usuario=? AND ISNULL(eliminado,0)=0;",
                (usuario,)
            )
            if existe:
                show_warn(self, "Usuario inválido", "El usuario ingresado no es válido porque ya está en uso.")
                return

            # Insertar con permisos mínimos: solo ver productos y ver stock
            db_execute("""
                INSERT INTO dbo.empleado(
                    nombre, usuario, [password], password_hash, rol,
                    puede_ver_productos, puede_ver_stock, puede_ver_ventas,
                    puede_crear_ventas, puede_crear_compras,
                    puede_editar_inventario, puede_gestionar_promociones,
                    puede_gestionar_empleados, puede_gestionar_categorias,
                    puede_ajustar_inventario, puede_exportar_reportes
                ) VALUES (?, ?, ?, ?, 'CAJERO',
                    1, 1, 0,
                    0, 0,
                    0, 0,
                    0, 0,
                    0, 0
                );
            """, (nombre, usuario, "", hash_password(pwd)))

            logger.info("Cuenta de consulta creada para usuario '%s'", usuario)
            QMessageBox.information(
                self,
                "Cuenta creada ✅",
                f"Cuenta creada correctamente.\n\n"
                f"Usuario: {usuario}\n\n"
                f"Ya puedes iniciar sesión para consultar el inventario."
            )
            self.close()

        except Exception as e:
            logger.exception("Error al registrar usuario desde pantalla pública")
            show_error(self, "Error al crear cuenta ❌", str(e))


class BackupManagementView(QWidget):
    """Vista de administracion de respaldos disponible solo para el panel del dueno."""
    def __init__(self, auth: Dict[str, Any], status: Optional[StatusBarLite] = None, parent=None):
        super().__init__(parent)
        self.auth = auth
        self.status = status
        self._maintenance_worker = None
        self._maintenance_busy = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        title = QLabel("Respaldos de base de datos")
        title.setStyleSheet(PAGE_TITLE_STYLE)
        layout.addWidget(build_submenu_header(title, logo_height=120, logo_width=220))

        self.lbl_folder = QLabel()
        self.lbl_folder.setWordWrap(True)
        self.lbl_folder.setStyleSheet(
            f"background:{DARK_FIELD}; border:1px solid {DARK_BORDER}; "
            "border-radius:8px; padding:10px; font-size:14px;"
        )
        layout.addWidget(self.lbl_folder)

        buttons = QHBoxLayout()
        self.btn_backup = QPushButton("Crear respaldo")
        self.btn_restore = QPushButton("Restaurar respaldo")
        self.btn_open = QPushButton("Abrir carpeta")
        self.btn_auto = QPushButton("Activar automatico")
        self.btn_refresh = QPushButton("Actualizar")
        self.btn_backup.setObjectName("mainButton")
        button_icon_size = QSize(18, 18)
        for btn, standard_icon in [
            (self.btn_backup, QStyle.SP_DialogSaveButton),
            (self.btn_restore, QStyle.SP_DialogOpenButton),
            (self.btn_open, QStyle.SP_DirOpenIcon),
            (self.btn_auto, QStyle.SP_BrowserReload),
            (self.btn_refresh, QStyle.SP_BrowserReload),
        ]:
            btn.setIcon(self.style().standardIcon(standard_icon))
            btn.setIconSize(button_icon_size)
        for btn in [self.btn_backup, self.btn_restore, self.btn_open, self.btn_auto, self.btn_refresh]:
            btn.setMinimumHeight(38)
            buttons.addWidget(btn)
        buttons.addStretch()
        layout.addLayout(buttons)

        self.lbl_files = QLabel("Respaldos locales")
        self.lbl_files.setStyleSheet(SECTION_TITLE_STYLE)
        layout.addWidget(self.lbl_files)

        self.table_files = QTableWidget()
        self.table_files.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_files.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_files.setEditTriggers(QAbstractItemView.NoEditTriggers)
        enhance_table_visuals(self.table_files, row_height=32)
        layout.addWidget(self.table_files, 2)

        self.lbl_history = QLabel("Historial de la base de datos")
        self.lbl_history.setStyleSheet(SECTION_TITLE_STYLE)
        layout.addWidget(self.lbl_history)

        self.table_history = QTableWidget()
        self.table_history.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table_history.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table_history.setEditTriggers(QAbstractItemView.NoEditTriggers)
        enhance_table_visuals(self.table_history, row_height=30)
        layout.addWidget(self.table_history, 1)

        self.btn_backup.clicked.connect(self.create_backup)
        self.btn_restore.clicked.connect(self.restore_backup)
        self.btn_open.clicked.connect(self.open_folder)
        self.btn_auto.clicked.connect(self.install_automatic_backup)
        self.btn_refresh.clicked.connect(self.refresh)

        self.refresh()

    def _set_busy(self, busy: bool):
        for btn in [self.btn_backup, self.btn_restore, self.btn_open, self.btn_auto, self.btn_refresh]:
            btn.setEnabled(not busy)
        if busy:
            QApplication.setOverrideCursor(Qt.WaitCursor)
        else:
            QApplication.restoreOverrideCursor()
        QApplication.processEvents()

    def _info(self, message: str):
        if self.status:
            self.status.info(message)

    def _confirm_admin_password(self, action: str) -> bool:
        usuario = str(self.auth.get("usuario") or "").strip()
        if not usuario:
            show_warn(self, "Validacion requerida", "No se encontro el usuario administrador de la sesion actual.")
            return False
        password, ok = QInputDialog.getText(
            self,
            "Confirmar administrador",
            f"Escribe la contrasena de {usuario} para {action}:",
            QLineEdit.Password,
        )
        if not ok:
            return False
        try:
            auth = validar_login_bd(usuario, password)
        except Exception as exc:
            show_error(self, "No se pudo validar", str(exc))
            return False
        if not auth or auth.get("rol") != "DUENO" or int(auth.get("id_empleado", 0)) != int(self.auth.get("id_empleado", 0)):
            show_warn(self, "Credenciales incorrectas", "La contrasena del administrador no es correcta.")
            return False
        return True

    def _selected_backup_path(self) -> Optional[str]:
        selection = self.table_files.selectionModel().selectedRows() if self.table_files.selectionModel() else []
        if not selection:
            return None
        item = self.table_files.item(selection[0].row(), 0)
        return item.data(Qt.UserRole) if item is not None else None

    def _run_maintenance_task(self, message: str, worker_fn, on_success, error_title: str):
        current = getattr(self, "_maintenance_worker", None)
        if isinstance(current, DataWorker) and current.isRunning():
            show_warn(self, "Operacion en curso", "Espera a que termine la operacion actual.")
            return

        self._maintenance_busy = True
        self._set_busy(True)
        self._info(message)
        worker = DataWorker(worker_fn)

        def _finish():
            if self._maintenance_busy:
                self._maintenance_busy = False
                self._set_busy(False)

        def _handle_success(result):
            _finish()
            try:
                self.refresh()
            except Exception:
                logger.exception("No se pudo actualizar la vista de respaldos despues de la operacion")
            on_success(result)

        def _handle_error(error):
            _finish()
            show_error(self, error_title, error)

        worker.finished.connect(_finish)
        start_managed_worker(
            self,
            "_maintenance_worker",
            worker,
            _handle_success,
            _handle_error,
        )

    def _fill_files_table(self, backups: List[Dict[str, Any]]):
        headers = ["Archivo", "Fecha", "Tamano", "Ruta"]
        self.table_files.setColumnCount(len(headers))
        self.table_files.setHorizontalHeaderLabels(headers)
        self.table_files.setRowCount(len(backups))
        for row_idx, backup in enumerate(backups):
            values = [
                backup.get("nombre", ""),
                backup.get("fecha_modificacion_texto", ""),
                backup.get("tamano_texto", ""),
                backup.get("ruta", ""),
            ]
            for col_idx, value in enumerate(values):
                item = QTableWidgetItem(str(value or ""))
                if col_idx == 0:
                    item.setData(Qt.UserRole, backup.get("ruta", ""))
                self.table_files.setItem(row_idx, col_idx, item)
        self.table_files.resizeColumnsToContents()
        self.table_files.horizontalHeader().setStretchLastSection(True)

    def _fill_history_table(self, history: List[Dict[str, Any]]):
        headers = ["Fecha", "Operacion", "Estado", "Archivo", "Tamano", "Mensaje"]
        self.table_history.setColumnCount(len(headers))
        self.table_history.setHorizontalHeaderLabels(headers)
        self.table_history.setRowCount(len(history))
        for row_idx, item_data in enumerate(history):
            values = [
                item_data.get("fecha_texto", ""),
                item_data.get("operacion", ""),
                item_data.get("estado", ""),
                os.path.basename(str(item_data.get("archivo") or "")),
                item_data.get("tamano_texto", ""),
                item_data.get("mensaje", ""),
            ]
            for col_idx, value in enumerate(values):
                self.table_history.setItem(row_idx, col_idx, QTableWidgetItem(str(value or "")))
        self.table_history.resizeColumnsToContents()
        self.table_history.horizontalHeader().setStretchLastSection(True)

    def refresh(self):
        try:
            folder = resolver_carpeta_respaldos_bd(crear=True)
            self.lbl_folder.setText(f"Carpeta local: {folder}\nBase de datos: {DB_NAME}")
            self._fill_files_table(listar_respaldos_bd(folder))
            try:
                self._fill_history_table(obtener_historial_respaldos_bd())
            except Exception:
                logger.exception("No se pudo cargar historial de respaldos")
                self._fill_history_table([])
            self._info("Respaldos actualizados.")
        except Exception as exc:
            show_error(self, "Error al cargar respaldos", str(exc))

    def create_backup(self):
        self._run_maintenance_task(
            "Creando respaldo de base de datos...",
            crear_respaldo_manual_bd,
            lambda result: QMessageBox.information(
                self,
                "Respaldo creado",
                f"Archivo guardado en:\n{result['ruta']}",
            ),
            "No se pudo crear el respaldo",
        )

    def restore_backup(self):
        folder = resolver_carpeta_respaldos_bd(crear=True)
        selected = self._selected_backup_path() or folder
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Seleccionar respaldo",
            selected,
            "Respaldos SQL Server (*.bak)",
        )
        if not path:
            return
        detail = (
            f"Base actual: {DB_NAME}\n"
            f"Archivo: {path}\n\n"
            "Se reemplazaran los datos actuales por los del respaldo seleccionado."
        )
        if not confirm_action(self, "restaurar este respaldo", detail):
            return
        if not self._confirm_admin_password("restaurar la base de datos"):
            return
        self._run_maintenance_task(
            "Restaurando base de datos...",
            lambda: restaurar_respaldo_bd(path),
            lambda result: QMessageBox.information(
                self,
                "Base restaurada",
                f"Restauracion completada desde:\n{result['ruta']}",
            ),
            "No se pudo restaurar",
        )

    def open_folder(self):
        try:
            folder = abrir_carpeta_respaldos_bd()
            self._info(f"Carpeta abierta: {folder}")
            self.refresh()
        except Exception as exc:
            show_error(self, "No se pudo abrir la carpeta", str(exc))

    def install_automatic_backup(self):
        if not confirm_action(self, "activar el respaldo automatico semanal", "Horario: lunes a las 12:00 a. m."):
            return
        self._set_busy(True)
        try:
            result = instalar_tarea_respaldo_automatico()
            QMessageBox.information(
                self,
                "Respaldo automatico activado",
                f"Tarea: {result['nombre']}\nHorario: {result['horario']}",
            )
            self._info("Respaldo automatico semanal activado.")
        except Exception as exc:
            show_error(self, "No se pudo activar el respaldo automatico", str(exc))
        finally:
            self._set_busy(False)


class LoginWindow(QWidget):
    """Ventana de inicio de sesión y autenticación."""
    def __init__(self):
        """Inicializa la clase `LoginWindow`, sus widgets, señales y estado base."""
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.setFixedSize(460, 540)
        self.setStyleSheet(STYLE)
        _pix_icon = _get_logo_pixmap()
        if _pix_icon and not _pix_icon.isNull():
            self.setWindowIcon(QIcon(_pix_icon))

        self.intentos = 0
        layout = QVBoxLayout()
        layout.setContentsMargins(22, 18, 22, 22)
        layout.setSpacing(10)

        logo = build_logo_label(height=220, width=220)

        self.user = QLineEdit()
        self.user.setPlaceholderText("👤 Usuario")

        self.password = QLineEdit()
        self.password.setPlaceholderText("🔒 Contraseña")
        self.password.setEchoMode(QLineEdit.Password)

        btn = QPushButton("🔑 Iniciar Sesión")
        btn.setObjectName("mainButton")
        btn.clicked.connect(self.login)
        btn.setDefault(True)
        btn.setAutoDefault(True)

        self.user.returnPressed.connect(self.login)
        self.password.returnPressed.connect(self.login)

        btn_reg = QPushButton("📝 ¿No tienes cuenta? Regístrate")
        btn_reg.clicked.connect(self.open_register)

        layout.addWidget(logo, 0, Qt.AlignHCenter)
        layout.addSpacing(6)
        layout.addWidget(self.user)
        layout.addWidget(self.password)
        layout.addWidget(btn)
        layout.addWidget(btn_reg)
        layout.addStretch(1)
        self.setLayout(layout)
        QTimer.singleShot(0, lambda: center_window_on_screen(self))

    def open_register(self):
        """Implementa la operación `open_register` dentro de la clase `LoginWindow`."""
        self.reg_window = RegisterWindow()
        self.reg_window.show()
        self.reg_window.raise_()
        self.reg_window.activateWindow()

    def login(self):
        """Valida credenciales y abre el panel correspondiente según el rol del empleado."""
        usuario = self.user.text().strip()
        contraseña = self.password.text()

        try:
            auth = validar_login_bd(usuario, contraseña)
        except Exception as e:
            show_error(self, "Error BD ❌", f"No se pudo conectar a SQL Server.\n\nDetalle:\n{e}")
            return

        if auth:
            if auth["rol"] == "DUENO":
                self.window = AdminPanel(auth)
            else:
                self.window = EmpleadoPanel(auth)
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()
            QTimer.singleShot(0, lambda w=self.window: fit_window_to_screen(w, width_ratio=0.94, height_ratio=0.92, min_width=1120, min_height=720))
            self.close()
            return

        self.intentos += 1
        show_warn(self, "Credenciales incorrectas ❌", f"Usuario o contraseña incorrectos.\nIntento {self.intentos} de 3")
        if self.intentos >= 3:
            show_error(self, "Acceso bloqueado 🚫", "Has superado los 3 intentos permitidos.\nEl sistema se cerrará.")
            sys.exit()


# =====================================================================================
# PANEL ADMINISTRADOR
# =====================================================================================
class AdminPanel(QMainWindow):
    """Panel principal para administradores con acceso completo a módulos y catálogos."""
    def __init__(self, auth: Dict[str, Any]):
        """Inicializa la clase `AdminPanel`, sus widgets, señales y estado base."""
        super().__init__()
        self.auth = auth
        self.id_empleado = auth["id_empleado"]
        self.nombre_empleado = auth["nombre"]

        self.setWindowTitle(f"👑 {APP_TITLE}")
        self.resize(1400, 820)
        self.setStyleSheet(STYLE)
        _pix_icon = _get_logo_pixmap()
        if _pix_icon and not _pix_icon.isNull():
            self.setWindowIcon(QIcon(_pix_icon))

        main_widget = QWidget()
        main_layout = QHBoxLayout()

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(240)
        sidebar_layout = QVBoxLayout()
        sidebar_layout.setContentsMargins(12, 14, 12, 14)
        sidebar_layout.setSpacing(10)

        self.btn_dashboard = QPushButton("📊 Panel principal")
        self.btn_reportes = QPushButton("📈 Reportes")
        self.btn_corte = QPushButton("🏪 Corte de Caja")
        self.btn_ajustes = QPushButton("🛠 Ajuste Inventario")
        self.btn_ventas = QPushButton("💰 Ventas")
        self.btn_compras = QPushButton("🛒 Compras")
        self.btn_inventario = QPushButton("📦 Inventario")
        self.btn_movs = QPushButton("🔁 Mov. Inventario")
        self.btn_respaldos = QPushButton("Respaldos BD")
        self.btn_respaldos.setIcon(self.style().standardIcon(QStyle.SP_DriveHDIcon))
        self.btn_respaldos.setIconSize(QSize(18, 18))

        for b in [self.btn_dashboard, self.btn_reportes, self.btn_corte, self.btn_ajustes, self.btn_ventas, self.btn_compras, self.btn_inventario, self.btn_movs, self.btn_respaldos]:
            b.clicked.connect(self.change_page)
            sidebar_layout.addWidget(b)

        btn_productos = QPushButton("🧺 Productos")
        menu_productos = QMenu(self)
        menu_productos.addAction("📋 Ver productos", lambda: self.menu_action("Ver Productos"))
        menu_productos.addAction("➕ Agregar producto", lambda: self.menu_action("Agregar Producto"))
        menu_productos.addAction("✏ Editar producto", lambda: self.menu_action("Modificar Producto"))
        menu_productos.addAction("🗑 Eliminar producto", lambda: self.menu_action("Eliminar Producto"))
        menu_productos.addSeparator()
        menu_productos.addAction("📂 Productos desactivados", lambda: self.menu_action("Ver Productos Desactivados"))
        menu_productos.addAction("♻ Reactivar producto", lambda: self.menu_action("Reactivar Producto"))
        btn_productos.setMenu(menu_productos)
        sidebar_layout.addWidget(btn_productos)

        btn_categorias = QPushButton("🗂 Categorías")
        menu_cat = QMenu(self)
        menu_cat.addAction("📋 Ver categorías", lambda: self.menu_action("Ver Categorías"))
        menu_cat.addAction("➕ Agregar categoría", lambda: self.menu_action("Agregar Categoría"))
        menu_cat.addAction("✏ Editar categoría", lambda: self.menu_action("Modificar Categoría"))
        menu_cat.addAction("🗑 Eliminar categoría", lambda: self.menu_action("Eliminar Categoría"))
        menu_cat.addSeparator()
        menu_cat.addAction("📂 Categorías desactivadas", lambda: self.menu_action("Ver Categorías Desactivadas"))
        menu_cat.addAction("♻ Reactivar categoría", lambda: self.menu_action("Reactivar Categoría"))
        btn_categorias.setMenu(menu_cat)
        sidebar_layout.addWidget(btn_categorias)

        btn_clientes = QPushButton("👥 Clientes")
        menu_clientes = QMenu(self)
        menu_clientes.addAction("📋 Ver clientes", lambda: self.menu_action("Ver Clientes"))
        menu_clientes.addAction("➕ Crear cliente", lambda: self.menu_action("Agregar Cliente"))
        menu_clientes.addAction("✏ Editar cliente", lambda: self.menu_action("Modificar Cliente"))
        menu_clientes.addAction("🗑 Eliminar cliente", lambda: self.menu_action("Eliminar Cliente"))
        menu_clientes.addSeparator()
        menu_clientes.addAction("🧾 Historial de compras por cliente", lambda: self.menu_action("Historial Cliente"))
        menu_clientes.addSeparator()
        menu_clientes.addAction("📂 Clientes desactivados", lambda: self.menu_action("Ver Clientes Desactivados"))
        menu_clientes.addAction("♻ Reactivar cliente", lambda: self.menu_action("Reactivar Cliente"))
        btn_clientes.setMenu(menu_clientes)
        sidebar_layout.addWidget(btn_clientes)

        btn_prov = QPushButton("🚚 Proveedores")
        menu_prov = QMenu(self)
        menu_prov.addAction("📋 Ver proveedores", lambda: self.menu_action("Ver Proveedores"))
        menu_prov.addAction("➕ Crear proveedor", lambda: self.menu_action("Agregar Proveedor"))
        menu_prov.addAction("✏ Editar proveedor", lambda: self.menu_action("Modificar Proveedor"))
        menu_prov.addAction("🗑 Eliminar proveedor", lambda: self.menu_action("Eliminar Proveedor"))
        menu_prov.addSeparator()
        menu_prov.addAction("📂 Proveedores desactivados", lambda: self.menu_action("Ver Proveedores Desactivados"))
        menu_prov.addAction("♻ Reactivar proveedor", lambda: self.menu_action("Reactivar Proveedor"))
        btn_prov.setMenu(menu_prov)
        sidebar_layout.addWidget(btn_prov)

        btn_promo = QPushButton("🏷 Promociones")
        menu_promo = QMenu(self)
        menu_promo.addAction("📋 Ver promociones", lambda: self.menu_action("Ver Promociones"))
        menu_promo.addAction("➕ Crear promoción", lambda: self.menu_action("Crear Promoción"))
        menu_promo.addAction("✏ Editar promoción", lambda: self.menu_action("Modificar Promoción"))
        menu_promo.addAction("🗑 Eliminar promoción", lambda: self.menu_action("Borrar Promoción"))
        menu_promo.addSeparator()
        menu_promo.addAction("📂 Promociones desactivadas", lambda: self.menu_action("Ver Promociones Desactivadas"))
        menu_promo.addAction("♻ Reactivar promoción", lambda: self.menu_action("Reactivar Promoción"))
        btn_promo.setMenu(menu_promo)
        sidebar_layout.addWidget(btn_promo)

        btn_emp = QPushButton("👤 Empleados")
        menu_emp = QMenu(self)
        menu_emp.addAction("📋 Ver empleados", lambda: self.menu_action("Ver Empleados"))
        menu_emp.addAction("➕ Crear empleado", lambda: self.menu_action("Agregar Empleado"))
        menu_emp.addAction("✏ Editar empleado", lambda: self.menu_action("Modificar Empleado"))
        menu_emp.addAction("🗑 Eliminar empleado", lambda: self.menu_action("Eliminar Empleado"))
        menu_emp.addSeparator()
        menu_emp.addAction("📂 Empleados desactivados", lambda: self.menu_action("Ver Empleados Desactivados"))
        menu_emp.addAction("♻ Reactivar empleado", lambda: self.menu_action("Reactivar Empleado"))
        btn_emp.setMenu(menu_emp)
        sidebar_layout.addWidget(btn_emp)

        sidebar_layout.addStretch()

        logout_btn = QPushButton("🚪 Cerrar Sesión")
        logout_btn.setObjectName("logoutButton")
        logout_btn.clicked.connect(self.logout)
        sidebar_layout.addWidget(logout_btn)
        sidebar.setLayout(sidebar_layout)

        content_wrap = QVBoxLayout()
        self.stack = AdaptiveStackedWidget()
        self.status = StatusBarLite()
        self.table_view = TableView()
        self.form_view = FormView()
        self.purchase_view = PurchaseCreateView(status=self.status, id_empleado=self.id_empleado, defer_load=True)
        self.sales_view = SalesView(status=self.status, id_empleado=self.id_empleado, cashier_name=self.nombre_empleado, defer_load=True)
        self.inventory_view = InventoryView(status=self.status, defer_load=True)
        self.movement_view = MovementView(status=self.status, defer_load=True)
        self.dashboard_view = DashboardView(
            status=self.status,
            goto_inventory_low=self.go_inventory_low,
            goto_inventory_out=self.go_inventory_out,
            goto_sales_today=self.go_sales_today,
            defer_load=True
        )
        self.reports_view = ReportsView(status=self.status, defer_load=True)
        self.cash_view = CashClosureView(self.id_empleado, status=self.status, defer_load=True)
        self.adjust_view = InventoryAdjustmentView(self.id_empleado, status=self.status, defer_load=True)
        self.backup_view = BackupManagementView(self.auth, status=self.status)

        for w in [self.dashboard_view, self.reports_view, self.cash_view, self.adjust_view, self.backup_view, self.table_view, self.form_view, self.purchase_view, self.sales_view, self.inventory_view, self.movement_view]:
            w.setMinimumSize(0, 0)
            w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.stack.addWidget(w)

        content_wrap.addWidget(self.stack)
        content_wrap.addWidget(self.status)
        content_container = QWidget(); content_container.setLayout(content_wrap)

        main_layout.addWidget(sidebar)
        main_layout.addWidget(content_container)
        main_widget.setLayout(main_layout)
        self.setCentralWidget(main_widget)
        self.stack.setCurrentIndex(0)
        QTimer.singleShot(0, lambda: fit_window_to_screen(self, width_ratio=0.94, height_ratio=0.92, min_width=1180, min_height=760))
        QTimer.singleShot(0, self.dashboard_view.refresh)

    def go_inventory_low(self):
        """Implementa la operación `go_inventory_low` dentro de la clase `AdminPanel`."""
        self.stack.setCurrentWidget(self.inventory_view)
        self.inventory_view.set_stock_filter("LOW")

    def go_inventory_out(self):
        self.stack.setCurrentWidget(self.inventory_view)
        self.inventory_view.set_stock_filter("OUT")

    def go_sales_today(self):
        self.stack.setCurrentWidget(self.sales_view)
        today = QDate.currentDate()
        self.sales_view.date_from.setDate(today)
        self.sales_view.date_to.setDate(today)
        self.sales_view.refresh_all()

    def change_page(self):
        """Cambia la vista central al módulo seleccionado desde el menú lateral."""
        text = self.sender().text()
        try:
            if "Panel" in text:
                self.stack.setCurrentWidget(self.dashboard_view)
                self.dashboard_view.refresh()
            elif "Reportes" in text:
                self.stack.setCurrentWidget(self.reports_view)
                self.reports_view.refresh()
            elif "Corte" in text:
                self.stack.setCurrentWidget(self.cash_view)
                self.cash_view.refresh()
            elif "Ajuste" in text:
                self.stack.setCurrentWidget(self.adjust_view)
                self.adjust_view.refresh()
            elif "Ventas" in text:
                self.stack.setCurrentWidget(self.sales_view)
                self.sales_view.refresh_all()
            elif "Compras" in text:
                self.stack.setCurrentWidget(self.purchase_view)
                self.purchase_view.refresh()
            elif "Inventario" in text and "Mov" not in text:
                self.stack.setCurrentWidget(self.inventory_view)
                self.inventory_view.refresh()
            elif "Respaldos" in text:
                self.stack.setCurrentWidget(self.backup_view)
                self.backup_view.refresh()
            elif "Mov." in text:
                self.stack.setCurrentWidget(self.movement_view)
                self.movement_view.refresh()
        except Exception as e:
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))


    def _confirm_delete(self, title: str, detail: str) -> bool:
        """Implementa la operación `_confirm_delete` dentro de la clase `AdminPanel`."""
        text = str(detail or "").strip()
        joined = f"{title or ''} {text}".casefold()
        if "reactivar" in joined:
            action = "reactivar este registro"
        elif "eliminar" in joined or "borrar" in joined:
            action = "eliminar este registro"
        else:
            action = "continuar con esta acción"
        clean_detail = text
        if clean_detail.casefold().startswith("¿seguro que deseas"):
            parts = clean_detail.split("\n\n", 1)
            clean_detail = parts[1].strip() if len(parts) > 1 else ""
            clean_detail = clean_detail.strip("¿? ")
            clean_detail = f"Registro: {clean_detail}" if clean_detail else ""
        return confirm_action(self, action, clean_detail or None)

    def _pick_record_from_query(self, title: str, sql: str, params=()):
        """Implementa la operación `_pick_record_from_query` dentro de la clase `AdminPanel`."""
        cols, rows = db_fetchall(sql, params)
        if not rows:
            show_warn(self, "Sin registros", "No hay registros para seleccionar.")
            return None
        dlg = RecordPickerDialog(title, cols, rows, self)
        if dlg.exec_() == QDialog.Accepted:
            return dlg.selected_record()
        return None

    def _load_product_items(self) -> List[Tuple[str, Any]]:
        """Implementa la operación `_load_product_items` dentro de la clase `AdminPanel`."""
        _, rows = db_fetchall("SELECT id_producto, nombre FROM dbo.producto WHERE activo=1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;")
        items = [("— Selecciona producto —", None)]
        for r in rows:
            items.append((f"{r[1]} (ID {r[0]})", int(r[0])))
        return items

    def _load_categoria_items(self) -> List[Tuple[str, Any]]:
        """Implementa la operación `_load_categoria_items` dentro de la clase `AdminPanel`."""
        items = [("— Selecciona categoría —", None)]
        try:
            _, rows = db_fetchall("SELECT id_categoria, nombre FROM dbo.categoria WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;")
            for r in rows:
                items.append((str(r[1]), int(r[0])))
        except Exception:
            logger.exception("No se pudo cargar catálogo de categorías")
        return items

    def _load_proveedor_items(self) -> List[Tuple[str, Any]]:
        """Implementa la operación `_load_proveedor_items` dentro de la clase `AdminPanel`."""
        items = [("— Sin proveedor principal —", None)]
        try:
            _, rows = db_fetchall("SELECT id_proveedor, nombre FROM dbo.proveedor WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0 ORDER BY nombre;")
            for r in rows:
                items.append((str(r[1]), int(r[0])))
        except Exception:
            logger.exception("No se pudo cargar catálogo de proveedores")
        return items


    def _insert_product_auto(self, vals: Dict[str, Any]) -> int:
        """Implementa la operación `_insert_product_auto` dentro de la clase `AdminPanel`."""
        with get_db_cursor(commit=True) as (_, cur):
            ident_row = None
            try:
                cur.execute("SELECT COLUMNPROPERTY(OBJECT_ID('dbo.producto'),'id_producto','IsIdentity');")
                ident_row = cur.fetchone()
            except Exception:
                logger.exception("No se pudo detectar si id_producto es identity")
            is_identity = bool(ident_row and ident_row[0] == 1)

            common = (
                vals['nombre'].strip(),
                vals.get('codigo_barras') or None,
                vals.get('marca') or None,
                int(vals['id_categoria']) if vals.get('id_categoria') is not None else None,
                float(vals['precio_compra'] or 0),
                float(vals['precio_venta']),
                int(round(float(vals['stock']))),
                int(vals['activo']),
                vals['unidad_medida'],
                float(vals.get('stock_minimo', 0)),
                float(vals.get('stock_maximo')) if vals.get('stock_maximo') not in (None, '') else None,
                vals.get('ubicacion') or None,
                vals.get('contenido_neto') or None,
                float(vals.get('costo_promedio', vals.get('precio_compra', 0)) or 0),
                vals.get('fecha_caducidad') or None,
                int(vals['id_proveedor_principal']) if vals.get('id_proveedor_principal') is not None else None,
            )

            if is_identity:
                cur.execute("""
                    INSERT INTO dbo.producto(
                        nombre, codigo_barras, marca, id_categoria, precio_compra, precio_venta, stock, activo, unidad_medida,
                        stock_minimo, stock_maximo, ubicacion, contenido_neto, costo_promedio, fecha_caducidad, id_proveedor_principal
                    )
                    OUTPUT INSERTED.id_producto
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, common)
                if not _advance_to_resultset(cur):
                    raise RuntimeError("No se pudo recuperar el ID del producto insertado.")
                row = cur.fetchone()
                return safe_int(row[0] if row else 0)

            cur.execute("SELECT ISNULL(MAX(id_producto),0)+1 FROM dbo.producto;")
            row = cur.fetchone()
            next_id = safe_int(row[0] if row else 1, 1)
            cur.execute("""
                INSERT INTO dbo.producto(
                    id_producto, nombre, codigo_barras, marca, id_categoria, precio_compra, precio_venta, stock, activo, unidad_medida,
                    stock_minimo, stock_maximo, ubicacion, contenido_neto, costo_promedio, fecha_caducidad, id_proveedor_principal
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """, (next_id,) + common)
            return next_id


    def _apply_promocion_detalle(self, id_promocion: int, aplica_todos: bool, id_producto: Optional[int], cantidad_min: int = 1):
        """Implementa la operación `_apply_promocion_detalle` dentro de la clase `AdminPanel`."""
        db_execute("DELETE FROM dbo.promocion_detalle WHERE id_promocion=?;", (int(id_promocion),))
        if aplica_todos:
            db_execute("""
                INSERT INTO dbo.promocion_detalle (id_promocion, id_producto, cantidad_min)
                SELECT ?, id_producto, ?
                FROM dbo.producto
                WHERE activo = 1 AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;
            """, (int(id_promocion), int(cantidad_min)))
            return
        if id_producto is None:
            raise ValueError("Debes seleccionar un producto o marcar 'Aplicar a todos'.")
        db_execute("""
            INSERT INTO dbo.promocion_detalle (id_promocion, id_producto, cantidad_min)
            VALUES(?, ?, ?);
        """, (int(id_promocion), int(id_producto), int(cantidad_min)))

    def menu_action(self, action: str):
        """Implementa la operación `menu_action` dentro de la clase `AdminPanel`."""
        try:
            if action == "Ver Categorías":
                cols, rows = db_fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_categoria AS _id_categoria_real, nombre
                    FROM dbo.categoria
                    WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🗂 Categorías", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Categorías actualizadas.")
                return

            if action == "Ver Categorías Desactivadas":
                cols, rows = db_fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_categoria AS _id_categoria_real, nombre
                    FROM dbo.categoria
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🗂 Categorías desactivadas", cols, rows)
                self.table_view.configure_action("♻ Reactivar seleccionado", lambda: self._reactivate_selected_from_table(
                    mode_name="categoría",
                    id_key="_id_categoria_real",
                    name_key="nombre",
                    reactivate_sql="UPDATE dbo.categoria SET eliminado=0, id_estatus=1 WHERE id_categoria=?;",
                    refresh_action="Ver Categorías Desactivadas"
                ))
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Categorías desactivadas actualizadas.")
                return

            if action == "Ver Productos":
                cols, rows = db_fetchall("""
                    SELECT TOP 1000
                        p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
                        c.nombre AS categoria, p.precio_compra, p.precio_venta, p.stock, p.activo
                    FROM dbo.producto p
                    LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
                    WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
                    ORDER BY p.id_producto;
                """)
                self.table_view.set_data("🧺 Productos", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Productos actualizados.")
                return

            if action == "Ver Productos Desactivados":
                cols, rows = db_fetchall("""
                    SELECT TOP 1000
                        p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
                        c.nombre AS categoria, p.precio_compra, p.precio_venta, p.stock, p.activo
                    FROM dbo.producto p
                    LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
                    WHERE ISNULL(p.id_estatus,1)=2 OR ISNULL(p.eliminado,0)=1
                    ORDER BY p.id_producto;
                """)
                self.table_view.set_data("🧺 Productos desactivados", cols, rows)
                self.table_view.configure_action("♻ Reactivar seleccionado", lambda: self._reactivate_selected_from_table(
                    mode_name="producto",
                    id_key="id_producto",
                    name_key="nombre",
                    reactivate_sql="UPDATE dbo.producto SET eliminado=0, id_estatus=1, activo=1, actualizado_en=SYSDATETIME() WHERE id_producto=?;",
                    refresh_action="Ver Productos Desactivados"
                ))
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Productos desactivados actualizados.")
                return

            if action == "Ver Clientes":
                cols, rows = db_fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
                        c.id_cliente AS _id_cliente_real,
                        c.nombre, c.telefono, c.creado_en, c.actualizado_en, e.nombre AS estatus
                    FROM dbo.cliente c
                    LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
                    WHERE ISNULL(c.id_estatus,1)=1 AND ISNULL(c.eliminado,0)=0
                    ORDER BY c.nombre;
                """)
                self.table_view.set_data("👥 Clientes", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Clientes actualizado.")
                return

            if action == "Historial Cliente":
                # 1) Elegir cliente
                record = self._pick_record_from_query(
                    "Seleccionar cliente",
                    """
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY nombre) AS folio,
                        id_cliente AS _id_cliente_real,
                        nombre, telefono
                    FROM dbo.cliente
                    WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
                    ORDER BY nombre;
                    """
                )
                if not record:
                    return
                id_cli = int(record["_id_cliente_real"])
                nombre_cli = str(record.get("nombre", ""))

                # 2) Cargar ventas del cliente
                cols, rows = db_fetchall("""
                    SELECT
                        ROW_NUMBER() OVER (ORDER BY v.fecha DESC) AS N,
                        v.id_venta AS _id_venta_real,
                        CONVERT(VARCHAR(10), v.fecha, 23) AS fecha,
                        CONVERT(VARCHAR(8), v.fecha, 108) AS hora,
                        v.total,
                        ISNULL(v.metodo_pago, 'N/D') AS metodo_pago,
                        CASE
                            WHEN v.pago_recibido IS NOT NULL THEN v.pago_recibido
                            WHEN UPPER(ISNULL(v.metodo_pago,'')) = 'EFECTIVO' THEN NULL
                            ELSE v.total
                        END AS pago_recibido,
                        CASE
                            WHEN v.cambio IS NOT NULL THEN v.cambio
                            WHEN UPPER(ISNULL(v.metodo_pago,'')) = 'EFECTIVO' THEN NULL
                            ELSE 0
                        END AS cambio,
                        e.nombre AS empleado
                    FROM dbo.venta v
                    LEFT JOIN dbo.empleado e ON e.id_empleado = v.id_empleado
                    WHERE v.id_cliente = ?
                    ORDER BY v.fecha DESC;
                """, (id_cli,))

                self.table_view.set_data(
                    f"🧾 Historial de ventas — {nombre_cli}",
                    cols, rows
                )
                # Botón para ver ticket completo de la venta seleccionada
                def _ver_detalle_venta_cliente():
                    """Documenta la función `_ver_detalle_venta_cliente` dentro del flujo general del sistema."""
                    id_venta = selected_row_id(self.table_view.table, "_id_venta_real")
                    if id_venta is None:
                        show_warn(self, "Selecciona una venta", "Selecciona una fila de la tabla.")
                        return
                    open_sale_ticket_dialog(self, int(id_venta), title=f"Ticket de {nombre_cli} — venta #{id_venta}")

                self.table_view.configure_action("🧾 Ver ticket", _ver_detalle_venta_cliente)
                self.stack.setCurrentWidget(self.table_view)
                if not rows:
                    self.status.info(f"{nombre_cli} no tiene ventas registradas.")
                else:
                    self.status.info(f"{len(rows)} venta(s) encontrada(s) para {nombre_cli}.")
                return

            if action == "Ver Proveedores":
                cols, rows = db_fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                        p.id_proveedor AS _id_proveedor_real,
                        p.nombre, p.telefono, p.creado_en, p.actualizado_en, e.nombre AS estatus
                    FROM dbo.proveedor p
                    LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
                    WHERE ISNULL(p.id_estatus,1)=1 AND ISNULL(p.eliminado,0)=0
                    ORDER BY p.nombre;
                """)
                self.table_view.set_data("🚚 Proveedores", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Proveedores actualizado.")
                return

            if action == "Ver Promociones":
                cols, rows = db_fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa, creado_en, actualizado_en
                    FROM dbo.promocion
                    WHERE ISNULL(eliminado,0)=0
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🏷 Promociones", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Promociones actualizado.")
                return

            if action == "Ver Empleados":
                cols, rows = db_fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio, emp.id_empleado AS _id_empleado_real, emp.nombre, emp.usuario, emp.rol,
                        emp.puede_ver_productos, emp.puede_ver_stock, emp.puede_ver_ventas,
                        emp.puede_crear_ventas, emp.puede_crear_compras,
                        emp.puede_editar_inventario, emp.puede_gestionar_promociones, emp.puede_gestionar_empleados,
                        ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
                        ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
                        ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
                        emp.creado_en, emp.actualizado_en, e.nombre AS estatus
                    FROM dbo.empleado emp
                    LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
                    WHERE ISNULL(emp.id_estatus,1)=1 AND ISNULL(emp.eliminado,0)=0
                    ORDER BY emp.nombre;
                """)
                self.table_view.set_data("👤 Empleados", cols, rows)
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Empleados actualizado.")
                return

            if action == "Ver Clientes Desactivados":
                cols, rows = db_fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
                        c.id_cliente AS _id_cliente_real,
                        c.nombre, c.telefono, c.creado_en, c.actualizado_en, e.nombre AS estatus
                    FROM dbo.cliente c
                    LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
                    WHERE ISNULL(c.id_estatus,1)=2 OR ISNULL(c.eliminado,0)=1
                    ORDER BY c.nombre;
                """)
                self.table_view.set_data("👥 Clientes desactivados", cols, rows)
                self.table_view.configure_action("♻ Reactivar seleccionado", lambda: self._reactivate_selected_from_table(
                    mode_name="cliente",
                    id_key="_id_cliente_real",
                    name_key="nombre",
                    reactivate_sql="UPDATE dbo.cliente SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_cliente=?;",
                    refresh_action="Ver Clientes Desactivados"
                ))
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Clientes desactivados actualizados.")
                return

            if action == "Ver Proveedores Desactivados":
                cols, rows = db_fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
                        p.id_proveedor AS _id_proveedor_real,
                        p.nombre, p.telefono, p.creado_en, p.actualizado_en, e.nombre AS estatus
                    FROM dbo.proveedor p
                    LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
                    WHERE ISNULL(p.id_estatus,1)=2 OR ISNULL(p.eliminado,0)=1
                    ORDER BY p.nombre;
                """)
                self.table_view.set_data("🚚 Proveedores desactivados", cols, rows)
                self.table_view.configure_action("♻ Reactivar seleccionado", lambda: self._reactivate_selected_from_table(
                    mode_name="proveedor",
                    id_key="_id_proveedor_real",
                    name_key="nombre",
                    reactivate_sql="UPDATE dbo.proveedor SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;",
                    refresh_action="Ver Proveedores Desactivados"
                ))
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Proveedores desactivados actualizados.")
                return

            if action == "Ver Empleados Desactivados":
                cols, rows = db_fetchall("""
                    SELECT TOP 500
                        ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio, emp.id_empleado AS _id_empleado_real, emp.nombre, emp.usuario, emp.rol,
                        emp.puede_ver_productos, emp.puede_ver_stock, emp.puede_ver_ventas,
                        emp.puede_crear_ventas, emp.puede_crear_compras,
                        emp.puede_editar_inventario, emp.puede_gestionar_promociones, emp.puede_gestionar_empleados,
                        ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
                        ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
                        ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
                        emp.creado_en, emp.actualizado_en, e.nombre AS estatus
                    FROM dbo.empleado emp
                    LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
                    WHERE ISNULL(emp.id_estatus,1)=2 OR ISNULL(emp.eliminado,0)=1
                    ORDER BY emp.nombre;
                """)
                self.table_view.set_data("👤 Empleados desactivados", cols, rows)
                self.table_view.configure_action("♻ Reactivar seleccionado", lambda: self._reactivate_selected_from_table(
                    mode_name="empleado",
                    id_key="_id_empleado_real",
                    name_key="nombre",
                    reactivate_sql="UPDATE dbo.empleado SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_empleado=?;",
                    refresh_action="Ver Empleados Desactivados"
                ))
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Empleados desactivados actualizados.")
                return

            if action == "Ver Promociones Desactivadas":
                cols, rows = db_fetchall("""
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa, creado_en, actualizado_en
                    FROM dbo.promocion
                    WHERE ISNULL(eliminado,0)=1 OR ISNULL(id_estatus,1)=2 OR ISNULL(activa,1)=0
                    ORDER BY nombre;
                """)
                self.table_view.set_data("🏷 Promociones desactivadas", cols, rows)
                self.table_view.configure_action("♻ Reactivar seleccionado", lambda: self._reactivate_selected_from_table(
                    mode_name="promoción",
                    id_key="_id_promocion_real",
                    name_key="nombre",
                    reactivate_sql="UPDATE dbo.promocion SET eliminado=0, id_estatus=1, activa=1, actualizado_en=SYSDATETIME() WHERE id_promocion=?;",
                    refresh_action="Ver Promociones Desactivadas"
                ))
                self.stack.setCurrentWidget(self.table_view)
                self.status.info("Promociones desactivadas actualizadas.")
                return

            if action == "Reactivar Producto":
                record = self._pick_record_from_query(
                    "Seleccionar producto desactivado",
                    """
                    SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca, stock
                    FROM dbo.producto
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                    """
                )
                if record:
                    pid = int(record["id_producto"])
                    nombre = str(record.get("nombre") or "producto")
                    if self._confirm_delete("Confirmar reactivación", f"¿Seguro que deseas reactivar este producto?\n\n{nombre}"):
                        db_execute("UPDATE dbo.producto SET eliminado=0, id_estatus=1, activo=1, actualizado_en=SYSDATETIME() WHERE id_producto=?;", (pid,))
                        self.status.info("Producto reactivado correctamente.")
                        self.menu_action("Ver Productos Desactivados")
                return

            if action == "Reactivar Cliente":
                record = self._pick_record_from_query(
                    "Seleccionar cliente desactivado",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_cliente AS _id_cliente_real, nombre, telefono
                    FROM dbo.cliente
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                    """
                )
                if record:
                    cid = int(record["_id_cliente_real"])
                    nombre = str(record.get("nombre") or "cliente")
                    if self._confirm_delete("Confirmar reactivación", f"¿Seguro que deseas reactivar este cliente?\n\n{nombre}"):
                        db_execute("UPDATE dbo.cliente SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_cliente=?;", (cid,))
                        self.status.info("Cliente reactivado correctamente.")
                        self.menu_action("Ver Clientes Desactivados")
                return

            if action == "Reactivar Proveedor":
                record = self._pick_record_from_query(
                    "Seleccionar proveedor desactivado",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_proveedor AS _id_proveedor_real, nombre, telefono
                    FROM dbo.proveedor
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                    """
                )
                if record:
                    pid = int(record["_id_proveedor_real"])
                    nombre = str(record.get("nombre") or "proveedor")
                    if self._confirm_delete("Confirmar reactivación", f"¿Seguro que deseas reactivar este proveedor?\n\n{nombre}"):
                        db_execute("UPDATE dbo.proveedor SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;", (pid,))
                        self.status.info("Proveedor reactivado correctamente.")
                        self.menu_action("Ver Proveedores Desactivados")
                return

            if action == "Reactivar Empleado":
                record = self._pick_record_from_query(
                    "Seleccionar empleado desactivado",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_empleado AS _id_empleado_real, nombre, usuario, rol
                    FROM dbo.empleado
                    WHERE ISNULL(id_estatus,1)=2 OR ISNULL(eliminado,0)=1
                    ORDER BY nombre;
                    """
                )
                if record:
                    eid = int(record["_id_empleado_real"])
                    nombre = str(record.get("nombre") or "empleado")
                    if self._confirm_delete("Confirmar reactivación", f"¿Seguro que deseas reactivar este empleado?\n\n{nombre}"):
                        db_execute("UPDATE dbo.empleado SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_empleado=?;", (eid,))
                        self.status.info("Empleado reactivado correctamente.")
                        self.menu_action("Ver Empleados Desactivados")
                return

            if action == "Reactivar Promoción":
                record = self._pick_record_from_query(
                    "Seleccionar promoción desactivada",
                    """
                    SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa
                    FROM dbo.promocion
                    WHERE ISNULL(eliminado,0)=1 OR ISNULL(id_estatus,1)=2 OR ISNULL(activa,1)=0
                    ORDER BY nombre;
                    """
                )
                if record:
                    prid = int(record["_id_promocion_real"])
                    nombre = str(record.get("nombre") or "promoción")
                    if self._confirm_delete("Confirmar reactivación", f"¿Seguro que deseas reactivar esta promoción?\n\n{nombre}"):
                        db_execute("UPDATE dbo.promocion SET eliminado=0, id_estatus=1, activa=1, actualizado_en=SYSDATETIME() WHERE id_promocion=?;", (prid,))
                        self.status.info("Promoción reactivada correctamente.")
                        self.menu_action("Ver Promociones Desactivadas")
                return

            if action == "Agregar Categoría":
                self._show_categoria_form("create"); return
            if action == "Modificar Categoría":
                self._show_categoria_form("edit"); return
            if action == "Eliminar Categoría":
                self._show_categoria_form("delete"); return
            if action == "Reactivar Categoría":
                self.menu_action("Ver Categorías Desactivadas"); return

            if action == "Agregar Producto":
                self._show_producto_form("create"); return
            if action == "Modificar Producto":
                self._show_producto_form("edit"); return
            if action == "Eliminar Producto":
                self._show_producto_form("delete"); return

            if action == "Agregar Cliente":
                self._show_cliente_form("create"); return
            if action == "Modificar Cliente":
                self._show_cliente_form("edit"); return
            if action == "Eliminar Cliente":
                self._show_cliente_form("delete"); return

            if action == "Agregar Proveedor":
                self._show_proveedor_form("create"); return
            if action == "Modificar Proveedor":
                self._show_proveedor_form("edit"); return
            if action == "Eliminar Proveedor":
                self._show_proveedor_form("delete"); return

            if action == "Crear Promoción":
                self._show_promocion_form("create"); return
            if action == "Modificar Promoción":
                self._show_promocion_form("edit"); return
            if action == "Borrar Promoción":
                self._show_promocion_form("delete"); return

            if action == "Agregar Empleado":
                self._show_empleado_form("create"); return
            if action == "Modificar Empleado":
                self._show_empleado_form("edit"); return
            if action == "Eliminar Empleado":
                self._show_empleado_form("delete"); return

        except Exception as e:
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))


    def _show_categoria_form(self, mode: str):
        """Implementa la operación `_show_categoria_form` dentro de la clase `AdminPanel`."""
        self.form_view.clear_fields()
        self.form_view.title.setText({"create": "🗂 Agregar categoría", "edit": "🗂 Editar categoría", "delete": "🗂 Eliminar categoría"}[mode])

        if mode == "create":
            self.form_view.add_lineedit("nombre", "Nombre:", "Nombre de la categoría")

            def on_save(vals):
                """Documenta la función `on_save` dentro del flujo general del sistema."""
                try:
                    nombre = vals["nombre"].strip()
                    if nombre == "":
                        show_warn(self, "Dato faltante", "El nombre de la categoría es obligatorio.")
                        return
                    existe = db_fetchone("SELECT TOP 1 1 FROM dbo.categoria WHERE nombre=? AND ISNULL(eliminado,0)=0;", (nombre,))
                    if existe:
                        show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                        return
                    db_execute("INSERT INTO dbo.categoria(nombre) VALUES(?);", (nombre,))
                    self.status.info("Categoría creada.")
                    self.menu_action("Ver Categorías")
                except Exception as e:
                    show_error(self, "Error ❌", str(e))

            self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
            self.stack.setCurrentWidget(self.form_view)
            return

        record = self._pick_record_from_query(
            "Seleccionar categoría",
            """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_categoria AS _id_categoria_real, nombre
            FROM dbo.categoria
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
            """
        )
        if not record:
            return
        cid = int(record["_id_categoria_real"])
        row = db_fetchone("SELECT id_categoria, nombre FROM dbo.categoria WHERE id_categoria=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (cid,))
        if not row:
            show_warn(self, "No existe", "No existe esa categoría.")
            return

        if mode == "delete":
            if not self._confirm_delete("Confirmar eliminación", f"¿Seguro que deseas eliminar la categoría?\n\n{row[1]}"):
                return
            db_execute("UPDATE dbo.categoria SET eliminado=1, id_estatus=2 WHERE id_categoria=?;", (cid,))
            self.status.info("Categoría eliminada lógicamente.")
            self.menu_action("Ver Categorías")
            return

        self.form_view.add_lineedit("nombre", "Nombre:", "Nombre de la categoría", default=row[1] or "")

        def on_save(vals):
            """Documenta la función `on_save` dentro del flujo general del sistema."""
            try:
                nombre = vals["nombre"].strip()
                if nombre == "":
                    show_warn(self, "Dato faltante", "El nombre de la categoría es obligatorio.")
                    return
                existe = db_fetchone("SELECT TOP 1 1 FROM dbo.categoria WHERE nombre=? AND id_categoria<>? AND ISNULL(eliminado,0)=0;", (nombre, cid))
                if existe:
                    show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                    return
                db_execute("UPDATE dbo.categoria SET nombre=? WHERE id_categoria=?;", (nombre, cid))
                self.status.info("Categoría editada.")
                self.menu_action("Ver Categorías")
            except Exception as e:
                show_error(self, "Error ❌", str(e))

        self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
        self.stack.setCurrentWidget(self.form_view)

    def _show_producto_form(self, mode: str):
        """Implementa la operación `_show_producto_form` dentro de la clase `AdminPanel`."""
        self.form_view.clear_fields()
        self.form_view.title.setText({"create": "🧺 Agregar producto", "edit": "🧺 Editar producto", "delete": "🧺 Eliminar producto"}[mode])

        unidad_items = [("pieza", "pieza"), ("granel", "granel")]
        categoria_items = self._load_categoria_items()
        proveedor_items = self._load_proveedor_items()

        if mode == "create":
            self.form_view.add_lineedit("nombre", "Nombre:", "Nombre del producto")
            self.form_view.add_lineedit("codigo_barras", "Código de barras:", "Opcional")
            self.form_view.add_lineedit("marca", "Marca:", "Opcional")
            self.form_view.add_combobox("id_categoria", "Categoría:", categoria_items, None)
            self.form_view.add_combobox("unidad_medida", "Unidad:", unidad_items, "pieza")
            self.form_view.add_spindouble("precio_compra", "Precio compra:", default=0.0, minv=0.0)
            self.form_view.add_spindouble("precio_venta", "Precio venta:", default=0.0, minv=0.0)
            self.form_view.add_spindouble("stock", "Stock inicial:", default=0.0, minv=0.0, decimals=0)
            self.form_view.add_spindouble("stock_minimo", "Stock mínimo:", default=0.0, minv=0.0, decimals=0)
            self.form_view.add_spindouble("stock_maximo", "Stock máximo:", default=0.0, minv=0.0, decimals=0)
            self.form_view.add_lineedit("ubicacion", "Ubicación:", "Opcional")
            self.form_view.add_lineedit("contenido_neto", "Contenido neto:", "Opcional")
            self.form_view.add_spindouble("costo_promedio", "Costo promedio:", default=0.0, minv=0.0)
            self.form_view.add_date("fecha_caducidad", "Caducidad:")
            self.form_view.add_combobox("id_proveedor_principal", "Proveedor principal:", proveedor_items, None)
            self.form_view.add_combobox("activo", "Activo:", [("Sí", 1), ("No", 0)], 1)

            def on_save(vals):
                """Documenta la función `on_save` dentro del flujo general del sistema."""
                try:
                    nombre = vals["nombre"].strip()
                    if nombre == "":
                        show_warn(self, "Dato faltante", "El nombre del producto es obligatorio.")
                        return
                    if vals.get("id_categoria") is None:
                        show_warn(self, "Dato faltante", "La categoría es obligatoria.")
                        return
                    if float(vals.get("precio_compra") or 0) < 0 or float(vals.get("precio_venta") or 0) < 0 or float(vals.get("stock") or 0) < 0:
                        show_warn(self, "Dato inválido", "El precio o inventario ingresado no es válido.")
                        return
                    if vals.get("codigo_barras"):
                        dup_cb = db_fetchone("SELECT TOP 1 1 FROM dbo.producto WHERE codigo_barras=? AND ISNULL(eliminado,0)=0;", (vals["codigo_barras"],))
                        if dup_cb:
                            show_warn(self, "Código inválido", "El código de barras ingresado no es válido porque ya existe.")
                            return
                    existe = db_fetchone("SELECT TOP 1 1 FROM dbo.producto WHERE nombre=? AND ISNULL(eliminado,0)=0;", (nombre,))
                    if existe:
                        show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                        return
                    new_id = self._insert_product_auto(vals)
                    self.status.info(f"Producto agregado con ID {new_id}.")
                    QMessageBox.information(self, "Producto creado", f"Producto guardado correctamente.\nID asignado: {new_id}")
                    self.menu_action("Ver Productos")
                except Exception as e:
                    msg = friendly_db_error_message(e)
                    if msg:
                        show_warn(self, "Operación no permitida", msg)
                    else:
                        show_error(self, "Error ❌", str(e))

            bind_product_form_unit_labels(self.form_view)
            self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
            self.stack.setCurrentWidget(self.form_view)
            return

        record = self._pick_record_from_query(
            "Seleccionar producto",
            """
            SELECT TOP 1000 id_producto, nombre, unidad_medida, codigo_barras, marca, precio_venta, stock
            FROM dbo.producto
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
            """
        )
        if not record:
            return

        pid = int(record["id_producto"])
        row = db_fetchone("""
            SELECT id_producto, nombre, codigo_barras, marca, id_categoria, unidad_medida, precio_compra, precio_venta, stock, activo,
                   ISNULL(stock_minimo,0), stock_maximo, ubicacion, contenido_neto, ISNULL(costo_promedio,0), fecha_caducidad, id_proveedor_principal
            FROM dbo.producto
            WHERE id_producto=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;
        """, (pid,))
        if not row:
            show_warn(self, "No existe", "No existe ese producto.")
            return

        if mode == "delete":
            if not self._confirm_delete("Confirmar eliminación", f"¿Seguro que deseas eliminar el producto?\n\n{row[1]}"):
                return
            db_execute("UPDATE dbo.producto SET eliminado=1, id_estatus=2, activo=0, actualizado_en=SYSDATETIME() WHERE id_producto=?;", (pid,))
            self.status.info("Producto eliminado lógicamente.")
            self.menu_action("Ver Productos")
            return

        self.form_view.add_lineedit("nombre", "Nombre:", "Nombre del producto", default=row[1] or "")
        self.form_view.add_lineedit("codigo_barras", "Código de barras:", "Opcional", default=row[2] or "")
        self.form_view.add_lineedit("marca", "Marca:", "Opcional", default=row[3] or "")
        self.form_view.add_combobox("id_categoria", "Categoría:", categoria_items, row[4])
        self.form_view.add_combobox("unidad_medida", "Unidad:", unidad_items, row[5])
        self.form_view.add_spindouble("precio_compra", "Precio compra:", default=float(row[6] or 0), minv=0.0)
        self.form_view.add_spindouble("precio_venta", "Precio venta:", default=float(row[7] or 0), minv=0.0)
        self.form_view.add_spindouble("stock", "Stock:", default=float(row[8] or 0), minv=0.0, decimals=0)
        self.form_view.add_spindouble("stock_minimo", "Stock mínimo:", default=float(row[10] or 0), minv=0.0, decimals=0)
        self.form_view.add_spindouble("stock_maximo", "Stock máximo:", default=float(row[11] or 0), minv=0.0, decimals=0)
        self.form_view.add_lineedit("ubicacion", "Ubicación:", "Opcional", default=row[12] or "")
        self.form_view.add_lineedit("contenido_neto", "Contenido neto:", "Opcional", default=row[13] or "")
        self.form_view.add_spindouble("costo_promedio", "Costo promedio:", default=float(row[14] or 0), minv=0.0)
        self.form_view.add_date("fecha_caducidad", "Caducidad:", QDate.fromString(str(row[15]), "yyyy-MM-dd") if row[15] else QDate.currentDate())
        self.form_view.add_combobox("id_proveedor_principal", "Proveedor principal:", proveedor_items, row[16])
        self.form_view.add_combobox("activo", "Activo:", [("Sí", 1), ("No", 0)], int(row[9] or 0))
        bind_product_form_unit_labels(self.form_view)

        def on_save(vals):
            """Documenta la función `on_save` dentro del flujo general del sistema."""
            try:
                nombre = vals["nombre"].strip()
                if nombre == "":
                    show_warn(self, "Dato faltante", "El nombre del producto es obligatorio.")
                    return
                if vals.get("id_categoria") is None:
                    show_warn(self, "Dato faltante", "La categoría es obligatoria.")
                    return
                if float(vals.get("precio_compra") or 0) < 0 or float(vals.get("precio_venta") or 0) < 0 or float(vals.get("stock") or 0) < 0:
                    show_warn(self, "Dato inválido", "El precio o inventario ingresado no es válido.")
                    return
                if vals.get("codigo_barras"):
                    dup_cb = db_fetchone("SELECT TOP 1 1 FROM dbo.producto WHERE codigo_barras=? AND id_producto<>? AND ISNULL(eliminado,0)=0;", (vals["codigo_barras"], pid))
                    if dup_cb:
                        show_warn(self, "Código inválido", "El código de barras ingresado no es válido porque ya existe.")
                        return
                existe = db_fetchone("SELECT TOP 1 1 FROM dbo.producto WHERE nombre=? AND id_producto<>? AND ISNULL(eliminado,0)=0;", (nombre, pid))
                if existe:
                    show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                    return
                db_execute("""
                    UPDATE dbo.producto
                    SET nombre=?, codigo_barras=?, marca=?, id_categoria=?, unidad_medida=?,
                        precio_compra=?, precio_venta=?, stock=?, stock_minimo=?, stock_maximo=?, ubicacion=?, contenido_neto=?, costo_promedio=?, fecha_caducidad=?, id_proveedor_principal=?, activo=?, actualizado_en=SYSDATETIME()
                    WHERE id_producto=?;
                """, (
                    nombre,
                    vals.get("codigo_barras") or None,
                    vals.get("marca") or None,
                    int(vals["id_categoria"]),
                    vals["unidad_medida"],
                    float(vals.get("precio_compra") or 0),
                    float(vals["precio_venta"]),
                    int(round(float(vals["stock"]))),
                    float(vals.get("stock_minimo", 0)),
                    float(vals["stock_maximo"]) if vals.get("stock_maximo") not in (None, '') else None,
                    vals.get("ubicacion") or None,
                    vals.get("contenido_neto") or None,
                    float(vals.get("costo_promedio", 0)),
                    vals.get("fecha_caducidad") or None,
                    int(vals["id_proveedor_principal"]) if vals.get("id_proveedor_principal") is not None else None,
                    int(vals["activo"]),
                    pid,
                ))
                self.status.info("Producto editado.")
                self.menu_action("Ver Productos")
            except Exception as e:
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(self, "Operación no permitida", msg)
                else:
                    show_error(self, "Error ❌", str(e))

        self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
        self.stack.setCurrentWidget(self.form_view)

    def _show_cliente_form(self, mode: str):
        """Implementa la operación `_show_cliente_form` dentro de la clase `AdminPanel`."""
        self.form_view.clear_fields()
        self.form_view.title.setText({"create": "👥 Crear cliente", "edit": "👥 Editar cliente", "delete": "👥 Eliminar cliente"}[mode])

        if mode == "create":
            self.form_view.add_lineedit("nombre", "Nombre:", "Nombre del cliente")
            self.form_view.add_lineedit("telefono", "Teléfono:", "Solo números (10 dígitos)")

            def on_save(vals):
                """Documenta la función `on_save` dentro del flujo general del sistema."""
                try:
                    tel = vals.get("telefono", "")
                    nombre = vals["nombre"].strip()
                    if nombre == "":
                        show_warn(self, "Dato faltante", "El nombre es obligatorio.")
                        return
                    if not telefono_valido(tel):
                        show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.")
                        return
                    if telefono_duplicado_global(tel):
                        show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido porque ya existe.")
                        return
                    existe = db_fetchone("SELECT 1 FROM dbo.cliente WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (nombre,))
                    if existe:
                        show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                        return
                    db_execute("INSERT INTO dbo.cliente(nombre, telefono) VALUES(?, ?);", (nombre, tel if tel else None))
                    self.status.info("Cliente creado.")
                    self.menu_action("Ver Clientes")
                except Exception as e:
                    msg = friendly_db_error_message(e)
                    if msg:
                        show_warn(self, "Operación no permitida", msg)
                    else:
                        show_error(self, "Error ❌", str(e))

            self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
            self.stack.setCurrentWidget(self.form_view)
            return

        record = self._pick_record_from_query(
            "Seleccionar cliente",
            """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_cliente AS _id_cliente_real, nombre, telefono
            FROM dbo.cliente
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
            """
        )
        if not record:
            return
        cid = int(record["_id_cliente_real"])
        row = db_fetchone("SELECT id_cliente, nombre, telefono FROM dbo.cliente WHERE id_cliente=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (cid,))
        if not row:
            show_warn(self, "No existe", "No existe ese cliente.")
            return

        if mode == "delete":
            if not self._confirm_delete("Confirmar eliminación", f"¿Seguro que deseas eliminar al cliente:\n\n{row[1]}?"):
                return
            db_execute("UPDATE dbo.cliente SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_cliente=?;", (cid,))
            self.status.info("Cliente eliminado lógicamente.")
            self.menu_action("Ver Clientes")
            return

        self.form_view.add_lineedit("nombre", "Nombre:", "Nombre del cliente", default=row[1] or "", read_only=True)
        self.form_view.add_lineedit("telefono", "Teléfono:", "Solo números (10 dígitos)", default=row[2] or "")

        def on_save(vals):
            """Documenta la función `on_save` dentro del flujo general del sistema."""
            try:
                tel = vals.get("telefono", "")
                if not telefono_valido(tel):
                    show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.")
                    return
                if telefono_duplicado_global(tel, excluir_cliente=cid):
                    show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido porque ya existe.")
                    return
                db_execute("UPDATE dbo.cliente SET telefono=?, actualizado_en=SYSDATETIME() WHERE id_cliente=?;", (tel if tel else None, cid))
                self.status.info("Cliente editado.")
                self.menu_action("Ver Clientes")
            except Exception as e:
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(self, "Operación no permitida", msg)
                else:
                    show_error(self, "Error ❌", str(e))

        self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
        self.stack.setCurrentWidget(self.form_view)

    def _show_proveedor_form(self, mode: str):
        """Implementa la operación `_show_proveedor_form` dentro de la clase `AdminPanel`."""
        self.form_view.clear_fields()
        self.form_view.title.setText({"create": "🚚 Crear proveedor", "edit": "🚚 Editar proveedor", "delete": "🚚 Eliminar proveedor"}[mode])

        if mode == "create":
            self.form_view.add_lineedit("nombre", "Nombre:", "Nombre del proveedor")
            self.form_view.add_lineedit("telefono", "Teléfono:", "Solo números (10 dígitos)")

            def on_save(vals):
                """Documenta la función `on_save` dentro del flujo general del sistema."""
                try:
                    tel = vals.get("telefono", "")
                    nombre = vals["nombre"].strip()
                    if nombre == "":
                        show_warn(self, "Dato faltante", "El nombre es obligatorio.")
                        return
                    if not telefono_valido(tel):
                        show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.")
                        return
                    if telefono_duplicado_global(tel):
                        show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido porque ya existe.")
                        return
                    existe = db_fetchone("SELECT 1 FROM dbo.proveedor WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (nombre,))
                    if existe:
                        show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                        return
                    db_execute("INSERT INTO dbo.proveedor(nombre, telefono) VALUES(?, ?);", (nombre, tel if tel else None))
                    self.status.info("Proveedor creado.")
                    self.menu_action("Ver Proveedores")
                except Exception as e:
                    msg = friendly_db_error_message(e)
                    if msg:
                        show_warn(self, "Operación no permitida", msg)
                    else:
                        show_error(self, "Error ❌", str(e))

            self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
            self.stack.setCurrentWidget(self.form_view)
            return

        record = self._pick_record_from_query(
            "Seleccionar proveedor",
            """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_proveedor AS _id_proveedor_real, nombre, telefono
            FROM dbo.proveedor
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
            """
        )
        if not record:
            return
        pid = int(record["_id_proveedor_real"])
        row = db_fetchone("SELECT id_proveedor, nombre, telefono FROM dbo.proveedor WHERE id_proveedor=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (pid,))
        if not row:
            show_warn(self, "No existe", "No existe ese proveedor.")
            return

        if mode == "delete":
            if not self._confirm_delete("Confirmar eliminación", f"¿Seguro que deseas eliminar al proveedor:\n\n{row[1]}?"):
                return
            db_execute("UPDATE dbo.proveedor SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;", (pid,))
            self.status.info("Proveedor eliminado lógicamente.")
            self.menu_action("Ver Proveedores")
            return

        self.form_view.add_lineedit("nombre", "Nombre:", "Nombre del proveedor", default=row[1] or "", read_only=True)
        self.form_view.add_lineedit("telefono", "Teléfono:", "Solo números (10 dígitos)", default=row[2] or "")

        def on_save(vals):
            """Documenta la función `on_save` dentro del flujo general del sistema."""
            try:
                tel = vals.get("telefono", "")
                if not telefono_valido(tel):
                    show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido. Debe tener exactamente 10 dígitos.")
                    return
                if telefono_duplicado_global(tel, excluir_proveedor=pid):
                    show_warn(self, "Teléfono inválido", "El teléfono ingresado no es válido porque ya existe.")
                    return
                db_execute("UPDATE dbo.proveedor SET telefono=?, actualizado_en=SYSDATETIME() WHERE id_proveedor=?;", (tel if tel else None, pid))
                self.status.info("Proveedor editado.")
                self.menu_action("Ver Proveedores")
            except Exception as e:
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(self, "Operación no permitida", msg)
                else:
                    show_error(self, "Error ❌", str(e))

        self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
        self.stack.setCurrentWidget(self.form_view)

    def _show_promocion_form(self, mode: str):
        """Implementa la operación `_show_promocion_form` dentro de la clase `AdminPanel`."""
        self.form_view.clear_fields()
        self.form_view.title.setText({"create": "🏷 Crear promoción", "edit": "🏷 Editar promoción", "delete": "🏷 Eliminar promoción"}[mode])

        if mode == "create":
            self.form_view.add_lineedit("nombre", "Nombre:", "Nombre de la promoción")
            self.form_view.add_combobox("tipo", "Tipo:", [("PORCENTAJE", "PORCENTAJE"), ("FIJO", "FIJO")], default_value="PORCENTAJE")
            self.form_view.add_spindouble("valor", "Valor de descuento:", default=1.0, minv=0.01)
            self.form_view.add_date("fecha_inicio", "Fecha inicio:", QDate.currentDate())
            self.form_view.add_date("fecha_fin", "Fecha fin:", QDate.currentDate().addDays(7))
            self.form_view.add_combobox("activa", "Activa:", [("No", 0), ("Sí", 1)], default_value=0)
            self.form_view.add_checkbox("aplica_todos", "Aplicar a todos los productos:", False)
            self.form_view.add_combobox("id_producto", "Producto (si NO es todos):", self._load_product_items(), None)
            self.form_view.add_spinint("cantidad_min", "Cantidad mínima:", default=1, minv=1)

            def on_save(vals):
                """Documenta la función `on_save` dentro del flujo general del sistema."""
                try:
                    nombre = vals["nombre"].strip()
                    if nombre == "":
                        show_warn(self, "Dato faltante", "El nombre es obligatorio.")
                        return
                    existe = db_fetchone("SELECT 1 FROM dbo.promocion WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (nombre,))
                    if existe:
                        show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                        return
                    db_execute("""
                        INSERT INTO dbo.promocion(nombre, tipo, valor, fecha_inicio, fecha_fin, activa)
                        VALUES(?, ?, ?, ?, ?, ?);
                    """, (nombre, vals["tipo"], float(vals["valor"]), vals["fecha_inicio"], vals["fecha_fin"], int(vals["activa"])))
                    row = db_fetchone("SELECT MAX(id_promocion) FROM dbo.promocion;")
                    new_id = int(row[0])
                    self._apply_promocion_detalle(new_id, bool(vals["aplica_todos"]), vals["id_producto"], int(vals["cantidad_min"]))
                    self.status.info("Promoción creada.")
                    self.menu_action("Ver Promociones")
                except Exception as e:
                    msg = friendly_db_error_message(e)
                    if msg:
                        show_warn(self, "Operación no permitida", msg)
                    else:
                        show_error(self, "Error ❌", str(e))

            self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
            self.stack.setCurrentWidget(self.form_view)
            return

        record = self._pick_record_from_query(
            "Seleccionar promoción",
            """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa
            FROM dbo.promocion
            WHERE ISNULL(eliminado,0)=0
            ORDER BY nombre;
            """
        )
        if not record:
            return
        pid = int(record["_id_promocion_real"])
        row = db_fetchone("SELECT id_promocion, nombre, tipo, valor, fecha_inicio, fecha_fin, activa FROM dbo.promocion WHERE id_promocion=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (pid,))
        if not row:
            show_warn(self, "No existe", "No existe esa promoción.")
            return

        if mode == "delete":
            if not self._confirm_delete("Confirmar eliminación", f"¿Seguro que deseas eliminar la promoción:\n\n{row[1]}?"):
                return
            db_execute("UPDATE dbo.promocion SET eliminado=1, activa=0, actualizado_en=SYSDATETIME() WHERE id_promocion=?;", (pid,))
            self.status.info("Promoción eliminada lógicamente.")
            self.menu_action("Ver Promociones")
            return

        det = db_fetchone("SELECT TOP 1 id_producto, cantidad_min FROM dbo.promocion_detalle WHERE id_promocion=? ORDER BY id_producto;", (pid,))
        cuenta_row = db_fetchone("SELECT COUNT(*) FROM dbo.promocion_detalle WHERE id_promocion=?;", (pid,))
        cuenta = safe_int(cuenta_row[0] if cuenta_row else 0)
        aplica_todos = bool(cuenta and cuenta > 1)

        self.form_view.add_lineedit("nombre", "Nombre:", "Nombre de la promoción", default=row[1] or "", read_only=True)
        self.form_view.add_combobox("tipo", "Tipo:", [("PORCENTAJE", "PORCENTAJE"), ("FIJO", "FIJO")], default_value=row[2])
        self.form_view.add_spindouble("valor", "Valor de descuento:", default=float(row[3] or 0), minv=0.01)
        self.form_view.add_date("fecha_inicio", "Fecha inicio:", QDate.fromString(str(row[4]), "yyyy-MM-dd"))
        self.form_view.add_date("fecha_fin", "Fecha fin:", QDate.fromString(str(row[5]), "yyyy-MM-dd"))
        self.form_view.add_combobox("activa", "Activa:", [("No", 0), ("Sí", 1)], default_value=int(row[6] or 0))
        self.form_view.add_checkbox("aplica_todos", "Aplicar a todos los productos:", aplica_todos)
        self.form_view.add_combobox("id_producto", "Producto (si NO es todos):", self._load_product_items(), int(det[0]) if det else None)
        self.form_view.add_spinint("cantidad_min", "Cantidad mínima:", default=int(det[1]) if det else 1, minv=1)

        def on_save(vals):
            """Documenta la función `on_save` dentro del flujo general del sistema."""
            try:
                db_execute("""
                    UPDATE dbo.promocion
                    SET tipo=?, valor=?, fecha_inicio=?, fecha_fin=?, activa=?, actualizado_en=SYSDATETIME()
                    WHERE id_promocion=?;
                """, (vals["tipo"], float(vals["valor"]), vals["fecha_inicio"], vals["fecha_fin"], int(vals["activa"]), pid))
                self._apply_promocion_detalle(pid, bool(vals["aplica_todos"]), vals["id_producto"], int(vals["cantidad_min"]))
                self.status.info("Promoción editada.")
                self.menu_action("Ver Promociones")
            except Exception as e:
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(self, "Operación no permitida", msg)
                else:
                    show_error(self, "Error ❌", str(e))

        self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
        self.stack.setCurrentWidget(self.form_view)

    ROLES_PREDEFINIDOS = {
        "CAJERO": {
            "puede_ver_productos": True,  "puede_ver_stock": True,
            "puede_ver_ventas": True,     "puede_crear_ventas": True,
            "puede_crear_compras": False, "puede_editar_inventario": False,
            "puede_gestionar_promociones": False, "puede_gestionar_empleados": False,
            "puede_gestionar_categorias": False,  "puede_ajustar_inventario": False,
            "puede_exportar_reportes": False,
        },
        "BODEGUERO": {
            "puede_ver_productos": True,  "puede_ver_stock": True,
            "puede_ver_ventas": False,    "puede_crear_ventas": False,
            "puede_crear_compras": True,  "puede_editar_inventario": True,
            "puede_gestionar_promociones": False, "puede_gestionar_empleados": False,
            "puede_gestionar_categorias": False,  "puede_ajustar_inventario": True,
            "puede_exportar_reportes": False,
        },
        "SUPERVISOR": {
            "puede_ver_productos": True,  "puede_ver_stock": True,
            "puede_ver_ventas": True,     "puede_crear_ventas": True,
            "puede_crear_compras": True,  "puede_editar_inventario": True,
            "puede_gestionar_promociones": True,  "puede_gestionar_empleados": False,
            "puede_gestionar_categorias": True,   "puede_ajustar_inventario": True,
            "puede_exportar_reportes": True,
        },
        "PROMOTOR": {
            "puede_ver_productos": True,  "puede_ver_stock": False,
            "puede_ver_ventas": False,    "puede_crear_ventas": False,
            "puede_crear_compras": False, "puede_editar_inventario": False,
            "puede_gestionar_promociones": True,  "puede_gestionar_empleados": False,
            "puede_gestionar_categorias": True,   "puede_ajustar_inventario": False,
            "puede_exportar_reportes": False,
        },
    }

    def _show_empleado_form(self, mode: str):
        """Implementa la operación `_show_empleado_form` dentro de la clase `AdminPanel`."""
        self.form_view.clear_fields()
        self.form_view.title.setText({"create": "👤 Crear empleado", "edit": "👤 Editar empleado", "delete": "👤 Eliminar empleado"}[mode])

        def _build_priv_text(rol: str) -> str:
            """Documenta la función `_build_priv_text` dentro del flujo general del sistema."""
            p = self.ROLES_PREDEFINIDOS.get(rol, {})
            labels = [
                ("Ver productos",        p.get("puede_ver_productos", False)),
                ("Ver stock",            p.get("puede_ver_stock", False)),
                ("Ver ventas",           p.get("puede_ver_ventas", False)),
                ("Crear ventas",         p.get("puede_crear_ventas", False)),
                ("Crear compras",        p.get("puede_crear_compras", False)),
                ("Editar inventario",    p.get("puede_editar_inventario", False)),
                ("Ajustar inventario",   p.get("puede_ajustar_inventario", False)),
                ("Gestionar promociones",p.get("puede_gestionar_promociones", False)),
                ("Gestionar categorías", p.get("puede_gestionar_categorias", False)),
                ("Exportar reportes",    p.get("puede_exportar_reportes", False)),
            ]
            lines = [("✅" if v else "❌") + "  " + n for n, v in labels]
            mid = len(lines) // 2
            col1, col2 = lines[:mid], lines[mid:]
            rows = [f"{a:<35}{b}" for a, b in zip(col1, col2)]
            if len(col1) > len(col2):
                rows.append(col1[-1])
            return "\n".join(rows)

        def add_emp_fields(defaults=None, editable_name=False):
            """Documenta la función `add_emp_fields` dentro del flujo general del sistema."""
            defaults = defaults or {}
            self.form_view.add_lineedit("nombre", "Nombre:", "Nombre del empleado", default=defaults.get("nombre", ""), read_only=not editable_name)
            self.form_view.add_lineedit("usuario", "Usuario:", "Usuario único", default=defaults.get("usuario", ""))
            self.form_view.add_lineedit("password", "Contraseña:", "Deja vacío para conservar", is_password=True)
            rol_actual = defaults.get("rol", "CAJERO")
            if rol_actual not in self.ROLES_PREDEFINIDOS:
                rol_actual = "CAJERO"
            self.form_view.add_combobox(
                "rol", "Rol:",
                [(r, r) for r in self.ROLES_PREDEFINIDOS.keys()],
                default_value=rol_actual
            )
            # Label de privilegios — solo lectura, se actualiza al cambiar rol
            self._priv_label = QLabel(_build_priv_text(rol_actual))
            self._priv_label.setStyleSheet(
                f"font-family: monospace; font-size: 12px; padding: 10px; "
                f"background: {DARK_FIELD}; border: 1px solid {DARK_BORDER}; border-radius: 8px;"
            )
            lbl_titulo = QLabel("Privilegios del rol seleccionado:")
            lbl_titulo.setStyleSheet("font-weight: bold; margin-top: 8px;")
            self.form_view.form.addRow(lbl_titulo)
            self.form_view.form.addRow(self._priv_label)
            # Conectar cambio de rol al label
            cmb_rol = self.form_view.get_field("rol")
            if isinstance(cmb_rol, QComboBox):
                cmb_rol.currentIndexChanged.connect(
                    lambda _: self._priv_label.setText(_build_priv_text(cmb_rol.currentData() or cmb_rol.currentText()))
                )

        if mode == "create":
            add_emp_fields({}, editable_name=True)

            def on_save(vals):
                """Documenta la función `on_save` dentro del flujo general del sistema."""
                try:
                    nombre = vals["nombre"].strip()
                    usuario = vals["usuario"].strip()
                    pwd = vals["password"].strip()
                    if nombre == "" or usuario == "" or pwd == "":
                        show_warn(self, "Dato faltante", "Nombre, usuario y contraseña son obligatorios.")
                        return
                    if vals.get("rol") == "DUENO":
                        show_warn(self, "No permitido", "No se puede asignar el rol de Dueño a otros empleados.")
                        return
                    existe_nombre = db_fetchone("SELECT 1 FROM dbo.empleado WHERE nombre=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (nombre,))
                    if existe_nombre:
                        show_warn(self, "Registro existente", "El nombre ingresado no es válido porque ya existe.")
                        return
                    existe_usuario = db_fetchone("SELECT 1 FROM dbo.empleado WHERE usuario=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (usuario,))
                    if existe_usuario:
                        show_warn(self, "Registro existente", "El usuario ingresado no es válido porque ya existe.")
                        return
                    permisos = self.ROLES_PREDEFINIDOS.get(vals["rol"], self.ROLES_PREDEFINIDOS["CAJERO"])
                    db_execute("""
                        INSERT INTO dbo.empleado(
                            nombre, usuario, [password], password_hash, rol,
                            puede_ver_productos, puede_ver_stock, puede_ver_ventas,
                            puede_crear_ventas, puede_crear_compras,
                            puede_editar_inventario, puede_gestionar_promociones, puede_gestionar_empleados,
                            puede_gestionar_categorias, puede_ajustar_inventario, puede_exportar_reportes
                        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """, (
                        nombre, usuario, "", hash_password(pwd), vals["rol"],
                        int(permisos["puede_ver_productos"]), int(permisos["puede_ver_stock"]), int(permisos["puede_ver_ventas"]),
                        int(permisos["puede_crear_ventas"]), int(permisos["puede_crear_compras"]),
                        int(permisos["puede_editar_inventario"]), int(permisos["puede_gestionar_promociones"]), int(permisos["puede_gestionar_empleados"]),
                        int(permisos["puede_gestionar_categorias"]), int(permisos["puede_ajustar_inventario"]), int(permisos["puede_exportar_reportes"]),
                    ))
                    self.status.info("Empleado creado.")
                    self.menu_action("Ver Empleados")
                except Exception as e:
                    msg = friendly_db_error_message(e)
                    if msg:
                        show_warn(self, "Operación no permitida", msg)
                    else:
                        show_error(self, "Error ❌", str(e))

            self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
            self.stack.setCurrentWidget(self.form_view)
            return

        record = self._pick_record_from_query(
            "Seleccionar empleado",
            """
            SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_empleado AS _id_empleado_real, nombre, usuario, rol
            FROM dbo.empleado
            WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
            ORDER BY nombre;
            """
        )
        if not record:
            return
        eid = int(record["_id_empleado_real"])
        row = db_fetchone("""
            SELECT id_empleado, nombre, usuario, password_hash, rol,
                   puede_ver_productos, puede_ver_stock, puede_ver_ventas,
                   puede_crear_ventas, puede_crear_compras,
                   puede_editar_inventario, puede_gestionar_promociones, puede_gestionar_empleados,
                   ISNULL(puede_gestionar_categorias, 0),
                   ISNULL(puede_ajustar_inventario, 0),
                   ISNULL(puede_exportar_reportes, 0)
            FROM dbo.empleado
            WHERE id_empleado=? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;
        """, (eid,))
        if not row:
            show_warn(self, "No existe", "No existe ese empleado.")
            return

        if mode == "delete":
            if not self._confirm_delete("Confirmar eliminación", f"¿Seguro que deseas eliminar al empleado:\n\n{row[1]}?"):
                return
            db_execute("UPDATE dbo.empleado SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME() WHERE id_empleado=?;", (eid,))
            self.status.info("Empleado eliminado lógicamente.")
            self.menu_action("Ver Empleados")
            return

        defaults = {
            "nombre": row[1], "usuario": row[2], "rol": row[4],
            "puede_ver_productos": row[5], "puede_ver_stock": row[6], "puede_ver_ventas": row[7],
            "puede_crear_ventas": row[8], "puede_crear_compras": row[9],
            "puede_editar_inventario": row[10], "puede_gestionar_promociones": row[11], "puede_gestionar_empleados": row[12], "puede_gestionar_categorias": row[13], "puede_ajustar_inventario": row[14], "puede_exportar_reportes": row[15],
        }
        add_emp_fields(defaults, editable_name=False)

        def on_save(vals):
            """Documenta la función `on_save` dentro del flujo general del sistema."""
            try:
                usuario = vals["usuario"].strip()
                pwd = vals["password"].strip()
                if usuario == "":
                    show_warn(self, "Dato faltante", "El usuario es obligatorio.")
                    return
                if vals.get("rol") == "DUENO":
                    show_warn(self, "No permitido", "No se puede asignar el rol de Dueño a otros empleados.")
                    return
                existe = db_fetchone("SELECT 1 FROM dbo.empleado WHERE usuario=? AND id_empleado<>? AND ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0;", (usuario, eid))
                if existe:
                    show_warn(self, "Registro existente", "El usuario ingresado no es válido porque ya existe en otro empleado.")
                    return
                permisos = self.ROLES_PREDEFINIDOS.get(vals["rol"], self.ROLES_PREDEFINIDOS["CAJERO"])
                if pwd:
                    db_execute("""
                        UPDATE dbo.empleado
                        SET usuario=?, [password]=?, password_hash=?, rol=?,
                            puede_ver_productos=?, puede_ver_stock=?, puede_ver_ventas=?,
                            puede_crear_ventas=?, puede_crear_compras=?,
                            puede_editar_inventario=?, puede_gestionar_promociones=?, puede_gestionar_empleados=?,
                            puede_gestionar_categorias=?, puede_ajustar_inventario=?, puede_exportar_reportes=?,
                            actualizado_en=SYSDATETIME()
                        WHERE id_empleado=?;
                    """, (
                        usuario, "", hash_password(pwd), vals["rol"],
                        int(permisos["puede_ver_productos"]), int(permisos["puede_ver_stock"]), int(permisos["puede_ver_ventas"]),
                        int(permisos["puede_crear_ventas"]), int(permisos["puede_crear_compras"]),
                        int(permisos["puede_editar_inventario"]), int(permisos["puede_gestionar_promociones"]), int(permisos["puede_gestionar_empleados"]),
                        int(permisos["puede_gestionar_categorias"]), int(permisos["puede_ajustar_inventario"]), int(permisos["puede_exportar_reportes"]),
                        eid
                    ))
                else:
                    db_execute("""
                        UPDATE dbo.empleado
                        SET usuario=?, rol=?,
                            puede_ver_productos=?, puede_ver_stock=?, puede_ver_ventas=?,
                            puede_crear_ventas=?, puede_crear_compras=?,
                            puede_editar_inventario=?, puede_gestionar_promociones=?, puede_gestionar_empleados=?,
                            puede_gestionar_categorias=?, puede_ajustar_inventario=?, puede_exportar_reportes=?,
                            actualizado_en=SYSDATETIME()
                        WHERE id_empleado=?;
                    """, (
                        usuario, vals["rol"],
                        int(permisos["puede_ver_productos"]), int(permisos["puede_ver_stock"]), int(permisos["puede_ver_ventas"]),
                        int(permisos["puede_crear_ventas"]), int(permisos["puede_crear_compras"]),
                        int(permisos["puede_editar_inventario"]), int(permisos["puede_gestionar_promociones"]), int(permisos["puede_gestionar_empleados"]),
                        int(permisos["puede_gestionar_categorias"]), int(permisos["puede_ajustar_inventario"]), int(permisos["puede_exportar_reportes"]),
                        eid
                    ))
                if pwd:
                    pass
                self.status.info("Empleado editado.")
                self.menu_action("Ver Empleados")
            except Exception as e:
                msg = friendly_db_error_message(e)
                if msg:
                    show_warn(self, "Operación no permitida", msg)
                else:
                    show_error(self, "Error ❌", str(e))

        self.form_view.set_handlers(on_save, lambda: self.stack.setCurrentIndex(0))
        self.stack.setCurrentWidget(self.form_view)

    def _reactivate_selected_from_table(self, mode_name: str, id_key: str, name_key: str, reactivate_sql: str, refresh_action: str):
        """Implementa la operación `_reactivate_selected_from_table` dentro de la clase `AdminPanel`."""
        try:
            record_id = selected_row_id(self.table_view.table, id_key)
            if record_id is None:
                show_warn(self, "Selecciona un registro", f"Selecciona un {mode_name} de la lista de desactivados.")
                return
            sel = self.table_view.table.selectionModel().selectedRows() if self.table_view.table.selectionModel() else []
            nombre = mode_name
            data = getattr(self.table_view.table, "_data", [])
            if sel:
                idx = sel[0].row()
                if 0 <= idx < len(data):
                    nombre = str(data[idx].get(name_key) or mode_name)
            if not self._confirm_delete("Confirmar reactivación", f"¿Seguro que deseas reactivar este {mode_name}?\n\n{nombre}"):
                return
            db_execute(reactivate_sql, (record_id,))
            self.status.info(f"{mode_name.capitalize()} reactivado correctamente.")
            self.menu_action(refresh_action)
        except Exception as e:
            msg = friendly_db_error_message(e)
            if msg:
                show_warn(self, "Operación no permitida", msg)
            else:
                show_error(self, "Error ❌", str(e))

    def logout(self):
        """Implementa la operación `logout` dentro de la clase `AdminPanel`."""
        if not confirm_action(self, "cerrar sesión"):
            return
        logger.info("Cierre de sesión administrador ID=%s", self.id_empleado)
        self.close()
        self.login_win = LoginWindow()
        self.login_win.show()


# =====================================================================================
# PANEL EMPLEADO
# =====================================================================================
class EmpleadoPanel(QMainWindow):
    """Panel principal para empleados con acceso limitado según rol operativo."""
    def __init__(self, auth: Dict[str, Any]):
        """Inicializa la clase `EmpleadoPanel`, sus widgets, señales y estado base."""
        super().__init__()
        self.auth = auth
        self.id_empleado = auth["id_empleado"]
        self.nombre_empleado = auth["nombre"]

        self.setWindowTitle(f"👨‍💼 {APP_TITLE}")
        self.resize(1180, 720)
        self.setStyleSheet(STYLE)
        _pix_icon = _get_logo_pixmap()
        if _pix_icon and not _pix_icon.isNull():
            self.setWindowIcon(QIcon(_pix_icon))

        main_widget = QWidget()
        layout = QHBoxLayout()

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(220)
        sidebar_layout = QVBoxLayout()
        sidebar_layout.setContentsMargins(12, 14, 12, 14)
        sidebar_layout.setSpacing(10)

        self.btn_consulta = QPushButton("🔎 Consulta de productos")
        self.btn_consulta.clicked.connect(self.show_consulta)
        self.btn_inventario = QPushButton("📦 Inventario")
        self.btn_inventario.clicked.connect(self.show_inventario)
        self.btn_ventas = QPushButton("💰 Ventas")
        self.btn_ventas.clicked.connect(self.show_ventas)
        self.btn_compras = QPushButton("🛒 Compras")
        self.btn_compras.clicked.connect(self.show_compras)
        self.btn_ajustes = QPushButton("🛠 Ajuste inventario")
        self.btn_ajustes.clicked.connect(self.show_ajustes)
        self.btn_promociones = QPushButton("🎁 Promociones")
        self.btn_promociones.clicked.connect(self.show_promociones)
        self.btn_categorias = QPushButton("🗂 Categorías")
        self.btn_categorias.clicked.connect(self.show_categorias)

        for btn in [self.btn_consulta, self.btn_inventario, self.btn_ventas, self.btn_compras, self.btn_ajustes, self.btn_promociones, self.btn_categorias]:
            sidebar_layout.addWidget(btn)

        self.btn_consulta.setVisible(bool(self.auth.get("puede_ver_productos")))
        self.btn_inventario.setVisible(bool(self.auth.get("puede_ver_stock")))
        self.btn_ventas.setVisible(bool(self.auth.get("puede_crear_ventas") or self.auth.get("puede_ver_ventas")))
        self.btn_compras.setVisible(bool(self.auth.get("puede_crear_compras")))
        self.btn_ajustes.setVisible(bool(self.auth.get("puede_editar_inventario") or self.auth.get("puede_ajustar_inventario")))
        self.btn_promociones.setVisible(bool(self.auth.get("puede_gestionar_promociones")))
        self.btn_categorias.setVisible(bool(self.auth.get("puede_gestionar_categorias")))

        sidebar_layout.addStretch()
        logout_btn = QPushButton("🚪 Cerrar Sesión")
        logout_btn.setObjectName("logoutButton")
        logout_btn.clicked.connect(self.logout)
        sidebar_layout.addWidget(logout_btn)
        sidebar.setLayout(sidebar_layout)

        right = QVBoxLayout()
        self.stack = AdaptiveStackedWidget()
        self.status = StatusBarLite()
        dash = QWidget()
        dl = QVBoxLayout()
        dl.addStretch()
        lbl = QLabel(f"Bienvenido a {APP_TITLE}")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet("font-size:26px; font-weight:bold;")
        dl.addWidget(lbl)
        sub = QLabel(f"Empleado: {self.nombre_empleado}")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet(f"font-size:14px; color:{DARK_TEXT};")
        dl.addWidget(sub)
        dl.addStretch()
        dash.setLayout(dl)

        self.consulta = EmployeeConsultView(status=self.status, defer_load=True)
        self.inventario = InventoryView(status=self.status, defer_load=True)
        self.ventas = SalesView(status=self.status, id_empleado=self.id_empleado, cashier_name=self.nombre_empleado, defer_load=True)
        self.compras = PurchaseCreateView(status=self.status, id_empleado=self.id_empleado, defer_load=True)
        self.ajustes = InventoryAdjustmentView(self.id_empleado, status=self.status, defer_load=True)
        self.table_view = TableView()
        self.form_view = FormView()

        for w in [dash, self.consulta, self.inventario, self.ventas, self.compras, self.ajustes, self.table_view, self.form_view]:
            w.setMinimumSize(0, 0)
            w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.stack.addWidget(w)

        right.addWidget(self.stack)
        right.addWidget(self.status)
        right_widget = QWidget(); right_widget.setLayout(right)

        layout.addWidget(sidebar)
        layout.addWidget(right_widget)
        main_widget.setLayout(layout)
        self.setCentralWidget(main_widget)
        self.stack.setCurrentIndex(0)
        QTimer.singleShot(0, lambda: fit_window_to_screen(self, width_ratio=0.93, height_ratio=0.90, min_width=1080, min_height=700))

    def show_consulta(self):
        """Implementa la operación `show_consulta` dentro de la clase `EmpleadoPanel`."""
        self.stack.setCurrentIndex(1)
        self.consulta.refresh()

    def show_inventario(self):
        """Implementa la operación `show_inventario` dentro de la clase `EmpleadoPanel`."""
        self.stack.setCurrentIndex(2)
        self.inventario.refresh()

    def show_ventas(self):
        """Implementa la operación `show_ventas` dentro de la clase `EmpleadoPanel`."""
        self.stack.setCurrentIndex(3)
        self.ventas.refresh_all()

    def show_compras(self):
        """Implementa la operación `show_compras` dentro de la clase `EmpleadoPanel`."""
        self.stack.setCurrentIndex(4)
        self.compras.refresh()

    def show_ajustes(self):
        """Implementa la operación `show_ajustes` dentro de la clase `EmpleadoPanel`."""
        self.stack.setCurrentIndex(5)
        self.ajustes.refresh()

    def show_promociones(self):
        """Implementa la operación `show_promociones` dentro de la clase `EmpleadoPanel`."""
        try:
            cols, rows = db_fetchall("""
                SELECT id_promocion, nombre, tipo, valor, fecha_inicio, fecha_fin, activa
                FROM dbo.promocion
                WHERE ISNULL(eliminado,0)=0
                ORDER BY nombre;
            """)
            self.table_view.set_data("🎁 Promociones", cols, rows)
            self.stack.setCurrentWidget(self.table_view)
            if self.status:
                self.status.info("Promociones cargadas.")
        except Exception as e:
            show_error(self, "Error ❌", str(e))

    def show_categorias(self):
        """Implementa la operación `show_categorias` dentro de la clase `EmpleadoPanel`."""
        try:
            cols, rows = db_fetchall("""
                SELECT id_categoria, nombre
                FROM dbo.categoria
                WHERE ISNULL(eliminado,0)=0
                ORDER BY nombre;
            """)
            self.table_view.set_data("🗂 Categorías", cols, rows)
            self.stack.setCurrentWidget(self.table_view)
            if self.status:
                self.status.info("Categorías cargadas.")
        except Exception as e:
            show_error(self, "Error ❌", str(e))

    def logout(self):
        """Implementa la operación `logout` dentro de la clase `EmpleadoPanel`."""
        if not confirm_action(self, "cerrar sesión"):
            return
        logger.info("Cierre de sesión empleado ID=%s", self.id_empleado)
        self.close()
        self.login_win = LoginWindow()
        self.login_win.show()


# =====================================================================================
# INICIO DEL PROGRAMA
# =====================================================================================


# ======================
# Refactor modular - etapa 5
# Añade validaciones reutilizables y más pruebas automáticas
# para ventas, compras y serialización de carritos.
# ======================
import sys as _stage5_sys
from pathlib import Path as _Stage5Path
_STAGE5_BASE = _Stage5Path(__file__).resolve().parent / 'refactor_etapa5'
if str(_STAGE5_BASE) not in _stage5_sys.path:
    _stage5_sys.path.insert(0, str(_STAGE5_BASE))

try:
    from compat.improved_views import build_improved_classes as _build_improved_classes_stage5
    _ImprovedTableView, _ImprovedRecordPickerDialog, _ImprovedSalesView, _ImprovedPurchaseCreateView = _build_improved_classes_stage5({
        'TableView': TableView,
        'RecordPickerDialog': RecordPickerDialog,
        'SalesView': SalesView,
        'PurchaseCreateView': PurchaseCreateView,
        'logger': logger,
        'format_table_cell_value': format_table_cell_value,
        'pretty_cols': pretty_cols,
        'QTableWidgetItem': QTableWidgetItem,
        'apply_low_stock_alert': apply_low_stock_alert,
        'safe_int': safe_int,
        'safe_float': safe_float,
        'calc_line_amount': calc_line_amount,
        'format_qty_value': format_qty_value,
        'format_compact_numeric': format_compact_numeric,
        'is_granel_unit': is_granel_unit,
        'get_cdmx_now_naive': get_cdmx_now_naive,
        'db_fetchall': db_fetchall,
        'db_exec_sp_return_one': db_exec_sp_return_one,
        'show_warn': show_warn,
    })
    TableView = _ImprovedTableView
    RecordPickerDialog = _ImprovedRecordPickerDialog
    SalesView = _ImprovedSalesView
    PurchaseCreateView = _ImprovedPurchaseCreateView
except Exception:
    logger.exception('No se pudo activar la refactorización modular etapa 5')


def ejecutar_respaldo_automatico_cli() -> int:
    """Ejecuta un respaldo automatico sin abrir la interfaz grafica."""
    try:
        wait_for_db()
        ensure_schema_if_needed()
        result = crear_respaldo_automatico_bd()
        print(f"Respaldo automatico creado: {result['ruta']}")
        return 0
    except Exception as exc:
        logger.exception("Fallo respaldo automatico")
        print(f"Error en respaldo automatico: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if any(arg.lower() in {"--backup-auto", "--respaldo-automatico"} for arg in sys.argv[1:]):
        sys.exit(ejecutar_respaldo_automatico_cli())

    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    install_runtime_health_checks(app)

    # Esperar a que SQL Server (Docker) esté listo antes de continuar
    try:
        wait_for_db()
    except RuntimeError as _db_err:
        QMessageBox.critical(
            None,
            "Sin conexión a la base de datos ❌",
            str(_db_err),
        )
        sys.exit(1)

    try:
        ensure_schema_if_needed()
    except Exception as _schema_err:
        logger.exception("No se pudo preparar el esquema de la base de datos")
        QMessageBox.critical(
            None,
            "Error de esquema",
            "No se pudo preparar la base de datos para iniciar el sistema.\n\n"
            f"{_schema_err}",
        )
        sys.exit(1)
    try:
        if looks_like_pending_granel_migration():
            QMessageBox.warning(
                None,
                "Migración pendiente de granel",
                "Se detectaron productos a granel con datos que todavía parecen estar en kilos.\n\n"
                "Antes de vender o comprar granel, ejecuta el script de migración a gramos y luego vuelve a abrir el sistema."
            )
    except Exception:
        logger.exception("No se pudo verificar el estado de migración de granel")
    window = LoginWindow()
    window.show()
    sys.exit(app.exec_())

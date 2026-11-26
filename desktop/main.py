"""Lanzador de escritorio del Mini Super.

Arranca SQL Server (si hace falta), levanta la API FastAPI en un puerto local
libre y abre la interfaz React dentro de una ventana nativa (WebView2).

Uso:
    .venv\\Scripts\\python.exe desktop\\main.py
    .venv\\Scripts\\python.exe desktop\\main.py --no-window   # solo servidor, para pruebas
    .venv\\Scripts\\python.exe desktop\\main.py --backup-auto # respaldo semanal (tarea de Windows)

La bandera ``--backup-auto`` es la que instala la tarea programada del legado
(poe_final_2.2.py:841-879 y 10684-10700): ejecuta el respaldo sin abrir Docker,
servidor ni ventana y termina con 0/1 como ``ejecutar_respaldo_automatico_cli``.
"""
from __future__ import annotations

import argparse
import logging
import os
import re
import socket
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop import setup_runtime

LOG_FILE = Path(tempfile.gettempdir()) / "mini_super_launcher.log"
TITULO_POR_DEFECTO = "Mini Super Doña Delfi Y Don Martin"
COMPOSE = ROOT / "compose.yaml"
INSTALADO = getattr(sys, "frozen", False) and COMPOSE.is_file()


LOGGER = logging.getLogger("mini_super_launcher")
LOGGER.setLevel(logging.INFO)


class _RedactarUsuario(logging.Filter):
    """Redacta nombres de usuario: ``usuario 'nombre'`` -> ``usuario <redactado>``."""

    _PATRON = re.compile(r"usuario\s+'[^']*'", re.IGNORECASE)

    def filter(self, record: logging.LogRecord) -> bool:
        mensaje = record.getMessage()
        redactado = self._PATRON.sub("usuario <redactado>", mensaje)
        if redactado != mensaje:
            record.msg = redactado
            record.args = ()
        return True


def _cargar_env_externo() -> None:
    """Carga %APPDATA%\\MiniSuper\\.env sin sobrescribir variables ya definidas."""
    base = os.getenv("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    ruta = Path(base) / "MiniSuper" / ".env"
    if ruta.is_file():
        load_dotenv(ruta, override=False)


# El .env externo se carga antes de cualquier import de backend.legacy.
if INSTALADO:
    setup_runtime.cargar_configuracion()
else:
    _cargar_env_externo()


def configurar_logging() -> None:
    """Un único FileHandler en %TEMP% (legacy.py detecta y respeta este handler)."""
    logging.basicConfig(
        filename=LOG_FILE,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    root = logging.getLogger()
    root.addFilter(_RedactarUsuario())
    # Cubre también la vía directa usada por log() (logger mini_super_launcher).
    LOGGER.addFilter(_RedactarUsuario())
    for handler in root.handlers:
        handler.addFilter(_RedactarUsuario())


def log(mensaje: str) -> None:
    """Deja constancia también en archivo para poder diagnosticar el .exe sin consola."""
    linea = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {mensaje}"
    print(linea, flush=True)
    try:
        LOGGER.info(linea)
    except Exception:
        pass


class Api:
    """Puente JS -> Python, expuesto al frontend como ``window.pywebview.api``."""

    def cerrar_app(self) -> None:
        """Cierra la ventana a petición del frontend.

        El legado hacía ``sys.exit()`` al tercer intento fallido de login
        (poe_final_2.2.py:8832-8836): la aplicación se cerraba por completo.
        Aquí el frontend decide cuándo llamar a este método y nosotros cerramos
        la ventana nativa; al destruirla, ``webview.start()`` retorna y el
        proceso termina limpiamente (el servidor local es un hilo daemon).
        """
        log("[Seguridad] 3 intentos fallidos: cerrando la aplicación (paridad con el legado).")
        try:
            import webview

            webview.destroy_window()
            log("[Seguridad] Ventana destruida correctamente.")
        except Exception as exc:
            log(f"[Seguridad] No se pudo destruir la ventana ({exc}); forzando salida.")
        # Si destroy_window() no terminó el proceso (p. ej. queda algún hilo no
        # daemon), una salida controlada con código 0 evita dejar la app colgada.
        sys.exit(0)


def _puerto_libre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def asegurar_base_de_datos() -> None:
    """Inicia Docker Desktop y el contenedor de SQL Server cuando sea necesario."""
    if os.getenv("TIENDA_SKIP_DOCKER") == "1":
        return
    if not INSTALADO:
        load_dotenv(ROOT / ".env", override=False)
    contenedor = os.getenv("DB_DOCKER_CONTAINER", "sqlserver_local")
    try:
        setup_runtime.iniciar_docker()
        estado = setup_runtime.docker(["inspect", "-f", "{{.State.Running}}", contenedor], 30)
        if estado.returncode == 0 and estado.stdout.strip() == "true":
            log(f"[BD] {contenedor} ya está en ejecución.")
            return
        log(f"[BD] Iniciando contenedor {contenedor}…")
        if setup_runtime.docker(["start", contenedor], 60).returncode:
            raise RuntimeError("El contenedor de SQL Server no pudo iniciarse.")
    except Exception as exc:
        if INSTALADO:
            raise
        log(f"[BD] No se pudo usar Docker ({exc}). Se continúa con la BD configurada.")


# 180 s intencionados: alineados con el bootstrap de 120 s (no reducir).
def esperar_servidor(puerto: int, timeout: float = 180) -> None:
    """Comprueba el servidor con un socket directo (sin urllib ni proxies)."""
    peticion = b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
    limite = time.time() + timeout
    while time.time() < limite:
        try:
            with socket.create_connection(("127.0.0.1", puerto), timeout=1) as conexion:
                conexion.sendall(peticion)
                primera_linea = conexion.recv(128).split(b"\r\n", 1)[0]
                if b"200" in primera_linea:
                    return
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError("El servidor local no respondió a tiempo.")


def titulo_aplicacion() -> str:
    """Título de la ventana: el ``APP_TITLE`` del legado (poe_final_2.2.py:70)."""
    try:
        from backend.legacy import legacy as modulo_legado

        return str(getattr(modulo_legado, "APP_TITLE", "") or TITULO_POR_DEFECTO)
    except Exception as exc:  # pragma: no cover - el legado ya se cargo para la API
        log(f"[Ventana] No se pudo leer APP_TITLE del legado: {exc}")
        return TITULO_POR_DEFECTO


def icono_ventana() -> str | None:
    """Convierte el logotipo del legado en un .ico para ``webview.start(icon=...)``.

    pywebview toma el icono en ``start`` (no en ``create_window``) y Windows
    necesita un .ico, aunque el legado guarde el logo como SVG (icono.svg).
    QtSvg ya forma parte de los hidden imports del empaquetado.
    """
    base = Path(getattr(sys, "_MEIPASS", ROOT))
    svg = base / "icono.svg"
    png = base / "2.png"
    destino = Path(tempfile.gettempdir()) / "mini_super_icono.ico"
    imagen = None
    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt5.QtGui import QImage, QPainter
        from PyQt5.QtSvg import QSvgRenderer

        if svg.is_file():
            render = QSvgRenderer(str(svg))
            if not render.isValid():
                raise RuntimeError("El SVG del logotipo no es válido")
            imagen = QImage(256, 256, QImage.Format_ARGB32)
            imagen.fill(0)
            pintor = QPainter(imagen)
            try:
                render.render(pintor)
            finally:
                pintor.end()
        elif png.is_file():
            imagen = QImage(str(png))
            if imagen.isNull():
                imagen = None
            else:
                imagen = imagen.scaled(256, 256)

        if imagen is not None and imagen.save(str(destino), "ICO"):
            return str(destino)
    except Exception as exc:
        log(f"[Ventana] No se pudo preparar el icono: {exc}")
    return None


def ejecutar_backup_auto() -> int:
    """Modo consola del legado: sólo espera la BD, prepara el esquema y respalda."""
    try:
        from backend.legacy import legacy as modulo_legado

        return int(modulo_legado.ejecutar_respaldo_automatico_cli())
    except Exception as exc:
        log(f"[Respaldos] Falló el respaldo automático: {exc}")
        print(f"Error en respaldo automático: {exc}", file=sys.stderr)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Mini Super - aplicación de escritorio")
    parser.add_argument("--no-window", action="store_true", help="No abrir la ventana (pruebas)")
    parser.add_argument("--port", type=int, default=0, help="Puerto fijo (0 = automático)")
    parser.add_argument(
        "--backup-auto",
        action="store_true",
        help="Ejecutar el respaldo automático semanal sin abrir la interfaz",
    )
    parser.add_argument("--respaldo-automatico", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    configurar_logging()

    # Igual que el __main__ del legado: la bandera se atiende ANTES de crear
    # QApplication, levantar Docker o abrir la ventana (poe_final_2.2.py:10698).
    if args.backup_auto or args.respaldo_automatico:
        raise SystemExit(ejecutar_backup_auto())

    if INSTALADO:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MiniSuper.Desktop")
        mutex = setup_runtime.instancia_unica()
        if mutex is None:
            return
        if not setup_runtime.READY.exists() and not setup_runtime.configurar_con_ventana(COMPOSE):
            return

    log("Mini Super · iniciando aplicación de escritorio…")
    asegurar_base_de_datos()

    puerto = args.port or _puerto_libre()

    import uvicorn
    from backend.app import app

    servidor = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=puerto,
            log_level="info",
            log_config=None,
            access_log=False,
        )
    )

    def iniciar_servidor() -> None:
        try:
            servidor.run()
        except Exception:
            log("Fallo en el servidor local:\n" + traceback.format_exc())

    hilo = threading.Thread(target=iniciar_servidor, daemon=True, name="servidor-local")
    hilo.start()

    # La espera a la BD (legacy.wait_for_db, 15 intentos x 3 s) la hace el
    # lifespan de backend.app, que es la unica fuente de verdad para uvicorn y
    # para este lanzador. No se llama aqui para no duplicar los reintentos ni
    # bloquear el hilo principal. Uvicorn ejecuta lifespan.startup() ANTES de
    # abrir el socket de escucha, por lo que este socket check (GET
    # /api/health) ya garantiza que la BD fue esperada, el esquema validado y
    # el banner de granel registrado antes de abrir la ventana.
    esperar_servidor(puerto)

    url = f"http://127.0.0.1:{puerto}/"
    log(f"Listo. Interfaz disponible en {url}")

    if args.no_window:
        log("Modo sin ventana: Ctrl+C para salir.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return

    import webview

    titulo = titulo_aplicacion()
    icono = icono_ventana()
    log(f"Ventana: {titulo} · icono={'sí' if icono else 'no'}")
    log("API JS registrada: window.pywebview.api.cerrar_app() (cierre al 3.er intento).")

    webview.create_window(
        titulo,
        url,
        width=1440,
        height=900,
        min_size=(1100, 700),
        resizable=True,
        fullscreen=True,
        background_color="#0f172a",
        js_api=Api(),
    )
    webview.start(icon=icono)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if not INSTALADO:
            raise
        LOGGER.exception("Error al iniciar Mini Super")
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, f"{exc}\n\nRegistro: {LOG_FILE}", "Mini Super", 0x10,
        )
        raise SystemExit(1) from None

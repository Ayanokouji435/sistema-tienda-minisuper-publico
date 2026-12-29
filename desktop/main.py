"""Lanzador de escritorio del Sistema Tienda MiniSuper.

Arranca SQL Server (si hace falta), levanta la API FastAPI en un puerto local
libre y abre la interfaz React dentro de una ventana nativa (WebView2).

Uso:
    .venv\\Scripts\\python.exe desktop\\main.py
    .venv\\Scripts\\python.exe desktop\\main.py --no-window   # solo servidor, para pruebas
    .venv\\Scripts\\python.exe desktop\\main.py --backup-auto # respaldo semanal (tarea de Windows)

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
from contextlib import contextmanager
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

LOG_FILE = Path(tempfile.gettempdir()) / "mini_super_launcher.log"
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


def configurar_logging() -> None:
    """Un único FileHandler en %TEMP%."""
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
    LOGGER.info(linea)


def _puerto_libre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def asegurar_base_de_datos() -> None:
    """Inicia Docker Desktop y el contenedor de SQL Server cuando sea necesario."""
    from desktop import setup_runtime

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


@contextmanager
def servidor_local(servidor, timeout: float = 180):
    """Mantiene la API activa mientras se usa la ventana y espera el cierre de la BD."""

    def iniciar() -> None:
        try:
            servidor.run()
        except Exception:
            LOGGER.exception("Fallo en el servidor local")

    hilo = threading.Thread(target=iniciar, daemon=True, name="servidor-local")
    hilo.start()
    try:
        limite = time.monotonic() + timeout
        # Uvicorn marca su propio arranque al completar el lifespan y abrir el puerto.
        while not servidor.started:
            if not hilo.is_alive():
                raise RuntimeError("No se pudo iniciar el servidor local. Revisa el registro.")
            if time.monotonic() >= limite:
                raise RuntimeError("El servidor local no respondió a tiempo.")
            hilo.join(0.1)
        yield
    finally:
        servidor.should_exit = True
        if servidor.started:
            hilo.join()


def icono_ventana() -> str:
    """Windows siempre usa el icono neutro del programa."""
    return str(ROOT / "desktop" / "tienda.ico")


def ejecutar_backup_auto() -> int:
    """Modo consola de la tienda: sólo espera la BD, prepara el esquema y respalda."""
    try:
        from backend.respaldos import ejecutar_respaldo_automatico_cli

        return int(ejecutar_respaldo_automatico_cli())
    except Exception as exc:
        LOGGER.exception("Falló el respaldo automático")
        print(f"Error en respaldo automático: {exc}", file=sys.stderr)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Sistema Tienda MiniSuper - aplicación de escritorio"
    )
    parser.add_argument("--no-window", action="store_true", help="No abrir la ventana (pruebas)")
    parser.add_argument("--configurar", action="store_true", help="Preparar la instalación y salir")
    parser.add_argument("--port", type=int, default=0, help="Puerto fijo (0 = automático)")
    parser.add_argument(
        "--backup-auto",
        action="store_true",
        help="Ejecutar el respaldo automático semanal sin abrir la interfaz",
    )
    parser.add_argument("--respaldo-automatico", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    from desktop import setup_runtime

    configurar_logging()
    # Cargar el entorno antes de que backend.config lea los datos de conexión.
    if INSTALADO:
        setup_runtime.cargar_configuracion()
    else:
        _cargar_env_externo()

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

    if args.configurar:
        return

    log("Sistema Tienda MiniSuper · iniciando aplicación de escritorio…")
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

    with servidor_local(servidor):
        ejecutar_interfaz(puerto, args.no_window)
    if actualizador := getattr(app.state, "actualizador", None):
        actualizador.finalizar()


def ejecutar_interfaz(puerto: int, sin_ventana: bool) -> None:
    url = f"http://127.0.0.1:{puerto}/"
    log(f"Listo. Interfaz disponible en {url}")

    if sin_ventana:
        log("Modo sin ventana: Ctrl+C para salir.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return

    import webview

    from backend.branding import leer_marca

    # WebView2 cancela los CSV, PDF y Excel antes de abrir «Guardar como» si se omite.
    webview.settings["ALLOW_DOWNLOADS"] = True
    marca = leer_marca()
    titulo = marca.titulo
    icono = icono_ventana()
    log(f"Ventana: {titulo} · icono={'sí' if icono else 'no'}")

    ventana = webview.create_window(
        titulo,
        url,
        width=1440,
        height=900,
        min_size=(1100, 700),
        resizable=True,
        fullscreen=True,
        background_color="#0f172a",
    )
    if INSTALADO:
        from backend.app import app
        from desktop.actualizaciones import Actualizador
        from desktop.setup_runtime import DATA

        app.state.actualizador = Actualizador(
            app.version, DATA.parent / "Actualizaciones", ventana.destroy
        )
        app.state.actualizador.iniciar()
    webview.start(icon=icono)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if not INSTALADO:
            raise
        LOGGER.exception("Error al iniciar Sistema Tienda MiniSuper")
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            None,
            f"{exc}\n\nRegistro: {LOG_FILE}",
            "Sistema Tienda MiniSuper",
            0x10,
        )
        raise SystemExit(1) from None

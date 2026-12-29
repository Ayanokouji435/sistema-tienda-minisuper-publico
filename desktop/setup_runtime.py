"""Arranque de Docker y configuración inicial de la edición instalada."""

from __future__ import annotations

import ctypes
import os
import secrets
import shutil
import socket
import subprocess
import time
from pathlib import Path

from dotenv import dotenv_values

LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
DATA = LOCAL / "MiniSuper" / "Datos"
CONFIG = DATA / ".env"
# Identifica instalaciones que ya pasaron por el alta del dueño.
READY = DATA / "configurado-0005"
PROJECT = "minisuper-instalado"
CONTAINER = "minisuper_sqlserver"
DATABASE = "Gestion_completa_2"
PORT = "14339"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def docker_cli() -> str:
    roots = (
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker",
        LOCAL / "Programs" / "DockerDesktop",
    )
    for root in roots:
        cli = root / "resources" / "bin" / "docker.exe"
        if cli.is_file():
            return str(cli)
    return shutil.which("docker") or "docker"


def docker(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        [docker_cli(), *args],
        check=False,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        creationflags=NO_WINDOW,
    )


def motor_listo() -> bool:
    try:
        return docker(["info", "--format", "{{.OSType}}"], 8).stdout.strip() == "linux"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def iniciar_docker() -> None:
    if motor_listo():
        return
    try:
        iniciado = docker(["desktop", "start", "--detach"], 30).returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        iniciado = False
    if not iniciado:
        ruta_cli = Path(docker_cli()).resolve()
        ejecutable = ruta_cli.parent.parent.parent / "Docker Desktop.exe"
        if not ejecutable.is_file():
            raise RuntimeError(
                "Falta un componente. Vuelve a abrir el instalador de MiniSuper para repararlo."
            )
        subprocess.Popen([str(ejecutable)])
    limite = time.monotonic() + 180
    while time.monotonic() < limite:
        if motor_listo():
            return
        time.sleep(2)
    raise RuntimeError(
        "La tienda sigue esperando a Docker Desktop. Revisa si hay un aviso pendiente "
        "en su ventana y pulsa Reintentar."
    )


def cargar_configuracion() -> None:
    if not CONFIG.is_file():
        if READY.exists():
            raise RuntimeError(
                "No se encontró la configuración de tu tienda. Para proteger los datos, "
                "se detuvo el inicio. Solicita ayuda para recuperar la configuración."
            )
        return
    valores = dotenv_values(CONFIG, interpolate=False)
    if not all(valores.get(k) for k in ("DB_SERVER", "DB_NAME", "DB_USER", "DB_PASS", "DB_DOCKER_CONTAINER", "JWT_SECRET")):
        raise RuntimeError(
            "La configuración de la tienda está incompleta. Solicita ayuda para recuperarla. "
            "Se conservaron los datos existentes."
        )
    os.environ.update({k: v for k, v in valores.items() if v is not None})
    os.environ["FACTURAS_COMPRAS_DIR"] = str(DATA / "Facturas")
    os.environ["RESPALDOS_BD_DIR"] = str(DATA / "Respaldos")
    os.environ["BACKUP_TASK_NAME"] = "Mini Super instalado - respaldo semanal"
    cli = Path(docker_cli())
    if cli.is_absolute():
        ruta = os.environ.get("PATH", "")
        if str(cli.parent) not in ruta.split(os.pathsep):
            os.environ["PATH"] = str(cli.parent) + os.pathsep + ruta


def _puerto_nuevo() -> str:
    """Elegir una sola vez el puerto local y conservarlo al volver a abrir la tienda."""
    with socket.socket() as prueba:
        try:
            prueba.bind(("127.0.0.1", int(PORT)))
        except OSError:
            prueba.bind(("127.0.0.1", 0))
        return str(prueba.getsockname()[1])


def crear_configuracion() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if not CONFIG.exists() and not READY.exists():
        puerto = _puerto_nuevo()
        valores = {
            "DB_SERVER": f"127.0.0.1,{puerto}",
            "DB_NAME": DATABASE,
            "DB_USER": "sa",
            "DB_PASS": "Aa1!" + secrets.token_urlsafe(32),
            "JWT_SECRET": secrets.token_urlsafe(48),
            "DB_DOCKER_PORT": puerto,
            "DB_DOCKER_CONTAINER": CONTAINER,
            "MSSQL_PID": "Express",
            "COOKIE_SECURE": "auto",
            "ALLOW_PUBLIC_REGISTER": "false",
        }
        borrador = CONFIG.with_suffix(".tmp")
        borrador.write_text("".join(f"{k}={v}\n" for k, v in valores.items()), encoding="utf-8")
        borrador.replace(CONFIG)
    cargar_configuracion()


def preparar_base(archivo_compose: Path, avance) -> bool:
    from scripts import migrar

    avance("Preparando esta computadora para la tienda…")
    crear_configuracion()
    avance("Iniciando Docker Desktop. Si aparece una ventana con condiciones de uso, revísalas para continuar.")
    iniciar_docker()
    contenedor = os.environ["DB_DOCKER_CONTAINER"]
    if contenedor != CONTAINER:
        # Una conexión externa ya configurada no pertenece al proyecto Compose del instalador.
        from backend import db

        avance("Comprobando la conexión de la tienda…")
        if docker(["start", contenedor], 60).returncode:
            raise RuntimeError("No se pudo iniciar el contenedor configurado para la tienda.")
        db.wait_for_db(40, 3)
        return _comprobar_tienda(os.environ["DB_NAME"])
    base = ["compose", "--project-name", PROJECT, "-f", str(archivo_compose)]
    avance("Preparando el almacenamiento de la tienda. La primera descarga puede tardar varios minutos.")
    if docker([*base, "up", "-d", "--wait", "sqlserver"], 1800).returncode:
        raise RuntimeError(
            "No se pudo preparar el almacenamiento. Comprueba tu conexión a internet "
            "y el espacio disponible en el disco. Después pulsa Reintentar."
        )
    avance("Preparando los registros de ventas, productos y empleados…")
    if docker([*base, "run", "--rm", "sql-init"], 300).returncode:
        raise RuntimeError(
            "No se pudieron preparar los registros de la tienda. Pulsa Reintentar."
        )
    avance("Comprobando la versión de tu tienda…")
    if migrar.aplicar(DATABASE):
        raise RuntimeError("No se pudo actualizar la tienda. Pulsa Reintentar.")
    return _comprobar_tienda(DATABASE)


def _comprobar_tienda(nombre_bd: str) -> bool:
    from scripts import crear_dueno

    cn = crear_dueno._conectar(nombre_bd)
    try:
        cur = cn.cursor()
        crear_dueno._validar_esquema(cur)
        return crear_dueno.hay_dueno(cur)
    finally:
        cn.close()


def configurar_con_ventana(archivo_compose: Path) -> bool:
    from desktop.asistente import Asistente

    return Asistente(archivo_compose).ejecutar()


def instancia_unica():
    """Conserva el mutex hasta que termine el proceso en Windows."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, r"Local\MiniSuper.Instalado")
    if not mutex:
        raise ctypes.WinError()
    return None if ctypes.get_last_error() == 183 else mutex

"""Arranque de Docker y configuración inicial de la edición instalada."""

from __future__ import annotations

import ctypes
import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path

from dotenv import load_dotenv

LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
DATA = LOCAL / "MiniSuper" / "Datos"
CONFIG = DATA / ".env"
# Una actualización del esquema debe pasar por el asistente una vez.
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
                "Abre Docker Desktop y comprueba que esté instalado el motor Linux con WSL 2."
            )
        subprocess.Popen([str(ejecutable)])
    limite = time.monotonic() + 180
    while time.monotonic() < limite:
        if motor_listo():
            return
        time.sleep(2)
    raise RuntimeError(
        "Docker no tiene activo el motor Linux. Abre Docker Desktop y completa su inicio."
    )


def cargar_configuracion() -> None:
    if not CONFIG.is_file():
        return
    load_dotenv(CONFIG, override=True, interpolate=False)
    os.environ["FACTURAS_COMPRAS_DIR"] = str(DATA / "Facturas")
    os.environ["RESPALDOS_BD_DIR"] = str(DATA / "Respaldos")
    os.environ["BACKUP_TASK_NAME"] = "Mini Super instalado - respaldo semanal"
    cli = Path(docker_cli())
    if cli.is_absolute():
        ruta = os.environ.get("PATH", "")
        if str(cli.parent) not in ruta.split(os.pathsep):
            os.environ["PATH"] = str(cli.parent) + os.pathsep + ruta


def crear_configuracion() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    if not CONFIG.exists():
        valores = {
            "DB_SERVER": f"127.0.0.1,{PORT}",
            "DB_NAME": DATABASE,
            "DB_USER": "sa",
            "DB_PASS": "Aa1!" + secrets.token_urlsafe(32),
            "JWT_SECRET": secrets.token_urlsafe(48),
            "DB_DOCKER_PORT": PORT,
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

    avance("Preparando la configuración local…")
    crear_configuracion()
    avance("Iniciando Docker Desktop. Si es la primera vez, revisa su ventana…")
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
    avance("Descargando o iniciando SQL Server. Esto puede tardar varios minutos…")
    if docker([*base, "up", "-d", "--wait", "sqlserver"], 1800).returncode:
        raise RuntimeError(
            f"SQL Server no inició. Comprueba Docker Desktop y que el puerto {PORT} esté libre."
        )
    avance("Creando el esquema de la tienda…")
    if docker([*base, "run", "--rm", "sql-init"], 300).returncode:
        raise RuntimeError(
            "No se pudo crear el esquema. Consulta el registro del contenedor en Docker Desktop."
        )
    avance("Aplicando las migraciones…")
    if migrar.aplicar(DATABASE):
        raise RuntimeError("No se pudieron aplicar las migraciones.")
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

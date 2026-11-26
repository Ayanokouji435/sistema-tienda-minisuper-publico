"""Arranque de Docker y configuración inicial de la edición instalada."""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import ctypes
import logging
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time
import tkinter as tk
from tkinter import messagebox, ttk

from dotenv import load_dotenv

LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
DATA = LOCAL / "MiniSuper" / "Datos"
CONFIG = DATA / ".env"
READY = DATA / "configurado"
PROJECT = "minisuper-instalado"
CONTAINER = "minisuper_sqlserver"
DATABASE = "Gestion_completa_2"
PORT = "14339"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOG = logging.getLogger(__name__)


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
        [docker_cli(), *args], capture_output=True, text=True, errors="replace",
        timeout=timeout, creationflags=NO_WINDOW,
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
            raise RuntimeError("Abre Docker Desktop y comprueba que esté instalado el motor Linux con WSL 2.")
        subprocess.Popen([str(ejecutable)])
    limite = time.monotonic() + 180
    while time.monotonic() < limite:
        if motor_listo():
            return
        time.sleep(2)
    raise RuntimeError("Docker no tiene activo el motor Linux. Abre Docker Desktop y completa su inicio.")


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
    from scripts import crear_dueno, migrar

    avance("Preparando la configuración local…")
    crear_configuracion()
    avance("Iniciando Docker Desktop. Si es la primera vez, revisa su ventana…")
    iniciar_docker()
    base = ["compose", "--project-name", PROJECT, "-f", str(archivo_compose)]
    avance("Descargando o iniciando SQL Server. Esto puede tardar varios minutos…")
    if docker([*base, "up", "-d", "--wait", "sqlserver"], 1800).returncode:
        raise RuntimeError(f"SQL Server no inició. Comprueba Docker Desktop y que el puerto {PORT} esté libre.")
    avance("Creando el esquema de la tienda…")
    if docker([*base, "run", "--rm", "sql-init"], 300).returncode:
        raise RuntimeError("No se pudo crear el esquema. Consulta el registro del contenedor en Docker Desktop.")
    avance("Aplicando las migraciones…")
    if migrar.aplicar(DATABASE):
        raise RuntimeError("No se pudieron aplicar las migraciones.")
    cn = crear_dueno._conectar(DATABASE)
    try:
        cur = cn.cursor()
        crear_dueno._validar_esquema(cur)
        return crear_dueno.hay_dueno(cur)
    finally:
        cn.close()


def configurar_con_ventana(archivo_compose: Path) -> bool:
    from scripts import crear_dueno

    ui = tk.Tk()
    ui.title("Mini Super · Configuración")
    ui.resizable(False, False)
    panel = ttk.Frame(ui, padding=22)
    panel.pack(fill="both", expand=True)
    ttk.Label(panel, text="Preparar Mini Super", font=("Segoe UI", 17, "bold")).pack(anchor="w")
    aviso = tk.StringVar(value="Preparando…")
    ttk.Label(panel, textvariable=aviso, wraplength=470, width=66).pack(anchor="w", pady=(10, 8))
    barra = ttk.Progressbar(panel, length=460, mode="indeterminate")
    barra.pack(fill="x", pady=(0, 10))
    campos = ttk.Frame(panel)
    acciones = ttk.Frame(panel)
    acciones.pack(side="bottom", anchor="e")
    continuar = ttk.Button(acciones, text="Reintentar")
    continuar.pack(side="right")
    entradas = {}
    for fila, (nombre, etiqueta) in enumerate((
        ("usuario", "Usuario"), ("nombre", "Nombre visible"),
        ("password", "Contraseña"), ("confirmacion", "Repite la contraseña"),
    )):
        ttk.Label(campos, text=etiqueta).grid(row=fila, column=0, sticky="w", padx=(0, 12), pady=4)
        entrada = ttk.Entry(campos, width=31, show="*" if fila >= 2 else "")
        entrada.grid(row=fila, column=1, sticky="w", pady=4)
        entradas[nombre] = entrada
    listo = False
    futuro: Future | None = None
    progreso = "Preparando…"

    def avance(texto: str) -> None:
        nonlocal progreso
        progreso = texto

    def terminar() -> None:
        nonlocal listo
        READY.touch()
        listo = True
        ui.destroy()

    def guardar_dueno() -> None:
        datos = {nombre: entrada.get() for nombre, entrada in entradas.items()}
        if datos["password"] != datos["confirmacion"]:
            messagebox.showwarning("Mini Super", "Las contraseñas no coinciden.", parent=ui)
            return
        try:
            crear_dueno.registrar_dueno(
                DATABASE, datos["usuario"].strip(), datos["nombre"].strip(), datos["password"],
            )
            terminar()
        except SystemExit as exc:
            messagebox.showwarning("Mini Super", str(exc), parent=ui)
        except Exception:
            LOG.exception("No se pudo registrar el primer dueño")
            messagebox.showerror("Mini Super", "No se pudo guardar el dueño. Revisa SQL Server e inténtalo de nuevo.", parent=ui)

    def revisar() -> None:
        aviso.set(progreso)
        if futuro is None or not futuro.done():
            ui.after(150, revisar)
            return
        barra.stop()
        try:
            existente = futuro.result()
            if existente:
                terminar()
                return
        except RuntimeError as exc:
            LOG.error("Falló la configuración: %s", exc)
            aviso.set(str(exc))
            continuar.state(["!disabled"])
            return
        except (Exception, SystemExit):
            LOG.exception("Falló la configuración")
            aviso.set("No se pudo preparar la base. Revisa mini_super_launcher.log en %TEMP% y vuelve a intentar.")
            continuar.state(["!disabled"])
            return
        aviso.set("Crea la cuenta del dueño. La contraseña debe tener al menos 10 caracteres.")
        campos.pack(anchor="w", pady=(0, 12))
        entradas["usuario"].focus()
        continuar.configure(text="Guardar y abrir Mini Super", command=guardar_dueno)
        continuar.state(["!disabled"])

    def iniciar() -> None:
        nonlocal futuro
        continuar.state(["disabled"])
        barra.start(12)
        futuro = trabajador.submit(preparar_base, archivo_compose, avance)
        ui.after(150, revisar)

    def cerrar() -> None:
        if futuro and not futuro.done():
            messagebox.showinfo("Mini Super", "Espera a que termine el paso actual para cerrar.", parent=ui)
        else:
            ui.destroy()

    with ThreadPoolExecutor(max_workers=1) as trabajador:
        continuar.configure(command=iniciar)
        ui.protocol("WM_DELETE_WINDOW", cerrar)
        iniciar()
        ui.mainloop()
    return listo


def instancia_unica():
    """Conserva el mutex hasta que termine el proceso en Windows."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, r"Local\MiniSuper.Instalado")
    if not mutex:
        raise ctypes.WinError()
    return None if ctypes.get_last_error() == 183 else mutex

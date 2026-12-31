"""Cada tienda independiente se abre en un proceso local con su propio contexto."""

import hashlib
import hmac
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import UUID

import pyodbc

from scripts import migrar


def nombre_base(clave: UUID):
    return "MiniSuper_" + clave.hex


def preparar(clave: UUID, cuenta):
    """Solo crea una base nueva con un identificador generado por el sistema."""
    from scripts import crear_dueno

    nombre = nombre_base(clave)
    lotes = migrar.lotes((migrar.ROOT / "sql" / "233.sql").read_text(encoding="utf-16"))
    inicio = lotes.index("USE [Gestion_completa_2]")
    fin = lotes.index("USE [master]", inicio)
    cn = migrar.conectar("master")
    creada = False
    try:
        cn.autocommit = True
        cur = cn.cursor()
        cur.execute(f"CREATE DATABASE [{nombre}]")
        creada = True
        for lote in lotes[inicio:fin]:
            migrar.ejecutar_lote(cur, lote.replace("Gestion_completa_2", nombre))
        cur.execute("USE [master]")
        if migrar.aplicar(nombre):
            raise RuntimeError("No se completó la preparación de la sucursal.")
        crear_dueno.registrar_dueno(nombre, cuenta.usuario, cuenta.nombre, cuenta.password)
    except (Exception, SystemExit):
        # No existe aún entrada en el directorio. Nunca eliminar si CREATE falló.
        if creada:
            cn.execute("USE [master]")
            cn.execute(f"DROP DATABASE [{nombre}]")
        raise
    finally:
        cn.close()


def seleccionar(clave: UUID, datos: Path):
    """Validar el directorio de matriz antes de importar la configuración de la API."""
    principal = os.environ["DB_NAME"]
    # En una tarea programada el motor puede seguir recuperando la matriz.
    limite = time.monotonic() + 90
    while True:
        try:
            cn = migrar.conectar(principal)
            break
        except pyodbc.OperationalError:
            if time.monotonic() >= limite:
                raise
            time.sleep(2)
    try:
        nombre = cn.cursor().execute("SELECT nombre FROM dbo.tienda_local WHERE clave=?", str(clave)).fetchval()
    finally:
        cn.close()
    if not nombre:
        raise RuntimeError("La sucursal no pertenece a esta instalación.")
    carpeta = datos / "Sucursales" / clave.hex
    carpeta.mkdir(parents=True, exist_ok=True)
    secreto = os.environ.get("JWT_SECRET")
    if not secreto:
        raise RuntimeError("No se pudo iniciar la sesión independiente.")
    os.environ.update(
        DB_NAME=nombre_base(clave), MINISUPER_SEDE=clave.hex, MINISUPER_NOMBRE=nombre,
        JWT_SECRET=hmac.digest(secreto.encode(), ("sede:" + clave.hex).encode(), hashlib.sha256).hex(),
        TIENDA_BRANDING_FILE=str(carpeta / "identidad.json"),
        FACTURAS_COMPRAS_DIR=str(carpeta / "Facturas"), RESPALDOS_BD_DIR=str(carpeta / "Respaldos"),
        BACKUP_TASK_NAME="Mini Super - " + clave.hex,
        ALLOW_PUBLIC_REGISTER="false",
    )


def abrir(clave: UUID | None):
    comando = [sys.executable]
    if not getattr(sys, "frozen", False):
        comando.append(str(Path(__file__).resolve().with_name("main.py")))
    comando.append("--otra-caja")
    if clave and (getattr(sys, "frozen", False) or os.getenv("MINISUPER_SEDE") != clave.hex):
        comando.extend(["--sede", clave.hex])
    subprocess.Popen(comando, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

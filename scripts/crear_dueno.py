r"""Crea el primer usuario DUENO de una instalación nueva.

La base distribuida solo contiene el esquema: no trae empleados, productos,
ventas ni contraseñas. Este script crea el único DUENO inicial y los catálogos
técnicos mínimos que el sistema necesita para operar (estatus y el cliente
"Público general"). No crea productos, categorías, compras ni ventas.

Uso:
    .venv\Scripts\python.exe scripts\crear_dueno.py
    .venv\Scripts\python.exe scripts\crear_dueno.py --usuario dueno --nombre "Dueño"

La contraseña se escribe de forma oculta. Nunca se guarda en texto plano.
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import bcrypt
import pyodbc
from dotenv import load_dotenv

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.roles import CAMPOS, ROLES_PREDEFINIDOS

ROOT = Path(__file__).resolve().parents[1]
USUARIO_RE = re.compile(r"^[A-Za-z0-9._-]{3,80}$")
MIGRACIONES_REQUERIDAS = {"0001", "0002", "0003", "0004", "0005"}


def _cargar_entorno() -> None:
    load_dotenv(ROOT / ".env", override=False)
    if not os.getenv("DB_PASS"):
        raise SystemExit(
            "Falta DB_PASS. Copia .env.example a .env y completa la conexión "
            "antes de crear el dueño."
        )


def _driver() -> str:
    instalados = {d.lower(): d for d in pyodbc.drivers()}
    for preferido in (
        "ODBC Driver 18 for SQL Server",
        "ODBC Driver 17 for SQL Server",
        "SQL Server Native Client 11.0",
    ):
        if preferido.lower() in instalados:
            return instalados[preferido.lower()]
    raise SystemExit(
        "No se encontró el controlador ODBC de SQL Server. Instala "
        "'Microsoft ODBC Driver 18 for SQL Server' y vuelve a intentar."
    )


def _conectar(db: str) -> pyodbc.Connection:
    cadena = ";".join(
        [
            f"DRIVER={{{_driver()}}}",
            f"SERVER={os.getenv('DB_SERVER', '127.0.0.1,1433')}",
            f"DATABASE={db}",
            f"UID={os.getenv('DB_USER', 'sa')}",
            f"PWD={os.getenv('DB_PASS', '')}",
            "Encrypt=no",
            "TrustServerCertificate=yes",
        ]
    )
    return pyodbc.connect(cadena, timeout=15, autocommit=False)


def _validar_esquema(cur: pyodbc.Cursor) -> None:
    faltantes = [
        tabla
        for tabla in ("empleado", "estatus", "cliente", "schema_migrations")
        if not cur.execute("SELECT OBJECT_ID(?, N'U');", (f"dbo.{tabla}",)).fetchone()[0]
    ]
    if faltantes:
        raise SystemExit(
            "La base no tiene el esquema completo (faltan: "
            + ", ".join(faltantes)
            + "). Ejecuta primero sql/233.sql y las migraciones."
        )

    versiones = {
        str(fila[0]).strip()
        for fila in cur.execute("SELECT version FROM dbo.schema_migrations;").fetchall()
    }
    if not MIGRACIONES_REQUERIDAS.issubset(versiones):
        raise SystemExit(
            "Faltan migraciones de seguridad. Ejecuta:\n"
            "  .venv\\Scripts\\python.exe scripts\\migrar.py --db "
            + os.getenv("DB_NAME", "Gestion_completa_2")
            + " --allow-prod --confirmar "
            + os.getenv("DB_NAME", "Gestion_completa_2")
        )


def _sembrar_catalogos_minimos(cur: pyodbc.Cursor) -> None:
    """Inserta solo catálogos técnicos; nunca datos comerciales de ejemplo."""
    cur.execute(
        """
        IF NOT EXISTS (SELECT 1 FROM dbo.estatus WHERE id_estatus = 1)
            INSERT INTO dbo.estatus (id_estatus, nombre) VALUES (1, 'Activo');
        IF NOT EXISTS (SELECT 1 FROM dbo.estatus WHERE id_estatus = 2)
            INSERT INTO dbo.estatus (id_estatus, nombre) VALUES (2, 'Inactivo');
        """
    )
    cur.execute(
        """
        IF NOT EXISTS (
            SELECT 1 FROM dbo.cliente
            WHERE nombre IN ('Público general', 'Publico general')
              AND ISNULL(eliminado, 0) = 0
        )
            INSERT INTO dbo.cliente (nombre, id_estatus)
            VALUES ('Público general', 1);
        """
    )


def _leer_password(password_stdin: bool) -> str:
    if password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Contraseña del dueño (no se muestra): ")
        confirmacion = getpass.getpass("Repite la contraseña: ")
        if password != confirmacion:
            raise SystemExit("Las contraseñas no coinciden.")
    if len(password) < 10:
        raise SystemExit("La contraseña debe tener al menos 10 caracteres.")
    return password


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Crea el primer usuario DUENO de una instalación nueva."
    )
    parser.add_argument("--usuario", help="Usuario de acceso (3-80 caracteres).")
    parser.add_argument("--nombre", default="Dueño", help="Nombre visible del dueño.")
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Lee la contraseña de la entrada estándar (para automatización).",
    )
    parser.add_argument("--db", default=os.getenv("DB_NAME", "Gestion_completa_2"))
    args = parser.parse_args()

    _cargar_entorno()
    usuario = (args.usuario or input("Usuario del dueño: ")).strip()
    nombre = (args.nombre or "Dueño").strip()
    password = _leer_password(args.password_stdin)
    registrar_dueno(args.db, usuario, nombre, password)

    print()
    print("Listo: se creó el DUENO inicial y los catálogos técnicos mínimos.")
    print(f"Usuario: {usuario}")
    print("Contraseña: la que escribiste (no se muestra ni se guarda en texto plano).")
    print(
        "Abre la aplicación y cambia la contraseña desde el catálogo de empleados si lo necesitas."
    )
    return 0


def hay_dueno(cur: pyodbc.Cursor) -> bool:
    return bool(
        cur.execute(
            """
        SELECT 1 FROM dbo.empleado WITH (UPDLOCK, HOLDLOCK)
        WHERE rol = 'DUENO' AND ISNULL(eliminado, 0) = 0
          AND ISNULL(id_estatus, 1) = 1;
        """
        ).fetchone()
    )


@dataclass(frozen=True)
class Cuenta:
    usuario: str
    nombre: str
    password: str = field(repr=False)
    rol: str

    def validar(self, *, titular: bool = False) -> None:
        if self.rol not in ({"DUENO"} if titular else ROLES_PREDEFINIDOS):
            raise ValueError("Elige un rol de empleado válido.")
        if not USUARIO_RE.fullmatch(self.usuario):
            raise ValueError("El usuario requiere de 3 a 80 letras, números, puntos o guiones.")
        if not self.nombre.strip() or len(self.nombre) > 120:
            raise ValueError("El nombre debe tener entre 1 y 120 caracteres.")
        if (
            not self.password.strip()
            or len(self.password) < 10
            or len(self.password.encode("utf-8")) > 72
        ):
            raise ValueError("Usa una contraseña de al menos 10 caracteres y máximo 72 bytes.")


def registrar_dueno(
    db: str,
    usuario: str,
    nombre: str,
    password: str,
    *,
    guardar_identidad: Callable[[], None] | None = None,
    empleados: tuple[Cuenta, ...] = (),
) -> None:
    cuentas = (Cuenta(usuario, nombre, password, "DUENO"), *empleados)
    usuarios = set()
    for indice, cuenta in enumerate(cuentas):
        try:
            cuenta.validar(titular=indice == 0)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        if cuenta.usuario.casefold() in usuarios:
            raise SystemExit("Cada cuenta debe tener un usuario diferente.")
        usuarios.add(cuenta.usuario.casefold())
    hashes = [
        bcrypt.hashpw(c.password.encode("utf-8"), bcrypt.gensalt()).decode("ascii") for c in cuentas
    ]

    try:
        cn = _conectar(db)
    except pyodbc.Error as exc:
        raise SystemExit(
            "No se pudo conectar a SQL Server. Revisa .env, que el contenedor "
            "esté encendido y que la base exista. Detalle: " + str(exc).splitlines()[0]
        ) from None

    try:
        cur = cn.cursor()
        _validar_esquema(cur)
        if cur.execute(
            "SELECT 1 FROM dbo.empleado WITH (UPDLOCK, HOLDLOCK) WHERE rol = 'DUENO'"
        ).fetchone():
            raise SystemExit("La tienda ya tiene un dueño. El asistente no puede reemplazarlo.")
        _sembrar_catalogos_minimos(cur)
        for cuenta, clave in zip(cuentas, hashes, strict=True):
            if cur.execute(
                "SELECT 1 FROM dbo.empleado WITH (UPDLOCK, HOLDLOCK) WHERE usuario = ?",
                (cuenta.usuario,),
            ).fetchone():
                raise SystemExit(f"El usuario {cuenta.usuario} ya existe. Elige otro.")
            permisos = ROLES_PREDEFINIDOS.get(cuenta.rol, {})
            valores = [int(cuenta.rol == "DUENO" or permisos[campo]) for campo in CAMPOS]
            cur.execute(
                """
                INSERT INTO dbo.empleado (
                    nombre, usuario, [password], password_hash, rol,
                    puede_ver_productos, puede_ver_stock, puede_ver_ventas,
                    puede_crear_ventas, puede_crear_compras, puede_editar_inventario,
                    puede_gestionar_promociones, puede_gestionar_empleados,
                    puede_gestionar_categorias, puede_ajustar_inventario,
                    puede_exportar_reportes, eliminado, id_estatus, password_actualizada_en
                ) VALUES (?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, SYSUTCDATETIME())
                """,
                (cuenta.nombre, cuenta.usuario, clave, cuenta.rol, *valores),
            )
        if guardar_identidad:
            guardar_identidad()
        cn.commit()
    except SystemExit:
        cn.rollback()
        raise
    except Exception:
        cn.rollback()
        raise
    finally:
        cn.close()


if __name__ == "__main__":
    raise SystemExit(main())

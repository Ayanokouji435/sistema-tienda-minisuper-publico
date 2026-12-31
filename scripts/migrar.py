"""Aplica migraciones SQL versionadas sobre la base configurada.

Reglas:
- Solo bases cuyo nombre termina en ``_test``, salvo ``--allow-prod``.
- El lote de migraciones pendientes se confirma en una sola transacción.
- ``--down VERSION`` ejecuta el ``.down.sql`` y elimina el registro.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

import pyodbc
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "sql" / "migrations"
VERSION_RE = re.compile(r"^(\d{4})_(.+)\.up\.sql$")


def conectar(db: str) -> pyodbc.Connection:
    load_dotenv(ROOT / ".env")
    partes = {
        "DRIVER": "{ODBC Driver 18 for SQL Server}",
        "SERVER": os.getenv("DB_SERVER", "127.0.0.1,1433"),
        "DATABASE": db,
        "UID": os.getenv("DB_USER", "sa"),
        "PWD": os.getenv("DB_PASS", ""),
        "TrustServerCertificate": "yes",
        "Encrypt": "no",
    }
    cadena = ";".join(f"{clave}={valor}" for clave, valor in partes.items())
    return pyodbc.connect(cadena, timeout=30, autocommit=False)


def lotes(sql: str) -> list[str]:
    """Divide un script por lineas GO, como sqlcmd."""
    resultado: list[str] = []
    actual: list[str] = []
    for linea in sql.splitlines():
        if re.match(r"^\s*GO\s*$", linea, re.IGNORECASE):
            if actual:
                resultado.append("\n".join(actual))
                actual = []
            continue
        actual.append(linea)
    if actual:
        resultado.append("\n".join(actual))
    return [lote for lote in resultado if lote.strip()]


def asegurar_tabla(cur: pyodbc.Cursor) -> None:
    cur.execute("""
        IF OBJECT_ID(N'dbo.schema_migrations', N'U') IS NULL
        CREATE TABLE dbo.schema_migrations (
            version NVARCHAR(20) NOT NULL PRIMARY KEY,
            nombre NVARCHAR(200) NOT NULL,
            aplicada_en DATETIME2 NOT NULL DEFAULT SYSDATETIME()
        );
    """)


def aplicadas(cur: pyodbc.Cursor) -> set[str]:
    cur.execute("SELECT version FROM dbo.schema_migrations;")
    return {fila[0] for fila in cur.fetchall()}


def descubrir() -> list[tuple[str, str, Path, Path]]:
    encontradas: list[tuple[str, str, Path, Path]] = []
    for ruta in sorted(MIGRATIONS.glob("*.up.sql")):
        match = VERSION_RE.match(ruta.name)
        if not match:
            raise SystemExit(f"Nombre de migracion invalido: {ruta.name}")
        version, nombre = match.groups()
        down = ruta.with_name(f"{version}_{nombre}.down.sql")
        if not down.exists():
            raise SystemExit(f"Falta el down de {ruta.name}")
        encontradas.append((version, nombre, ruta, down))
    return encontradas


def ejecutar_lote(cur: pyodbc.Cursor, lote: str) -> None:
    cur.execute(lote)
    while cur.nextset():
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Aplica migraciones SQL versionadas.")
    parser.add_argument("--db", default=os.getenv("DB_NAME") or "Gestion_completa_2")
    parser.add_argument("--down", metavar="VERSION")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-prod", action="store_true")
    parser.add_argument("--confirmar", default="")
    args = parser.parse_args()

    if not args.db.lower().endswith("_test") and (not args.allow_prod or args.confirmar != args.db):
        print(f"Rechazado: {args.db!r} no es una base _test.", file=sys.stderr)
        print("Para produccion usa --allow-prod --confirmar " + args.db, file=sys.stderr)
        return 2

    return aplicar(args.db, down_version=args.down, dry_run=args.dry_run)


def aplicar(db: str, *, down_version: str | None = None, dry_run: bool = False) -> int:
    migraciones = descubrir()
    if not migraciones:
        print("No hay migraciones en", MIGRATIONS)
        return 0

    cn = conectar(db)
    try:
        cur = cn.cursor()
        asegurar_tabla(cur)
        cn.commit()
        hechas = aplicadas(cur)

        if down_version:
            pendientes = [m for m in migraciones if m[0] == down_version]
            if not pendientes:
                print(f"No existe la migracion {down_version}", file=sys.stderr)
                return 2
            version, nombre, _, down = pendientes[0]
            if dry_run:
                print(f"[dry-run] down {version}_{nombre}")
                return 0
            try:
                for lote in lotes(down.read_text(encoding="utf-8")):
                    ejecutar_lote(cur, lote)
                cur.execute("DELETE FROM dbo.schema_migrations WHERE version=?;", (version,))
                cn.commit()
            except Exception:
                cn.rollback()
                raise
            print(f"DOWN {version}_{nombre}")
            return 0

        pendientes = [m for m in migraciones if m[0] not in hechas]
        if not pendientes:
            print("Base al dia.")
            return 0
        # Una actualización completa debe poder reintentarse desde la versión anterior.
        try:
            for version, nombre, up, _ in pendientes:
                if dry_run:
                    print(f"[dry-run] up {version}_{nombre}")
                    continue
                for lote in lotes(up.read_text(encoding="utf-8")):
                    ejecutar_lote(cur, lote)
                cur.execute(
                    "INSERT INTO dbo.schema_migrations (version, nombre) VALUES (?, ?);",
                    (version, nombre),
                )
            if not dry_run:
                cn.commit()
        except Exception:
            cn.rollback()
            raise
        if not dry_run:
            for version, nombre, _, _ in pendientes:
                print(f"UP {version}_{nombre}")
        return 0
    finally:
        cn.close()


if __name__ == "__main__":
    raise SystemExit(main())

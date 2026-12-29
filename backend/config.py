from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def env_int(name: str, default: int, minimum: int | None = None) -> int:
    """Lee enteros de .env con valor seguro si vienen vacios o invalidos."""
    try:
        value = int(str(os.getenv(name, str(default)) or str(default)).strip())
    except ValueError:
        value = default
    if minimum is not None:
        value = max(minimum, value)
    return value


DB_SERVER = os.getenv("DB_SERVER", "127.0.0.1,1433")

DB_NAME = os.getenv("DB_NAME", "Gestion_completa_2")

DB_USER = os.getenv("DB_USER", "sa")

DB_PASS = os.getenv("DB_PASS", "")

DB_DRIVER = (os.getenv("DB_DRIVER", "") or "").strip()

DB_TRUSTED_CONNECTION = (os.getenv("DB_TRUSTED_CONNECTION", "0") or "0").strip().lower() in {
    "1",
    "true",
    "yes",
    "si",
    "sí",
}

DB_ENCRYPT = (os.getenv("DB_ENCRYPT", "no") or "no").strip()

DB_TIMEOUT = env_int("DB_TIMEOUT", 5, minimum=1)

DB_QUERY_TIMEOUT = env_int("DB_QUERY_TIMEOUT", 30, minimum=5)

DB_RETRY_ATTEMPTS = env_int("DB_RETRY_ATTEMPTS", 2, minimum=1)

APP_MAINTENANCE_INTERVAL_MIN = env_int("APP_MAINTENANCE_INTERVAL_MIN", 30, minimum=5)

DB_DOCKER_CONTAINER = (os.getenv("DB_DOCKER_CONTAINER", "sqlserver_local") or "").strip()

DB_DOCKER_BACKUP_DIR = (
    os.getenv("DB_DOCKER_BACKUP_DIR", "/var/opt/mssql/data") or "/var/opt/mssql/data"
).strip()

RESPALDOS_BD_DIR = (os.getenv("RESPALDOS_BD_DIR", "") or "").strip()

PREFERRED_DRIVERS = [
    d
    for d in [
        DB_DRIVER,
        "ODBC Driver 18 for SQL Server",
        "ODBC Driver 17 for SQL Server",
        "SQL Server Native Client 11.0",
        "SQL Server Native Client 10.0",
        "SQL Server",
    ]
    if d
]

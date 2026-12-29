from __future__ import annotations

import logging

from backend.db import fetchone, sql_cursor

logger = logging.getLogger(__name__)


def schema_seems_ready() -> bool:
    """Realiza una validación rápida para confirmar que el esquema mínimo de la base de datos está disponible."""
    try:
        row = fetchone("""
            SELECT CASE WHEN
                OBJECT_ID('dbo.empleado','U') IS NOT NULL AND
                OBJECT_ID('dbo.producto','U') IS NOT NULL AND
                OBJECT_ID('dbo.venta','U') IS NOT NULL AND
                OBJECT_ID('dbo.app_config','U') IS NOT NULL AND
                COL_LENGTH('dbo.empleado','password_hash') IS NOT NULL AND
                OBJECT_ID('dbo.v_movimientos_inventario','V') IS NOT NULL AND
                OBJECT_ID('dbo.sp_crear_venta_json','P') IS NOT NULL AND
                OBJECT_ID('dbo.sp_registrar_compra','P') IS NOT NULL
            THEN 1 ELSE 0 END;
        """)
        return bool(row and row[0])
    except Exception:
        logger.exception("No se pudo validar el estado rápido del esquema")
        return False


def set_app_setting(key: str, value: str | None):
    """Guarda una configuración de aplicación en la tabla app_config."""
    payload = None if value is None else str(value)
    with sql_cursor(commit=True) as cur:
        cur.execute(
            """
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
        """,
            (key, payload, key, key, payload),
        )


GRANEL_MIGRATION_KEY = "granel_legacy_kg_to_gramos_v1"


def get_app_setting(key: str, default: str | None = None) -> str | None:
    """Lee una configuración guardada desde app_config."""
    try:
        row = fetchone("SELECT valor FROM dbo.app_config WHERE clave=?;", (key,))
        return str(row[0]) if row and row[0] is not None else default
    except Exception:
        logger.exception("No se pudo leer el ajuste %s", key)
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
        row = fetchone(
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
        logger.exception("No se pudo comprobar la migración a gramos")
        return False

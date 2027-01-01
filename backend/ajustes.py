from __future__ import annotations

import logging

from backend import sql_comun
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
                COL_LENGTH('dbo.empleado','password_actualizada_en') IS NOT NULL AND
                OBJECT_ID('dbo.auth_auditoria','U') IS NOT NULL AND
                OBJECT_ID('dbo.auth_throttle','U') IS NOT NULL AND
                OBJECT_ID('dbo.trg_detalle_venta_lock','TR') IS NOT NULL AND
                OBJECT_ID('dbo.trg_detalle_compra_lock','TR') IS NOT NULL AND
                OBJECT_ID('dbo.trg_historial_precio','TR') IS NOT NULL AND
                COL_LENGTH('dbo.compra','numero_factura')>=1000 AND
                COL_LENGTH('dbo.empleado','password_hash') IS NOT NULL AND
                OBJECT_ID('dbo.v_movimientos_inventario','V') IS NOT NULL AND
                OBJECT_ID('dbo.v_pagos_venta','V') IS NOT NULL AND
                OBJECT_ID('dbo.v_turnos','V') IS NOT NULL AND
                OBJECT_ID('dbo.carrito_suspendido','U') IS NOT NULL AND
                OBJECT_ID('dbo.v_saldos_turno','V') IS NOT NULL AND
                OBJECT_ID('dbo.lote_producto','U') IS NOT NULL AND
                OBJECT_ID('dbo.v_costo_neto','V') IS NOT NULL AND
                OBJECT_ID('dbo.costos_periodo','IF') IS NOT NULL AND
                OBJECT_ID('dbo.v_costo_producto','V') IS NOT NULL AND
                OBJECT_ID('dbo.autorizacion_precio','U') IS NOT NULL AND
                OBJECT_ID('dbo.v_monedero','V') IS NOT NULL AND
                OBJECT_ID('dbo.traspaso','U') IS NOT NULL AND
                OBJECT_ID('dbo.reembolso_proveedor','U') IS NOT NULL AND
                COL_LENGTH('dbo.orden_cobro','terminal_point') IS NOT NULL AND
                OBJECT_ID('dbo.cfdi_venta','U') IS NOT NULL AND
                OBJECT_ID('dbo.factura_compra','U') IS NOT NULL AND
                OBJECT_ID('dbo.pedido_compra','U') IS NOT NULL AND
                OBJECT_ID('dbo.red_sucursales','U') IS NOT NULL AND
                COL_LENGTH('dbo.promocion','hora_inicio') IS NOT NULL AND
                COL_LENGTH('dbo.servicio_caja','comision') IS NOT NULL AND
                OBJECT_ID('dbo.timbrado','U') IS NOT NULL AND
                OBJECT_ID('dbo.tienda_local','U') IS NOT NULL AND
                OBJECT_ID('dbo.apartado','U') IS NOT NULL AND
                OBJECT_ID('dbo.envase','U') IS NOT NULL AND
                OBJECT_ID('dbo.tarifa_venta','U') IS NOT NULL AND
                COL_LENGTH('dbo.carrito_suspendido','cotizacion') IS NOT NULL AND
                OBJECT_ID('dbo.meta_venta','U') IS NOT NULL AND
                OBJECT_ID('dbo.reporte_periodico','U') IS NOT NULL AND
                OBJECT_ID('dbo.pin_acceso','U') IS NOT NULL AND
                OBJECT_ID('dbo.sesion_bloqueada','U') IS NOT NULL AND
                OBJECT_ID('dbo.perfil_empleado','U') IS NOT NULL AND
                OBJECT_ID('dbo.historial_precio','U') IS NOT NULL AND
                OBJECT_ID('dbo.asistencia','U') IS NOT NULL AND
                COL_LENGTH('dbo.turno_caja','arqueo') IS NOT NULL AND
                OBJECT_ID('dbo.intento_caja','U') IS NOT NULL AND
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
            """
        )
        guardar_ajuste(cur, key, payload)


def guardar_ajuste(cur, clave: str, valor: str | None) -> None:
    """Escribe con el mismo cursor que la operación que modifica la configuración."""
    cur.execute(
        "UPDATE dbo.app_config WITH (UPDLOCK,SERIALIZABLE) SET valor=?,actualizado_en=SYSDATETIME() "
        "WHERE clave=?; IF @@ROWCOUNT=0 INSERT dbo.app_config(clave,valor) VALUES(?,?)",
        (valor, clave, clave, valor),
    )


GRANEL_MIGRATION_KEY = "granel_legacy_kg_to_gramos_v1"


def get_app_setting(key: str, default: str | None = None) -> str | None:
    """Lee una configuración guardada desde app_config."""
    try:
        row = fetchone(sql_comun.LEER_AJUSTE, (key,))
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

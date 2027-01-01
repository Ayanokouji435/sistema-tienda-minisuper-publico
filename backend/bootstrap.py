"""Arranque de SQL Server y mantenimiento del pool de conexiones."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI

from . import ajustes, config, db, ordenes, respaldos

logger = logging.getLogger(__name__)

# Aviso propio sobre la migración de granel; la UI web lo muestra en el banner.
MENSAJE_GRANEL_PENDIENTE = (
    "Hay productos a granel cuyas cantidades todavía están expresadas en kilogramos.\n\n"
    "Para poder vender o comprar a granel, ejecuta primero la migración que "
    "convierte esos datos a gramos y después abre el sistema de nuevo."
)

# Estado global registrado al arrancar. Los routers de salud lo consumen sin
# tener que repetir consultas a la BD en cada peticion.
_estado: dict[str, Any] = {
    "inicializado": False,
    "db_lista": False,
    "esquema_listo": False,
    "granel": {
        "pendiente": False,
        "aplicada": False,
        "mensaje": "",
    },
}


def _consultar_granel() -> dict[str, Any]:
    """Consulta el estado de granel; nunca propaga errores de la BD."""
    try:
        pendiente = bool(ajustes.looks_like_pending_granel_migration())
        aplicada = bool(ajustes.is_granel_migration_applied())
    except Exception:
        logger.exception("No se pudo verificar el estado de migración de granel")
        pendiente, aplicada = False, False
    return {
        "pendiente": pendiente,
        "aplicada": aplicada,
        "mensaje": MENSAJE_GRANEL_PENDIENTE if pendiente else "",
    }


def estado_granel() -> dict[str, Any]:
    """Banner de migracion de granel registrado al arrancar.

    Si el lifespan no se ejecuto (p. ej. un ``TestClient`` sin context manager)
    se consulta en vivo para no devolver un estado falso.
    """
    if not _estado["inicializado"]:
        return _consultar_granel()
    return dict(_estado["granel"])


def estado_esquema() -> bool:
    """Indica si el esquema minimo estaba listo al arrancar."""
    if not _estado["inicializado"]:
        try:
            return bool(ajustes.schema_seems_ready())
        except Exception:
            logger.exception("No se pudo validar el esquema")
            return False
    return bool(_estado["esquema_listo"])


def db_conectada() -> bool:
    """Comprobación ligera y en vivo para los health checks (SELECT 1)."""
    try:
        with db.sql_cursor(probe=True) as cur:
            return cur.execute("SELECT 1").fetchval() == 1
    except db.DatabaseUnavailable:
        return False
    except Exception:
        logger.exception("La comprobación de salud de la base de datos falló")
        return False


def estado_arranque() -> dict[str, Any]:
    """Estado completo del arranque consumido por los endpoints de salud."""
    resultado = dict(_estado)
    resultado["granel"] = dict(_estado["granel"])
    resultado["db_conectada"] = db_conectada()
    return resultado


async def _tarea_mantenimiento() -> None:
    """Cierra conexiones inactivas en jornadas largas."""
    intervalo = config.APP_MAINTENANCE_INTERVAL_MIN * 60
    while True:
        await asyncio.sleep(intervalo)
        try:
            await asyncio.to_thread(db.close_all_pool_connections)
            logger.info("Mantenimiento: cerrando conexiones SQL inactivas")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Fallo el mantenimiento periodico de conexiones SQL")


async def _tarea_red() -> None:
    from . import red

    while True:
        await asyncio.sleep(300)
        try:
            await asyncio.to_thread(red.sincronizar)
        except Exception:
            logger.warning("No se pudo actualizar la red de sucursales. Se conserva la copia local.")


async def _tarea_reportes() -> None:
    from .routers.analisis_router import generar_pendientes

    while True:
        try:
            await asyncio.to_thread(generar_pendientes)
        except Exception:
            logger.exception("No se pudo revisar la programación de reportes")
        await asyncio.sleep(900)


async def _tarea_cobros() -> None:
    """Retoma pagos guardados tras cerrar el QR o reiniciar el servidor."""
    while True:
        try:
            pendientes = await asyncio.to_thread(ordenes.por_verificar)
        except Exception:
            logger.warning("No se pudo leer la cola de cobros. Se reintentará en la siguiente ronda.")
            pendientes = []
        for orden, empleado in pendientes:
            try:
                await asyncio.to_thread(
                    ordenes.verificar, orden, {"id_empleado": empleado, "rol": "CAJERO"},
                )
            except Exception:
                # Un fallo de red o de inventario conserva el pendiente y no
                # detiene el resto de la cola. Nunca se reenvía la solicitud de pago.
                logger.warning("Cobro %s pendiente de revisión. Consulta Ventas.", orden[-8:])
            await asyncio.sleep(1)
        await asyncio.sleep(30)


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Espera hasta 40 intentos al arrancar SQL Server en Docker."""
    _estado["db_lista"] = False
    try:
        await asyncio.to_thread(db.wait_for_db, 40, 3)
        _estado["db_lista"] = True
    except Exception:
        logger.exception("La base de datos no quedo lista tras los reintentos")

    try:
        await asyncio.to_thread(respaldos.asegurar_tabla_historial_respaldos_bd)
    except Exception:
        logger.exception("No se pudo preparar el esquema al arrancar")

    # 3) schema_seems_ready: tablas, vista v_movimientos_inventario y SP.
    try:
        _estado["esquema_listo"] = bool(await asyncio.to_thread(ajustes.schema_seems_ready))
    except Exception:
        logger.exception("No se pudo validar el esquema al arrancar")
        _estado["esquema_listo"] = False

    # 4) Retencion de bitacoras de seguridad. Es best-effort: una tabla
    # ausente (migracion pendiente) no debe impedir el arranque.
    try:
        from .seguridad import purgar_auditoria, purgar_throttle

        await asyncio.to_thread(purgar_throttle)
        await asyncio.to_thread(purgar_auditoria)
    except Exception:
        logger.exception("No se pudo aplicar la retencion de tablas de seguridad")

    # 5) Banner global de migracion de granel.
    _estado["granel"] = await asyncio.to_thread(_consultar_granel)
    try:
        app.state.banner_granel = dict(_estado["granel"])
        app.state.esquema_listo = _estado["esquema_listo"]
    except Exception:  # pragma: no cover - app.state siempre existe en FastAPI
        logger.exception("No se pudo registrar el banner en app.state")

    _estado["inicializado"] = True
    logger.info(
        "Arranque listo: bd=%s, esquema=%s, granel_pendiente=%s",
        _estado["db_lista"],
        _estado["esquema_listo"],
        _estado["granel"]["pendiente"],
    )

    # 5) Mantenimiento periodico, equivalente a install_runtime_health_checks.
    tarea = asyncio.create_task(_tarea_mantenimiento(), name="mantenimiento-sql")
    reportes = asyncio.create_task(_tarea_reportes(), name="reportes") if _estado["esquema_listo"] else None
    red = asyncio.create_task(_tarea_red(), name='red') if _estado['esquema_listo'] else None
    cobros = asyncio.create_task(_tarea_cobros(), name="cobros") if _estado["esquema_listo"] else None

    try:
        yield
    finally:
        for proceso in (red, reportes, cobros, tarea):
            if proceso is not None:
                proceso.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await proceso
        try:
            await asyncio.to_thread(db.close_all_pool_connections)
        except Exception:
            logger.exception("No se pudo cerrar el pool de conexiones al salir")

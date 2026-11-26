"""Arranque robusto del backend, equivalente al ``__main__`` del legado PyQt5.

El modulo legado (``poe_final_2.2.py``) espera a SQL Server con 15 intentos de
3 s, valida el esquema minimo y avisa cuando detecta una migracion de granel
pendiente. Aqui se reproduce esa secuencia dentro del ``lifespan`` de FastAPI
para que tanto ``uvicorn`` como el lanzador de escritorio pasen por el mismo
camino.

Uso desde ``backend/app.py``::

    from .bootstrap import lifespan

    app = FastAPI(lifespan=lifespan)

NOTA: el legado fija ``pyodbc.pooling = False`` (poe_final_2.2.py:65-68). Se
conserva sin cambios: es la configuracion estable con los hilos del legado.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import FastAPI

from .legacy import legacy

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
        pendiente = bool(legacy.looks_like_pending_granel_migration())
        aplicada = bool(legacy.is_granel_migration_applied())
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
            return bool(legacy.schema_seems_ready())
        except Exception:
            logger.exception("No se pudo validar el esquema")
            return False
    return bool(_estado["esquema_listo"])


def _db_conectada() -> bool:
    """Comprobación ligera y en vivo para los health checks (SELECT 1)."""
    try:
        legacy.db_fetchone("SELECT 1")
        return True
    except Exception:
        logger.exception("La comprobación de salud de la base de datos falló")
        return False


def estado_arranque() -> dict[str, Any]:
    """Estado completo del arranque consumido por los endpoints de salud."""
    resultado = dict(_estado)
    resultado["granel"] = dict(_estado["granel"])
    resultado["db_conectada"] = _db_conectada()
    return resultado


def _intervalo_mantenimiento() -> float:
    """Intervalo del legado ``APP_MAINTENANCE_INTERVAL_MIN`` en segundos."""
    try:
        minutos = int(getattr(legacy, "APP_MAINTENANCE_INTERVAL_MIN", 30) or 30)
    except (TypeError, ValueError):
        minutos = 30
    return max(minutos, 1) * 60.0


async def _tarea_mantenimiento() -> None:
    """Cierra conexiones inactivas en jornadas largas (install_runtime_health_checks)."""
    intervalo = _intervalo_mantenimiento()
    while True:
        await asyncio.sleep(intervalo)
        try:
            await asyncio.to_thread(legacy.close_all_pool_connections)
            logger.info("Mantenimiento: cerrando conexiones SQL inactivas")
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Fallo el mantenimiento periodico de conexiones SQL")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Secuencia de arranque/cierre del sistema legado adaptada a FastAPI.

    Antes de ``yield``: espera a la BD con los reintentos del legado, prepara
    el esquema, lo valida y registra el banner de granel. Al salir cancela la
    tarea de mantenimiento y cierra todas las conexiones del pool.
    """
    tarea: asyncio.Task[None] | None = None

    # 1) wait_for_db: SQL Server puede tardar ~60 s en arrancar desde Docker,
    #    asi que se amplian los reintentos del legado (15x3 s) a 40x3 s (120 s).
    #    Se ejecuta en un hilo para no bloquear el event loop. Si agota los
    #    reintentos se continua de forma tolerante: /api/health/db y el
    #    indicador de la UI seguiran reportando el estado.
    try:
        await asyncio.to_thread(legacy.wait_for_db, 40, 3)
        _estado["db_lista"] = True
    except Exception:
        logger.exception("La base de datos no quedo lista tras los reintentos del legado")

    # 2) ensure_schema_if_needed: ajustes ligeros previos a la validacion.
    try:
        await asyncio.to_thread(legacy.ensure_schema_if_needed)
    except Exception:
        logger.exception("No se pudo preparar el esquema al arrancar")

    # 3) schema_seems_ready: tablas, vista v_movimientos_inventario y SP.
    try:
        _estado["esquema_listo"] = bool(
            await asyncio.to_thread(legacy.schema_seems_ready)
        )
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
    _estado["granel"] = _consultar_granel()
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

    try:
        yield
    finally:
        if tarea is not None:
            tarea.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await tarea
        try:
            await asyncio.to_thread(legacy.close_all_pool_connections)
        except Exception:
            logger.exception("No se pudo cerrar el pool de conexiones al salir")

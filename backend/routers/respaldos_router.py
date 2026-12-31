"""Respaldos y restauraciones de la base de datos (usa la logica Docker del legado)."""

from __future__ import annotations

import logging
import os
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .. import ajustes, config, credenciales, db, respaldos
from ..auth import Administrador
from ..seguridad import (
    TIPO_RESTAURACION,
    auditar,
    bloqueo_restante,
    limpiar_fallos,
    registrar_fallo,
)
from ..utils import json_safe

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/respaldos", tags=["respaldos"])


@router.get("/diagnostico")
def diagnostico(_user: Administrador):
    from scripts import migrar
    from .analisis_router import periodos_pendientes

    carpeta = respaldos.resolver_carpeta_respaldos_bd(crear=False)
    listo = ajustes.schema_seems_ready()
    with db.sql_cursor() as cur:
        base = cur.execute("SELECT DB_NAME()").fetchval()
        versiones = migrar.aplicadas(cur) if cur.execute("SELECT OBJECT_ID('dbo.schema_migrations')").fetchval() else set()
        pendientes = [v for v, *_ in migrar.descubrir() if v not in versiones]
        historial = cur.execute("SELECT OBJECT_ID('dbo.respaldo_bd_historial')").fetchval()
        ultima = cur.execute(
            "SELECT TOP 1 estado FROM dbo.respaldo_bd_historial WHERE operacion LIKE 'BACKUP%' "
            "ORDER BY id_historial DESC"
        ).fetchval() if historial else None
        atrasados = [f for f, _, _ in periodos_pendientes(cur)] if listo else []
    return {
        "SQL Server": base,
        "Estructura de datos": ("Pendientes " + ", ".join(pendientes)) if pendientes else (
            "Al día" if listo else "Revisar instalación"),
        "Carpeta de respaldos": "Disponible" if os.path.isdir(carpeta) and os.access(carpeta, os.W_OK)
        else "Revisar carpeta y permisos",
        "Historial de respaldos": "Disponible" if historial else "Falta crear",
        "Último respaldo": ultima or "Sin registro",
        "Reportes pendientes": (", ".join(atrasados) or "Ninguno") if listo else "Revisar instalación",
    }


@router.post("/reparar")
def reparar(_user: Administrador):
    from .analisis_router import generar_pendientes

    db.close_all_pool_connections()
    try:
        respaldos.resolver_carpeta_respaldos_bd(crear=True)
        respaldos.asegurar_tabla_historial_respaldos_bd()
    except OSError:
        raise HTTPException(409, "Comprueba el permiso de escritura de la carpeta de respaldos.") from None
    if ajustes.schema_seems_ready():
        generar_pendientes()
    return diagnostico(_user)


class RutaRequest(BaseModel):
    ruta: str = Field(min_length=1)


class RestaurarConfirmadoRequest(RutaRequest):
    """Body de POST /api/respaldos/restaurar-confirmado: ruta + contraseña del DUENO."""

    password: str = Field(min_length=1, max_length=255)


@router.get("")
def listar(_user: Administrador) -> dict[str, Any]:
    return {
        "archivos": json_safe(respaldos.listar_respaldos_bd()),
        "historial": json_safe(respaldos.obtener_historial_respaldos_bd()),
    }


@router.get("/carpeta")
def carpeta(_user: Administrador) -> dict[str, Any]:
    """Carpeta local de respaldos, base configurada y tarea automática.

    Se expone aparte de ``GET /api/respaldos`` para no cambiar la forma de esa
    respuesta (sólo ``archivos`` e ``historial``).
    """
    try:
        ruta = respaldos.resolver_carpeta_respaldos_bd(crear=True)
    except Exception as exc:
        logger.exception("No se pudo resolver la carpeta de respaldos")
        raise HTTPException(
            status_code=500, detail="No se pudo abrir la carpeta de respaldos."
        ) from exc
    return {
        "carpeta": ruta,
        "base_datos": config.DB_NAME,
        "tarea": respaldos.configuracion_tarea(),
    }


@router.post("/abrir-carpeta")
def abrir_carpeta(_user: Administrador) -> dict[str, Any]:
    """Abre la carpeta de respaldos con el explorador del sistema."""
    try:
        ruta = respaldos.abrir_carpeta_respaldos_bd()
    except Exception as exc:
        logger.exception("No se pudo abrir la carpeta de respaldos en el explorador")
        raise HTTPException(
            status_code=500, detail="No se pudo abrir la carpeta de respaldos."
        ) from exc
    return {"ok": True, "carpeta": ruta}


@router.post("")
def crear(_user: Administrador) -> dict[str, Any]:
    try:
        return json_safe(respaldos.crear_respaldo_manual_bd())
    except Exception as exc:
        logger.exception("No se pudo crear el respaldo manual")
        raise HTTPException(status_code=500, detail="No se pudo crear el respaldo.") from exc


def _ip_solicitud(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _confirmar_password_dueno(user: dict[str, Any], password: str, ip: str) -> None:
    """Exige la contraseña actual del DUENO, con throttle persistente por IP."""
    restantes = bloqueo_restante(user["usuario"], ip, TIPO_RESTAURACION)
    if restantes:
        raise HTTPException(
            status_code=429,
            detail="Demasiados intentos de confirmación. Espera antes de reintentar.",
            headers={"Retry-After": str(restantes)},
        )
    try:
        auth = credenciales.validar_login_bd(user["usuario"], password)
    except Exception as exc:
        logger.exception("No se pudo validar la contraseña del DUENO para restaurar")
        raise HTTPException(status_code=500, detail="No se pudo validar la contraseña.") from exc

    if (
        not auth
        or str(auth.get("rol", "")).upper() != "DUENO"
        or int(auth.get("id_empleado", 0)) != int(user["id_empleado"])
    ):
        registrar_fallo(user["usuario"], ip, TIPO_RESTAURACION)
        auditar(user["usuario"], "restauracion_auth_fallida", False, ip, "Contraseña incorrecta")
        raise HTTPException(status_code=403, detail="La contraseña del DUENO no es correcta.")
    limpiar_fallos(user["usuario"], ip, TIPO_RESTAURACION)
    auditar(user["usuario"], "restauracion_auth", True, ip, "Reautenticación correcta")


def _esquema_compatible() -> bool:
    """Comprueba que el respaldo restaurado tenga las migraciones que exige el código."""
    return ajustes.schema_seems_ready()


def _base_responde() -> bool:
    """Comprueba que la base quedó consultable después de un rollback."""
    try:
        return bool(db.fetchone("SELECT 1"))
    except Exception:
        logger.exception("La base no respondió después del rollback")
        return False


def _restaurar_con_red(user: dict[str, Any], ruta: str, ip: str) -> dict[str, Any]:
    """Crea un respaldo de seguridad antes de restaurar y revierte si falla."""
    try:
        previo = respaldos.crear_respaldo_manual_bd()
        ruta_previa = str(previo.get("ruta") or "").strip()
        if not ruta_previa:
            raise RuntimeError("El respaldo de seguridad no devolvió una ruta.")
    except Exception as exc:
        logger.exception("No se pudo crear el respaldo de seguridad previo a restaurar")
        raise HTTPException(
            status_code=500,
            detail="No se creó el respaldo de seguridad; la restauración se canceló.",
        ) from exc

    esquema_incompatible = False
    try:
        resultado = respaldos.restaurar_respaldo_bd(ruta.strip())
        if not _esquema_compatible():
            esquema_incompatible = True
            raise RuntimeError("El respaldo restaurado no tiene el esquema requerido.")
        auditar(user["usuario"], "restauracion", True, ip, f"Respaldo previo={ruta_previa}")
        return resultado
    except Exception as exc:
        logger.exception("Fallo la restauración; se intentará volver al respaldo de seguridad")
        recuperado = False
        try:
            respaldos.restaurar_respaldo_bd(ruta_previa)
            recuperado = _base_responde()
        except Exception:
            logger.exception("También falló la restauración del respaldo de seguridad")
        auditar(
            user["usuario"],
            "restauracion",
            False,
            ip,
            f"Fallo la restauración; rollback={'ok' if recuperado else 'fallido'}; respaldo={ruta_previa}",
        )
        if recuperado and esquema_incompatible:
            detalle = (
                "El respaldo restaurado no tiene el esquema actualizado que exige esta versión. "
                "Se recuperó automáticamente el respaldo previo; aplica las migraciones a ese "
                "respaldo antes de intentar restaurarlo."
            )
        elif recuperado:
            detalle = (
                "No se pudo restaurar el respaldo. Se recuperó automáticamente el respaldo previo."
            )
        else:
            detalle = (
                "No se pudo restaurar el respaldo ni recuperar automáticamente el respaldo previo. "
                "Usa el respaldo de seguridad indicado en la bitácora."
            )
        raise HTTPException(status_code=500, detail=detalle) from exc


@router.post("/restaurar")
@router.post(
    "/restaurar-confirmado",
    name="restaurar_confirmado",
    description="Restaura sólo si la contraseña vuelve a validar al mismo DUENO de la sesión.",
)
def restaurar(
    request: RestaurarConfirmadoRequest, http_request: Request, user: Administrador
) -> dict[str, Any]:
    """Restaura un respaldo exigiendo la contraseña actual del DUENO.

    Se conserva la ruta por compatibilidad, pero ya no acepta una restauración
    sin confirmación: el endpoint antiguo permitía saltarse la reautenticación.
    """
    ip = _ip_solicitud(http_request)
    _confirmar_password_dueno(user, request.password, ip)
    return json_safe(_restaurar_con_red(user, request.ruta, ip))


class Programacion(BaseModel):
    frecuencia: Literal["DAILY", "WEEKLY"] = "WEEKLY"
    hora: str = Field(default="00:00", pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    externa: str = Field(default="", max_length=240)


@router.post("/tarea-automatica")
def instalar_tarea_automatica(_user: Administrador, datos: Programacion | None = None) -> dict[str, Any]:
    """Conserva la programación semanal si se usa una versión previa del cliente."""
    datos = datos or Programacion()
    try:
        return json_safe(respaldos.instalar_tarea_respaldo_automatico(datos.frecuencia, datos.hora, datos.externa.strip()))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        logger.exception("No se pudo instalar la tarea de respaldo")
        raise HTTPException(
            status_code=500, detail="No se pudo instalar la tarea de respaldo."
        ) from exc

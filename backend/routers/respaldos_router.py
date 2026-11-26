"""Respaldos y restauraciones de la base de datos (usa la logica Docker del legado)."""
from __future__ import annotations

import logging
import os
import sys
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..auth import require_admin
from ..legacy import legacy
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


def _configuracion_tarea() -> dict[str, str]:
    """Describe la tarea semanal del legado sin llegar a instalarla.

    Equivale a los datos que ``instalar_tarea_respaldo_automatico`` usa para
    ``schtasks /Create /SC WEEKLY /D MON /ST 00:00 /F`` (poe_final_2.2.py:841-879).
    El lanzador expone la misma bandera ``--backup-auto`` (legacy:10698-10700).
    """
    # Si el legado expone su nombre antiguo se respeta; en su defecto se usa el
    # nombre nuevo, siempre con BACKUP_TASK_NAME por encima de ambos.
    heredado = str(getattr(legacy, "RESPALDOS_BD_TASK_NAME", "") or "").strip()
    por_defecto = heredado or "MiniSuper Respaldo Semanal"
    nombre = os.getenv("BACKUP_TASK_NAME", por_defecto).strip() or por_defecto
    if getattr(sys, "frozen", False):
        comando = f'"{sys.executable}" --backup-auto'
    else:
        comando = f'"{sys.executable}" "{os.path.abspath(legacy.__file__)}" --backup-auto'
    return {
        "nombre": nombre,
        "comando": comando,
        "horario": "Lunes 12:00 a. m.",
        "frecuencia": "WEEKLY",
        "dia": "MON",
        "hora": "00:00",
        "bandera_cli": "--backup-auto",
    }


class RutaRequest(BaseModel):
    ruta: str = Field(min_length=1)


class RestaurarConfirmadoRequest(RutaRequest):
    """Body de POST /api/respaldos/restaurar-confirmado: ruta + contraseña del DUENO."""

    password: str = Field(min_length=1, max_length=255)


@router.get("")
def listar(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    return {
        "archivos": json_safe(legacy.listar_respaldos_bd()),
        "historial": json_safe(legacy.obtener_historial_respaldos_bd()),
    }


@router.get("/carpeta")
def carpeta(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Carpeta local de respaldos, base configurada y tarea automática del legado.

    Se expone aparte de ``GET /api/respaldos`` para no cambiar la forma de esa
    respuesta (sólo ``archivos`` e ``historial``).
    """
    try:
        ruta = legacy.resolver_carpeta_respaldos_bd(crear=True)
    except Exception as exc:  # noqa: BLE001 - permisos de filesystem/fs
        logger.exception("No se pudo resolver la carpeta de respaldos")
        raise HTTPException(status_code=500, detail="No se pudo abrir la carpeta de respaldos.") from exc
    return {
        "carpeta": ruta,
        "base_datos": str(getattr(legacy, "DB_NAME", "") or ""),
        "tarea": _configuracion_tarea(),
    }


@router.post("/abrir-carpeta")
def abrir_carpeta(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Abre la carpeta de respaldos con el explorador del sistema (legacy:829-838)."""
    try:
        ruta = legacy.abrir_carpeta_respaldos_bd()
    except Exception as exc:  # noqa: BLE001 - os.startfile/xdg-open pueden fallar
        logger.exception("No se pudo abrir la carpeta de respaldos en el explorador")
        raise HTTPException(status_code=500, detail="No se pudo abrir la carpeta de respaldos.") from exc
    return {"ok": True, "carpeta": ruta}


@router.post("")
def crear(_user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    try:
        return json_safe(legacy.crear_respaldo_manual_bd())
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
        auth = legacy.validar_login_bd(user["usuario"], password)
    except Exception as exc:  # noqa: BLE001 - errores de pyodbc muy variados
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
    consultas = (
        "SELECT CASE WHEN COL_LENGTH('dbo.empleado','password_actualizada_en') IS NULL "
        "THEN 0 ELSE 1 END;",
        "SELECT CASE WHEN OBJECT_ID('dbo.auth_auditoria','U') IS NULL THEN 0 ELSE 1 END;",
        "SELECT CASE WHEN OBJECT_ID('dbo.auth_throttle','U') IS NULL THEN 0 ELSE 1 END;",
        "SELECT CASE WHEN OBJECT_ID('dbo.trg_detalle_venta_lock','TR') IS NULL THEN 0 ELSE 1 END;",
        "SELECT CASE WHEN OBJECT_ID('dbo.trg_detalle_compra_lock','TR') IS NULL THEN 0 ELSE 1 END;",
        "SELECT CASE WHEN COL_LENGTH('dbo.compra','numero_factura') >= 1000 THEN 1 ELSE 0 END;",
    )
    try:
        for consulta in consultas:
            fila = legacy.db_fetchone(consulta)
            if not fila or int(fila[0] or 0) != 1:
                return False
    except Exception:  # noqa: BLE001 - el respaldo puede no tener las tablas nuevas
        logger.exception("No se pudo verificar el esquema del respaldo restaurado")
        return False
    return True


def _base_responde() -> bool:
    """Comprueba que la base quedó consultable después de un rollback."""
    try:
        return bool(legacy.db_fetchone("SELECT 1"))
    except Exception:  # noqa: BLE001 - la base puede seguir caída
        logger.exception("La base no respondió después del rollback")
        return False


def _restaurar_con_red(user: dict[str, Any], ruta: str, ip: str) -> dict[str, Any]:
    """Crea un respaldo de seguridad antes de restaurar y revierte si falla."""
    try:
        previo = legacy.crear_respaldo_manual_bd()
        ruta_previa = str(previo.get("ruta") or "").strip()
        if not ruta_previa:
            raise RuntimeError("El respaldo de seguridad no devolvió una ruta.")
    except Exception as exc:  # noqa: BLE001
        logger.exception("No se pudo crear el respaldo de seguridad previo a restaurar")
        raise HTTPException(
            status_code=500,
            detail="No se creó el respaldo de seguridad; la restauración se canceló.",
        ) from exc

    esquema_incompatible = False
    try:
        resultado = legacy.restaurar_respaldo_bd(ruta.strip())
        if not _esquema_compatible():
            esquema_incompatible = True
            raise RuntimeError("El respaldo restaurado no tiene el esquema requerido.")
        auditar(user["usuario"], "restauracion", True, ip, f"Respaldo previo={ruta_previa}")
        return resultado
    except Exception as exc:  # noqa: BLE001
        logger.exception("Fallo la restauración; se intentará volver al respaldo de seguridad")
        recuperado = False
        try:
            legacy.restaurar_respaldo_bd(ruta_previa)
            recuperado = _base_responde()
        except Exception:  # noqa: BLE001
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
            detalle = "No se pudo restaurar el respaldo. Se recuperó automáticamente el respaldo previo."
        else:
            detalle = (
                "No se pudo restaurar el respaldo ni recuperar automáticamente el respaldo previo. "
                "Usa el respaldo de seguridad indicado en la bitácora."
            )
        raise HTTPException(status_code=500, detail=detalle) from exc


@router.post("/restaurar")
def restaurar(
    request: RestaurarConfirmadoRequest,
    http_request: Request,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Restaura un respaldo exigiendo la contraseña actual del DUENO.

    Se conserva la ruta por compatibilidad, pero ya no acepta una restauración
    sin confirmación: el endpoint antiguo permitía saltarse la reautenticación.
    """
    ip = _ip_solicitud(http_request)
    _confirmar_password_dueno(user, request.password, ip)
    return json_safe(_restaurar_con_red(user, request.ruta, ip))


@router.post("/tarea-automatica")
def instalar_tarea_automatica(
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Instala/actualiza la tarea semanal de respaldo (schtasks WEEKLY MON 00:00)."""
    try:
        return json_safe(legacy.instalar_tarea_respaldo_automatico())
    except Exception as exc:
        logger.exception("No se pudo instalar la tarea de respaldo")
        raise HTTPException(status_code=500, detail="No se pudo instalar la tarea de respaldo.") from exc


@router.post("/restaurar-confirmado")
def restaurar_confirmado(
    request: RestaurarConfirmadoRequest,
    http_request: Request,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Restaura sólo si la contraseña vuelve a validar al mismo DUENO de la sesión.

    Equivale a ``_confirm_admin_password`` del BackupView del legado, que se
    pedía antes de ``restaurar_respaldo_bd``.
    """
    ip = _ip_solicitud(http_request)
    _confirmar_password_dueno(user, request.password, ip)
    return json_safe(_restaurar_con_red(user, request.ruta, ip))

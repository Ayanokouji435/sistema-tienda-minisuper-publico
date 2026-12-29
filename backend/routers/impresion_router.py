"""Impresión térmica directa de tickets y configuración efectiva de impresora.

Reutiliza el ``TicketDialog`` de escritorio (papel de 80 mm, márgenes 0, una copia,
alto dinámico + 5 mm de avance) a través de ``print_sale_ticket_direct``. Si no
hay impresora disponible se responde ``{"ok": false, "mensaje": ...}`` con HTTP
200 para que el frontend pueda hacer fallback a ``window.print()``.
"""

from __future__ import annotations

import logging
import os
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from desktop import impresion

from .. import ajustes
from ..auth import (
    Administrador,
    require_permission,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/impresion", tags=["impresion"])


class ImpresoraRequest(BaseModel):
    """Nombre de la impresora térmica a guardar en ``app_config``."""

    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, max_length=255)


@router.post("/ticket/{id_venta}")
def imprimir_ticket(
    id_venta: int, user: Annotated[dict[str, Any], Depends(require_permission("puede_ver_ventas"))]
) -> dict[str, Any]:
    """Intenta imprimir el ticket en la térmica configurada.

    Nunca devuelve un error HTTP por falta de impresora: el cliente decide si
    abre su diálogo de impresión habitual cuando ``ok`` es falso.
    """
    nombres, predeterminada = [], ""
    try:
        # La impresión y la creación de la QApplication se serializan para no
        # mezclar widgets/objetos Qt entre hilos del pool de FastAPI.
        with impresion.sesion_impresion() as (nombres, predeterminada):
            seleccionada = impresion.elegir_impresora(nombres, predeterminada)
            if not seleccionada:
                return {
                    "ok": False,
                    "mensaje": "No hay impresoras instaladas o Windows no reporta ninguna impresora disponible.",
                }
            from desktop.qt.impresion import print_sale_ticket_direct

            impreso = bool(print_sale_ticket_direct(None, id_venta, str(user.get("nombre") or "")))
    except Exception:
        logger.exception("No se pudo imprimir el ticket %s de forma directa", id_venta)
        return {"ok": False, "mensaje": "No se pudo imprimir el ticket."}

    if not impreso:
        return {"ok": False, "mensaje": "La impresora no confirmó la impresión del ticket."}
    return {
        "ok": True,
        "impresora": seleccionada,
        "mensaje": f"Ticket enviado a {seleccionada}.",
    }


@router.get("/impresora")
def configuracion_impresora(_user: Administrador) -> dict[str, Any]:
    """Configuración efectiva: app_config + variable de entorno + detección de Windows."""
    configurada = (ajustes.get_app_setting(impresion.CLAVE_IMPRESORA, "") or "").strip()
    entorno = (os.getenv(impresion.VARIABLE_IMPRESORA, "") or "").strip()
    try:
        with impresion.sesion_impresion() as disponibles:
            nombres, predeterminada = disponibles
    except Exception:
        logger.exception("No se pudo consultar la configuración de impresión")
        nombres, predeterminada = [], ""

    return {
        "clave_config": impresion.CLAVE_IMPRESORA,
        "variable_entorno": impresion.VARIABLE_IMPRESORA,
        "configurada": configurada,
        "entorno": entorno,
        "impresora_predeterminada": predeterminada,
        "impresoras_disponibles": nombres,
        "efectiva": impresion.elegir_impresora(nombres, predeterminada),
        "hints": list(impresion.THERMAL_PRINTER_HINTS),
        "papel_ancho_mm": impresion.PAPEL_ANCHO_MM,
        "papel_alto_min_mm": impresion.PAPEL_ALTO_MIN_MM,
        "papel_bottom_feed_mm": impresion.PAPEL_BOTTOM_FEED_MM,
        "papel_alto_max_mm": impresion.PAPEL_ALTO_MAX_MM,
        "papel_alto_dinamico": True,
        "copias": impresion.COPIAS,
    }


@router.post("/impresora")
def seleccionar_impresora(request: ImpresoraRequest, _user: Administrador) -> dict[str, Any]:
    """Persiste la impresora elegida en ``app_config.ticket_printer_name``.

    Es el equivalente de la selección del ``TicketDialog`` de escritorio: el nombre
    se valida contra las impresoras visibles para Windows y luego se guarda con
    ``set_app_setting``, de modo que ``print_sale_ticket_direct`` lo respete en
    el siguiente ticket.
    """
    nombre = (request.nombre or "").strip()
    try:
        with impresion.sesion_impresion() as disponibles:
            nombres, predeterminada = disponibles
    except Exception:
        logger.exception("No se pudieron enumerar impresoras al guardar la selección")
        nombres, predeterminada = [], ""

    if nombre and nombres:
        coincidencia = next((n for n in nombres if n.lower() == nombre.lower()), None)
        if coincidencia is None:
            raise HTTPException(
                status_code=400,
                detail="La impresora indicada no está disponible en Windows.",
            )
        nombre = coincidencia

    try:
        ajustes.set_app_setting(impresion.CLAVE_IMPRESORA, nombre or None)
    except Exception as exc:
        logger.exception("No se pudo guardar la impresora seleccionada")
        raise HTTPException(
            status_code=500, detail="No se pudo guardar la impresora seleccionada."
        ) from exc

    return {
        "ok": True,
        "clave_config": impresion.CLAVE_IMPRESORA,
        "configurada": nombre,
        "efectiva": impresion.elegir_impresora(nombres, predeterminada),
    }

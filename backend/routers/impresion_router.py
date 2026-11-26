"""Impresión térmica directa de tickets y configuración efectiva de impresora.

Reutiliza el ``TicketDialog`` del legado (papel de 80 mm, márgenes 0, una copia,
alto dinámico + 5 mm de avance) a través de ``print_sale_ticket_direct``. Si no
hay impresora disponible se responde ``{"ok": false, "mensaje": ...}`` con HTTP
200 para que el frontend pueda hacer fallback a ``window.print()``.
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..auth import get_current_user, require_admin, require_permission
from ..legacy import legacy

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/impresion", tags=["impresion"])

CLAVE_IMPRESORA = "ticket_printer_name"
VARIABLE_IMPRESORA = "TICKET_PRINTER_NAME"

# Geometría del TicketDialog del legado (poe_final_2.2.py:3614-3617 y 3748-3767).
PAPEL_ANCHO_MM = 80.0
PAPEL_ALTO_MIN_MM = 45.0
PAPEL_BOTTOM_FEED_MM = 5.0
PAPEL_ALTO_MAX_MM = 3200.0
COPIAS = 1


class ImpresoraRequest(BaseModel):
    """Nombre de la impresora térmica a guardar en ``app_config``."""

    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, max_length=255)

# PyQt exige que los objetos de GUI se creen con una QApplication existente.
# El puente legado ya fuerza QT_QPA_PLATFORM=offscreen al importarse.
_lock_impresion = threading.Lock()


def _asegurar_qapplication() -> None:
    """Crea la QApplication de cabecera si el proceso aún no la tiene."""
    from PyQt5.QtWidgets import QApplication

    if QApplication.instance() is None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        QApplication([])


def _nombre_impresora(info: Any) -> str:
    try:
        return str(info.printerName() or "").strip()
    except Exception:
        return ""


def _impresoras_disponibles() -> tuple[list[str], str]:
    """Devuelve (nombres, impresora predeterminada) tal como los ve Windows."""
    _asegurar_qapplication()
    from PyQt5.QtPrintSupport import QPrinterInfo

    try:
        nombres = [n for n in (_nombre_impresora(p) for p in QPrinterInfo.availablePrinters()) if n]
    except Exception:
        logger.exception("No se pudieron leer las impresoras disponibles")
        nombres = []
    try:
        predeterminada = _nombre_impresora(QPrinterInfo.defaultPrinter())
    except Exception:
        predeterminada = ""
    return nombres, predeterminada


def _elegir_impresora(nombres: list[str], predeterminada: str) -> str | None:
    """Aplica la precedencia del TicketDialog: config -> entorno -> default -> hints -> primera."""
    if not nombres:
        return None

    configurada = (os.getenv(VARIABLE_IMPRESORA, "") or "").strip()
    if not configurada:
        try:
            configurada = (legacy.get_app_setting(CLAVE_IMPRESORA, "") or "").strip()
        except Exception:
            configurada = ""
    if configurada:
        for nombre in nombres:
            if nombre.lower() == configurada.lower():
                return nombre

    if predeterminada:
        for nombre in nombres:
            if nombre.lower() == predeterminada.lower():
                return nombre

    hints = tuple(getattr(legacy, "THERMAL_PRINTER_HINTS", ()))
    for nombre in nombres:
        if any(hint in nombre.lower() for hint in hints):
            return nombre
    return nombres[0]


@router.post("/ticket/{id_venta}")
def imprimir_ticket(
    id_venta: int,
    user: dict[str, Any] = Depends(require_permission("puede_ver_ventas")),
) -> dict[str, Any]:
    """Intenta imprimir el ticket en la térmica configurada.

    Nunca devuelve un error HTTP por falta de impresora: el cliente decide si
    abre su diálogo de impresión habitual cuando ``ok`` es falso.
    """
    nombres, predeterminada = [], ""
    try:
        # La impresión y la creación de la QApplication se serializan para no
        # mezclar widgets/objetos Qt entre hilos del pool de FastAPI.
        with _lock_impresion:
            nombres, predeterminada = _impresoras_disponibles()
            seleccionada = _elegir_impresora(nombres, predeterminada)
            if not seleccionada:
                return {
                    "ok": False,
                    "mensaje": "No hay impresoras instaladas o Windows no reporta ninguna impresora disponible.",
                }
            impreso = bool(
                legacy.print_sale_ticket_direct(None, id_venta, str(user.get("nombre") or ""))
            )
    except Exception as exc:  # noqa: BLE001 - Qt/pyodbc pueden fallar de muchas formas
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
def configuracion_impresora(
    _user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Configuración efectiva: app_config + variable de entorno + detección de Windows."""
    try:
        configurada = str(legacy.get_app_setting(CLAVE_IMPRESORA, "") or "").strip()
    except Exception:
        configurada = ""
    entorno = (os.getenv(VARIABLE_IMPRESORA, "") or "").strip()
    try:
        with _lock_impresion:
            nombres, predeterminada = _impresoras_disponibles()
    except Exception:
        logger.exception("No se pudo consultar la configuración de impresión")
        nombres, predeterminada = [], ""

    return {
        "clave_config": CLAVE_IMPRESORA,
        "variable_entorno": VARIABLE_IMPRESORA,
        "configurada": configurada,
        "entorno": entorno,
        "impresora_predeterminada": predeterminada,
        "impresoras_disponibles": nombres,
        "efectiva": _elegir_impresora(nombres, predeterminada),
        "hints": list(getattr(legacy, "THERMAL_PRINTER_HINTS", ())),
        "papel_ancho_mm": PAPEL_ANCHO_MM,
        "papel_alto_min_mm": PAPEL_ALTO_MIN_MM,
        "papel_bottom_feed_mm": PAPEL_BOTTOM_FEED_MM,
        "papel_alto_max_mm": PAPEL_ALTO_MAX_MM,
        "papel_alto_dinamico": True,
        "copias": COPIAS,
    }


@router.post("/impresora")
def seleccionar_impresora(
    request: ImpresoraRequest,
    _user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Persiste la impresora elegida en ``app_config.ticket_printer_name``.

    Es el equivalente de la selección del ``TicketDialog`` del legado: el nombre
    se valida contra las impresoras visibles para Windows y luego se guarda con
    ``set_app_setting``, de modo que ``print_sale_ticket_direct`` lo respete en
    el siguiente ticket.
    """
    nombre = (request.nombre or "").strip()
    try:
        with _lock_impresion:
            nombres, predeterminada = _impresoras_disponibles()
    except Exception:  # noqa: BLE001 - entornos sin Qt/impresoras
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
        legacy.set_app_setting(CLAVE_IMPRESORA, nombre or None)
    except Exception as exc:  # noqa: BLE001 - errores de pyodbc muy variados
        logger.exception("No se pudo guardar la impresora seleccionada")
        raise HTTPException(status_code=500, detail="No se pudo guardar la impresora seleccionada.") from exc

    return {
        "ok": True,
        "clave_config": CLAVE_IMPRESORA,
        "configurada": nombre,
        "efectiva": _elegir_impresora(nombres, predeterminada),
    }

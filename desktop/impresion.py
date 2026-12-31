"""Configuración y acceso exclusivo a la impresora de tickets."""

import logging
import os
import threading
from contextlib import contextmanager
from typing import Any

from backend.ajustes import get_app_setting

logger = logging.getLogger(__name__)


THERMAL_PRINTER_HINTS = (
    "pos",
    "80",
    "58",
    "ticket",
    "receipt",
    "thermal",
    "termica",
    "térmica",
    "epson",
    "xprinter",
    "gprinter",
    "zjiang",
    "sprt",
    "star",
    "bixolon",
)
CLAVE_IMPRESORA = "ticket_printer_name"
VARIABLE_IMPRESORA = "TICKET_PRINTER_NAME"

PAPEL_ANCHO_MM = 80.0
PAPEL_ALTO_MIN_MM = 45.0
PAPEL_BOTTOM_FEED_MM = 5.0
PAPEL_ALTO_MAX_MM = 3200.0
COPIAS = 1


def _nombre_impresora(info: Any) -> str:
    try:
        return str(info.printerName() or "").strip()
    except (RuntimeError, AttributeError):
        return ""


def impresoras_disponibles() -> tuple[list[str], str]:
    """Devuelve (nombres, impresora predeterminada) tal como los ve Windows."""
    from PyQt5.QtPrintSupport import QPrinterInfo

    try:
        nombres = [n for n in (_nombre_impresora(p) for p in QPrinterInfo.availablePrinters()) if n]
    except Exception:
        logger.exception("No se pudieron leer las impresoras disponibles")
        nombres = []
    try:
        predeterminada = _nombre_impresora(QPrinterInfo.defaultPrinter())
    except RuntimeError:
        predeterminada = ""
    return nombres, predeterminada


def elegir_impresora(nombres: list[str], predeterminada: str) -> str | None:
    """Prioridad: entorno, configuración, predeterminada, térmica y primera disponible."""
    if not nombres:
        return None

    configurada = (os.getenv(VARIABLE_IMPRESORA, "") or "").strip()
    if not configurada:
        configurada = (get_app_setting(CLAVE_IMPRESORA, "") or "").strip()
    if configurada:
        for nombre in nombres:
            if nombre.lower() == configurada.lower():
                return nombre

    if predeterminada:
        for nombre in nombres:
            if nombre.lower() == predeterminada.lower():
                return nombre

    hints = THERMAL_PRINTER_HINTS
    for nombre in nombres:
        if any(hint in nombre.lower() for hint in hints):
            return nombre
    return nombres[0]


_lock_impresion = threading.Lock()


def imprimir_ticket(id_venta: int, cajero: str, impresora: str) -> bool:
    """Envía el ticket a la impresora seleccionada dentro de la sesión activa."""
    from backend.tickets import build_sale_ticket_html
    from desktop.qt.impresion import TicketTermico

    return TicketTermico(build_sale_ticket_html(id_venta, cajero)).imprimir(impresora)


@contextmanager
def sesion_impresion():
    """Crea y libera Qt en el mismo hilo, incluso cuando falla la impresión."""
    with _lock_impresion:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from desktop.qt.impresion import aplicacion

        app = aplicacion()
        try:
            yield impresoras_disponibles()
        finally:
            del app

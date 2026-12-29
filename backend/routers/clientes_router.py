"""Historial de compras de un cliente (reglas del modulo legado).

La consulta devuelve fecha y hora
separadas con CONVERT, pago/cambio con CASE para EFECTIVO y el nombre del
empleado. La columna ``_id_venta_real`` se conserva para que el front pueda
abrir el ticket de la venta seleccionada.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, status

from .. import historial
from ..auth import Administrador
from ..errors import mensaje_bd_seguro
from ..utils import table_payload

logger = logging.getLogger(__name__)

router = APIRouter(tags=["clientes"])

@router.get("/api/clientes/{id_cliente}/historial")
def historial_cliente(
    id_cliente: int, _user: Administrador, desde: date | None = None, hasta: date | None = None
) -> dict[str, Any]:
    """Ventas registradas para un cliente, con fecha/hora separadas y su ticket.

    ``desde``/``hasta`` admiten fechas ISO (yyyy-MM-dd) para acotar el
    historial; ``hasta`` es inclusivo para todo el día.
    """
    if id_cliente <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="id_cliente no válido",
        )
    if desde is not None and hasta is not None and hasta < desde:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La fecha 'hasta' no puede ser anterior a 'desde'.",
        )

    try:
        cols, rows = historial.historial_cliente(id_cliente, desde, hasta)
    except Exception as exc:
        logger.exception("No se pudo consultar el historial del cliente")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=mensaje_bd_seguro(exc, "consultar el historial del cliente"),
        ) from exc
    return table_payload(cols, rows)

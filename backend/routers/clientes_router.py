"""Historial de compras de un cliente (reglas del modulo legado).

La consulta replica ``Historial Cliente`` de ``poe_final_2.2.py``: fecha y hora
separadas con CONVERT, pago/cambio con CASE para EFECTIVO y el nombre del
empleado. La columna ``_id_venta_real`` se conserva para que el front pueda
abrir el ticket de la venta seleccionada.
"""
from __future__ import annotations

import logging
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from ..auth import require_admin
from ..errors import mensaje_bd_seguro
from ..legacy import legacy
from ..utils import table_payload

logger = logging.getLogger(__name__)

router = APIRouter(tags=["clientes"])

HISTORIAL_CLIENTE_SQL = """
    SELECT
        ROW_NUMBER() OVER (ORDER BY v.fecha DESC) AS N,
        v.id_venta AS _id_venta_real,
        CONVERT(VARCHAR(10), v.fecha, 23) AS fecha,
        CONVERT(VARCHAR(8), v.fecha, 108) AS hora,
        v.total,
        ISNULL(v.metodo_pago, 'N/D') AS metodo_pago,
        CASE
            WHEN v.pago_recibido IS NOT NULL THEN v.pago_recibido
            WHEN UPPER(ISNULL(v.metodo_pago,'')) = 'EFECTIVO' THEN NULL
            ELSE v.total
        END AS pago_recibido,
        CASE
            WHEN v.cambio IS NOT NULL THEN v.cambio
            WHEN UPPER(ISNULL(v.metodo_pago,'')) = 'EFECTIVO' THEN NULL
            ELSE 0
        END AS cambio,
        e.nombre AS empleado
    FROM dbo.venta v
    LEFT JOIN dbo.empleado e ON e.id_empleado = v.id_empleado
    WHERE v.id_cliente = ?
    ORDER BY v.fecha DESC;
"""


@router.get("/api/clientes/{id_cliente}/historial")
def historial_cliente(
    id_cliente: int,
    desde: date | None = None,
    hasta: date | None = None,
    _user: dict[str, Any] = Depends(require_admin),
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

    sql = HISTORIAL_CLIENTE_SQL
    params: list[Any] = [id_cliente]
    filtros: list[str] = []
    if desde is not None:
        filtros.append("AND v.fecha >= ?")
        params.append(desde.isoformat())
    if hasta is not None:
        filtros.append("AND v.fecha < DATEADD(day, 1, ?)")
        params.append(hasta.isoformat())
    if filtros:
        sql = sql.replace(
            "    ORDER BY v.fecha DESC;",
            "    " + "\n    ".join(filtros) + "\n    ORDER BY v.fecha DESC;",
        )
    try:
        cols, rows = legacy.db_fetchall(sql, tuple(params))
    except Exception as exc:  # noqa: BLE001 - errores de pyodbc muy variados
        logger.exception("No se pudo consultar el historial del cliente")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=mensaje_bd_seguro(exc, "consultar el historial del cliente"),
        ) from exc
    return table_payload(cols, rows)

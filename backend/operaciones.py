"""Persistencia de compras y ventas dentro de la transacción de la caja."""

from __future__ import annotations

import json
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pyodbc

from .fechas import get_cdmx_now_naive
from .formatos import is_granel_unit


def base_linea(cantidad: int, unidad: str | None, precio: Decimal) -> Decimal:
    """El granel se captura en gramos y se cotiza por kilo."""
    return precio * cantidad / (1000 if is_granel_unit(unidad) else 1)


def total_linea(
    cantidad: int, unidad: str | None, precio: Decimal, descuento: Decimal = Decimal(0)
) -> Decimal:
    """Redondea cada partida igual que las columnas calculadas de SQL Server."""
    neto = base_linea(cantidad, unidad, precio) - descuento
    return max(Decimal(0), neto).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def guardar_venta(
    cur: pyodbc.Cursor,
    *,
    empleado: int,
    cliente: int,
    metodo: str,
    detalle: list[dict[str, Any]],
    pago: Decimal,
    cambio: Decimal,
) -> int:
    cur.execute(
        "EXEC dbo.sp_crear_venta_json @id_empleado=?, @id_cliente=?, @metodo_pago=?, "
        "@detalle_json=?, @fecha=?;",
        (empleado, cliente, metodo, json.dumps(detalle, ensure_ascii=False), get_cdmx_now_naive()),
    )
    venta = cur.fetchval()
    if not venta:
        raise RuntimeError("El procedimiento no devolvió el id de venta.")

    # Si falla el cobro se revierte también el inventario.
    cur.execute(
        "UPDATE dbo.venta SET pago_recibido=?, cambio=?, actualizado_en=SYSDATETIME() "
        "WHERE id_venta=? AND total=?;",
        (pago, cambio, venta, pago - cambio),
    )
    if cur.rowcount != 1:
        raise RuntimeError("El pago de la venta no coincide con sus partidas.")
    return int(venta)


def guardar_compra(
    cur: pyodbc.Cursor,
    *,
    proveedor: int,
    empleado: int,
    detalle: list[dict[str, Any]],
    factura: str | None,
) -> tuple[int, Decimal]:
    cur.execute(
        "EXEC dbo.sp_registrar_compra @id_proveedor=?, @id_empleado=?, "
        "@detalle_json=?, @fecha=?, @numero_factura=?;",
        (
            proveedor,
            empleado,
            json.dumps(detalle, ensure_ascii=False),
            get_cdmx_now_naive(),
            factura,
        ),
    )
    row = cur.fetchone()
    if not row:
        raise RuntimeError("El procedimiento no devolvió el id de compra.")
    return int(row[0]), row[1]

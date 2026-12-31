"""Persistencia de compras y ventas dentro de la transacción de la caja."""

from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import pyodbc
from fastapi import HTTPException

from .fechas import get_cdmx_now_naive
from .formatos import is_granel_unit
from .turnos import turno_venta
from .utils import centavos
from . import fidelidad, lotes


def precio_unitario(valor: Decimal) -> Decimal:
    """Precio por pieza o gramo en las columnas DECIMAL(12,6) de la caja."""
    if not Decimal("0.0000005") <= valor < Decimal("999999.9999995"):
        raise HTTPException(422, "El precio por pieza o gramo está fuera del intervalo de la caja.")
    return valor.quantize(Decimal("0.000001"), ROUND_HALF_UP)


def base_linea(cantidad: int, unidad: str | None, precio: Decimal) -> Decimal:
    """El granel se captura en gramos y se cotiza por kilo."""
    return precio * cantidad / (1000 if is_granel_unit(unidad) else 1)


def total_linea(
    cantidad: int, unidad: str | None, precio: Decimal, descuento: Decimal = Decimal(0)
) -> Decimal:
    """Redondea cada partida igual que las columnas calculadas de SQL Server."""
    neto = base_linea(cantidad, unidad, precio) - descuento
    return centavos(max(Decimal(0), neto))


def validar_importe(cantidad: int, precio_db: Decimal, importe: Decimal, descuento: Decimal = Decimal(0)) -> None:
    if total_linea(cantidad, "pieza", precio_db, descuento) != importe:
        raise HTTPException(422, "La precisión del precio unitario cambia el importe. Revisa la partida.")


def guardar_venta(
    cur: pyodbc.Cursor,
    *,
    empleado: int,
    cliente: int,
    metodo: str,
    detalle: list[dict[str, Any]],
    pago: Decimal,
    cambio: Decimal,
    efectivo_mixto: Decimal = Decimal(0),
) -> int:
    turno = turno_venta(cur, empleado)
    tasa, usados = fidelidad.validar(cur, cliente, detalle) if metodo != "CREDITO" else (None, 0)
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
        "UPDATE dbo.venta SET pago_recibido=?, cambio=?, efectivo_mixto=?, id_turno=?, actualizado_en=SYSDATETIME() "
        "WHERE id_venta=? AND total=?;",
        (0 if metodo == "CREDITO" else pago, cambio, efectivo_mixto, turno, venta, pago - cambio),
    )
    if cur.rowcount != 1:
        raise RuntimeError("El pago de la venta no coincide con sus partidas.")
    cur.execute(
        "INSERT dbo.costo_venta(id_detalle,costo,divisor,estimado) "
        "SELECT d.id_detalle,p.costo,p.divisor,0 FROM dbo.detalle_venta d "
        "JOIN dbo.v_costo_producto p ON p.id_producto=d.id_producto WHERE d.id_venta=?",
        venta,
    )
    for item in detalle:
        if ajuste := item.get("autorizacion"):
            cur.execute(
                "INSERT dbo.autorizacion_precio(id_venta,id_producto,autorizado_por,catalogo,aplicado,motivo) "
                "VALUES (?,?,?,?,?,?)", venta, item["id_producto"], ajuste["empleado"],
                Decimal(ajuste["catalogo"]), Decimal(ajuste["aplicado"]), ajuste["motivo"],
            )
        lotes.salida(cur, item["id_producto"], item["cantidad"], empleado, venta=venta)
    if tasa or usados:
        fidelidad.registrar(cur, venta, cliente, detalle, pago-cambio, tasa, usados)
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

from __future__ import annotations

from typing import Any

from backend.db import fetchall
from backend.formatos import db_price_to_ui


def fetch_sales_history(fecha_ini: str, fecha_fin: str):
    """Consulta el historial de ventas para la interfaz."""
    return fetchall(
        """
        SELECT ROW_NUMBER() OVER (ORDER BY id_venta DESC) AS folio,
            id_venta AS _id_venta_real, fecha, total, NULL AS estado, metodo_pago, cliente, empleado
        FROM dbo.v_ventas_resumen
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        ORDER BY id_venta DESC;
    """,
        (fecha_ini, fecha_fin),
    )


def fetch_purchase_history(fecha_ini: str, fecha_fin: str):
    return fetchall(
        """
        SELECT ROW_NUMBER() OVER (ORDER BY c.id_compra DESC) AS folio,
            c.id_compra AS _id_compra_real, c.fecha, c.total, NULL AS estado,
            p.nombre AS proveedor, e.nombre AS empleado, ISNULL(c.numero_factura,'') AS numero_factura
        FROM dbo.compra c
        LEFT JOIN dbo.proveedor p ON p.id_proveedor = c.id_proveedor
        LEFT JOIN dbo.empleado e ON e.id_empleado = c.id_empleado
        WHERE c.fecha >= CAST(? AS date) AND c.fecha < DATEADD(day, 1, CAST(? AS date))
        ORDER BY c.id_compra DESC;
    """,
        (fecha_ini, fecha_fin),
    )


def fetch_sale_detail(id_venta: int):
    """Obtiene el detalle completo de una venta específica."""
    cols, rows = fetchall(
        """
        SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.precio, d.descuento_aplicado
        FROM dbo.detalle_venta d
        JOIN dbo.producto p ON p.id_producto = d.id_producto
        WHERE d.id_venta=?
        ORDER BY d.id_producto;
    """,
        (id_venta,),
    )
    return _normalize_detail_rows(cols, rows, "precio")


def _normalize_detail_rows(
    cols: list[str], rows: list[tuple[Any, ...]], price_field: str
) -> tuple[list[str], list[tuple[Any, ...]]]:
    """Normaliza filas de detalle para que la presentación sea consistente."""
    unit_idx = cols.index("unidad_medida") if "unidad_medida" in cols else None
    price_idx = cols.index(price_field) if price_field in cols else None
    if unit_idx is None or price_idx is None:
        return cols, rows
    normalized = []
    for row in rows:
        row_list = list(row)
        unit = row_list[unit_idx]
        row_list[price_idx] = db_price_to_ui(row_list[price_idx], unit)
        normalized.append(tuple(row_list))
    return cols, normalized


def fetch_purchase_detail(id_compra: int):
    """Obtiene el detalle completo de una compra específica."""
    cols, rows = fetchall(
        """
        SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.costo
        FROM dbo.detalle_compra d
        JOIN dbo.producto p ON p.id_producto = d.id_producto
        WHERE d.id_compra=?
        ORDER BY d.id_producto;
    """,
        (id_compra,),
    )
    return _normalize_detail_rows(cols, rows, "costo")

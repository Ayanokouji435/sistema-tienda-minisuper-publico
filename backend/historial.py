from __future__ import annotations

from datetime import date
from typing import Any

from backend.db import fetchall
from backend.formatos import db_price_to_ui


def fetch_sales_history(fecha_ini: str, fecha_fin: str):
    """Consulta el historial de ventas para la interfaz."""
    return fetchall(
        """
        SELECT v.id_venta AS folio,
            v.id_venta AS _id_venta_real, v.fecha, v.total,
            CASE WHEN v.estado='CANCELADA' THEN v.estado
                 WHEN r.total >= v.total THEN 'DEVUELTA'
                 WHEN r.total IS NOT NULL THEN 'DEVOLUCIÓN PARCIAL' ELSE v.estado END AS estado,
            CASE WHEN d.efectivo_mixto > 0 THEN 'EFECTIVO + ' ELSE '' END + v.metodo_pago AS metodo_pago,
            v.cliente, v.empleado, c.canal AS canal_cobro, c.referencia AS referencia_pago,
            CASE WHEN v.metodo_pago='EFECTIVO' THEN v.total ELSE d.efectivo_mixto END AS efectivo,
            CASE WHEN v.metodo_pago IN ('TARJETA','TRANSFERENCIA')
                 THEN v.total-d.efectivo_mixto ELSE 0 END AS electronico,
            ISNULL(r.total,0) AS reembolsado
        FROM dbo.v_ventas_resumen v
        JOIN dbo.venta d ON d.id_venta=v.id_venta
        LEFT JOIN dbo.cobro_electronico c ON c.id_venta=v.id_venta
        OUTER APPLY (SELECT SUM(efectivo+electronico+credito) AS total FROM dbo.devolucion WHERE id_venta=v.id_venta) r
        WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
        ORDER BY v.id_venta DESC;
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
        SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.precio, d.descuento_aplicado,
               d.total_linea AS importe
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
        SELECT d.id_producto, p.nombre, p.unidad_medida, d.cantidad, d.costo,
               d.tipo_unidad_compra AS presentación, d.subtotal
        FROM dbo.detalle_compra d
        JOIN dbo.producto p ON p.id_producto = d.id_producto
        WHERE d.id_compra=?
        ORDER BY d.id_producto;
    """,
        (id_compra,),
    )
    return _normalize_detail_rows(cols, rows, "costo")


def fetch_cash_history(inicio: str, fin: str):
    """Consulta los cortes con los mismos límites para la pantalla y la descarga."""
    condiciones = []
    params = []
    if inicio:
        condiciones.append("c.fecha >= CAST(? AS date)")
        params.append(inicio)
    if fin and fin != "9999-12-31":
        condiciones.append("c.fecha < DATEADD(day, 1, CAST(? AS date))")
        params.append(fin)
    where = "WHERE " + " AND ".join(condiciones) if condiciones else ""
    return fetchall(
        f"""
        SELECT c.id_corte, c.fecha, e.nombre AS empleado, c.total_sistema,
               c.total_fisico, c.diferencia, c.nota
        FROM dbo.corte_caja c
        LEFT JOIN dbo.empleado e ON e.id_empleado = c.id_empleado
        {where}
        ORDER BY c.fecha DESC, c.id_corte DESC;
    """,
        params,
    )


HISTORIAL_CLIENTE_SQL = """
    SELECT
        ROW_NUMBER() OVER (ORDER BY v.fecha DESC) AS N,
        v.id_venta AS _id_venta_real,
        CONVERT(VARCHAR(10), v.fecha, 23) AS fecha,
        CONVERT(VARCHAR(8), v.fecha, 108) AS hora,
        v.total,
        CASE WHEN v.efectivo_mixto>0 THEN 'EFECTIVO + ' ELSE '' END + ISNULL(v.metodo_pago,'N/D') AS metodo_pago,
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


def historial_cliente(id_cliente: int, desde: date | None = None, hasta: date | None = None):
    """Muestra también el componente de efectivo de las ventas mixtas."""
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
    return fetchall(sql, tuple(params))

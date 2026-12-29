from __future__ import annotations

from datetime import timedelta

from backend.db import fetchall, fetchone
from backend.fechas import get_cdmx_now, percent_change
from backend.formatos import safe_float, safe_int


def _mas_vendidos(desde: str, hasta: str, limite: int):
    return fetchall(
        """
        SELECT TOP (?) p.nombre, SUM(d.cantidad) AS cantidad, SUM(d.total_linea) AS monto
        FROM dbo.detalle_venta d
        JOIN dbo.venta v ON v.id_venta = d.id_venta
        JOIN dbo.producto p ON p.id_producto = d.id_producto
        WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY p.id_producto, p.nombre
        ORDER BY cantidad DESC, monto DESC, p.id_producto;
    """,
        (limite, desde, hasta),
    )


def fetch_sales_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de ventas para el periodo indicado: total, transacciones, ticket promedio, método de pago más usado, utilidad bruta y top 10 productos."""
    total_row = fetchone(
        "SELECT ISNULL(SUM(total),0), COUNT(*) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
        (fecha_ini, fecha_fin),
    )
    total = safe_float(total_row[0] if total_row else 0)
    trans = safe_int(total_row[1] if total_row else 0)
    avg = total / trans if trans else 0.0
    mp_row = fetchone(
        "SELECT TOP 1 metodo_pago, COUNT(*) c FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date)) GROUP BY metodo_pago ORDER BY c DESC, metodo_pago;",
        (fecha_ini, fecha_fin),
    )
    metodo = str(mp_row[0]) if mp_row and mp_row[0] else "N/D"
    utilidad_row = fetchone(
        """
        SELECT ISNULL(SUM(d.total_linea - d.cantidad *
            COALESCE(NULLIF(p.costo_promedio, 0), p.precio_compra, 0) /
            CASE WHEN p.unidad_medida='granel' THEN 1000.0 ELSE 1 END), 0)
        FROM dbo.detalle_venta d
        JOIN dbo.venta v ON v.id_venta = d.id_venta
        JOIN dbo.producto p ON p.id_producto = d.id_producto
        WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date));
    """,
        (fecha_ini, fecha_fin),
    )
    utilidad = safe_float(utilidad_row[0])
    top_cols, top_rows = _mas_vendidos(fecha_ini, fecha_fin, 10)
    return {
        "total": total,
        "transacciones": trans,
        "ticket_promedio": avg,
        "metodo_pago": metodo,
        "top_cols": top_cols,
        "top_rows": top_rows,
        "utilidad": utilidad,
    }


def fetch_purchase_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de compras para el periodo indicado: total gastado, número de órdenes y top proveedores por monto."""
    total_row = fetchone(
        "SELECT ISNULL(SUM(total),0), COUNT(*) FROM dbo.compra WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
        (fecha_ini, fecha_fin),
    )
    total = safe_float(total_row[0] if total_row else 0)
    ordenes = safe_int(total_row[1] if total_row else 0)
    prov_cols, prov_rows = fetchall(
        """
        SELECT TOP 5 p.nombre, SUM(c.total) AS monto
        FROM dbo.compra c
        LEFT JOIN dbo.proveedor p ON p.id_proveedor = c.id_proveedor
        WHERE c.fecha >= CAST(? AS date) AND c.fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY p.nombre
        ORDER BY SUM(c.total) DESC;
    """,
        (fecha_ini, fecha_fin),
    )
    return {"total": total, "ordenes": ordenes, "prov_cols": prov_cols, "prov_rows": prov_rows}


def fetch_inventory_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de inventario: productos con stock bajo, sin movimiento
    en el periodo y valor total del inventario."""
    low_cols, low_rows = fetchall(
        "SELECT id_producto, nombre, stock, precio_venta FROM dbo.producto "
        "WHERE ISNULL(eliminado,0)=0 "
        "AND stock <= CASE WHEN ISNULL(stock_minimo,0) > 0 THEN stock_minimo ELSE 5 END "
        "ORDER BY stock ASC, nombre;"
    )
    no_move_cols, no_move_rows = fetchall(
        """
        SELECT p.id_producto, p.nombre, p.stock
        FROM dbo.producto p
        WHERE ISNULL(p.eliminado,0)=0 AND NOT EXISTS (
            SELECT 1 FROM dbo.detalle_venta d
            JOIN dbo.venta v ON v.id_venta = d.id_venta
            WHERE d.id_producto = p.id_producto AND v.fecha >= CAST(? AS date)
                AND v.fecha < DATEADD(day, 1, CAST(? AS date))
        ) AND NOT EXISTS (
            SELECT 1 FROM dbo.detalle_compra d
            JOIN dbo.compra c ON c.id_compra = d.id_compra
            WHERE d.id_producto = p.id_producto AND c.fecha >= CAST(? AS date)
                AND c.fecha < DATEADD(day, 1, CAST(? AS date))
        )
        ORDER BY p.nombre;
    """,
        (fecha_ini, fecha_fin, fecha_ini, fecha_fin),
    )
    value_row = fetchone(
        "SELECT ISNULL(SUM(CASE WHEN LOWER(ISNULL(unidad_medida,'pieza'))='granel' "
        "THEN (ISNULL(stock,0)/1000.0) * ISNULL(precio_venta,0) "
        "ELSE ISNULL(stock,0) * ISNULL(precio_venta,0) END),0) "
        "FROM dbo.producto WHERE ISNULL(eliminado,0)=0;"
    )
    total_value = safe_float(value_row[0] if value_row else 0)
    return {
        "low_cols": low_cols,
        "low_rows": low_rows,
        "no_move_cols": no_move_cols,
        "no_move_rows": no_move_rows,
        "valor_total": total_value,
    }


def fetch_cash_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene el resumen de ingresos en caja por método de pago para el periodo indicado."""
    cols, rows = fetchall(
        """
        SELECT metodo_pago, ISNULL(SUM(total),0) AS total
        FROM dbo.venta
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY metodo_pago
        ORDER BY metodo_pago;
    """,
        (fecha_ini, fecha_fin),
    )
    total = sum(safe_float(r[1]) for r in rows)
    return {"cols": cols, "rows": rows, "total": total}


def fetch_dashboard_metrics():
    """Obtiene todas las métricas del dashboard ejecutivo: ventas del día vs ayer, conteo de transacciones, stock bajo/agotado, últimas ventas y gráfica semanal."""
    today = get_cdmx_now().date()
    yesterday = today - timedelta(days=1)
    h1, h2 = today.isoformat(), yesterday.isoformat()
    sold_today = safe_float(
        (
            fetchone(
                "SELECT ISNULL(SUM(total),0) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
                (h1, h1),
            )
            or [0]
        )[0]
    )
    sold_yesterday = safe_float(
        (
            fetchone(
                "SELECT ISNULL(SUM(total),0) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
                (h2, h2),
            )
            or [0]
        )[0]
    )
    sales_count = safe_int(
        (
            fetchone(
                "SELECT COUNT(*) FROM dbo.venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
                (h1, h1),
            )
            or [0]
        )[0]
    )
    low_stock = safe_int(
        (
            fetchone(
                "SELECT COUNT(*) FROM dbo.producto WHERE ISNULL(eliminado,0)=0 AND stock > 0 AND stock <= CASE WHEN ISNULL(stock_minimo,0) > 0 THEN stock_minimo ELSE 5 END;",
                (),
            )
            or [0]
        )[0]
    )
    out_stock = safe_int(
        (
            fetchone(
                "SELECT COUNT(*) FROM dbo.producto WHERE ISNULL(eliminado,0)=0 AND stock=0;", ()
            )
            or [0]
        )[0]
    )
    ult_cols, ult_rows = fetchall(
        """
        SELECT TOP 5 v.id_venta, ISNULL(c.nombre,'Público general') AS cliente, v.total, v.metodo_pago
        FROM dbo.venta v
        LEFT JOIN dbo.cliente c ON c.id_cliente = v.id_cliente
        WHERE v.fecha >= CAST(? AS date) AND v.fecha < DATEADD(day, 1, CAST(? AS date))
        ORDER BY v.fecha DESC, v.id_venta DESC;
    """,
        (h1, h1),
    )
    top_cols, top_rows = _mas_vendidos(h1, h1, 5)
    start_7 = today - timedelta(days=6)
    _, daily_rows = fetchall(
        """
        SELECT CAST(fecha AS date) AS fecha, ISNULL(SUM(total),0) AS total
        FROM dbo.venta
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY CAST(fecha AS date)
        ORDER BY CAST(fecha AS date);
    """,
        (start_7.isoformat(), today.isoformat()),
    )
    day_map = {str(r[0]): safe_float(r[1]) for r in daily_rows}
    chart_week = []
    for i in range(7):
        d = start_7 + timedelta(days=i)
        chart_week.append((d.strftime("%d/%m"), day_map.get(d.isoformat(), 0.0)))

    pay_cols, pay_rows = fetchall(
        """
        SELECT ISNULL(metodo_pago,'N/D') AS metodo_pago, ISNULL(SUM(total),0) AS total
        FROM dbo.venta
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY metodo_pago
        ORDER BY metodo_pago;
    """,
        (h1, h1),
    )
    if not pay_rows:
        pay_cols = ["metodo_pago", "total"]
        pay_rows = [("Sin ventas", 0.0)]

    if not top_rows:
        top_cols = ["nombre", "cantidad", "monto"]
        top_rows = [("Sin datos", 0.0, 0.0)]

    return {
        "total_hoy": sold_today,
        "comparativa_pct": percent_change(sold_today, sold_yesterday),
        "ventas_hoy": sales_count,
        "stock_bajo": low_stock,
        "agotados": out_stock,
        "ult_cols": ult_cols,
        "ult_rows": ult_rows,
        "top_cols": top_cols,
        "top_rows": top_rows,
        "pay_cols": pay_cols,
        "pay_rows": pay_rows,
        "chart_week": chart_week,
    }

from __future__ import annotations

from datetime import date, timedelta

from decimal import Decimal

from backend import inventario
from backend.utils import centavos
from backend.db import fetchall, fetchone
from backend.fechas import daterange_to_str, get_cdmx_now, percent_change, previous_period_range
from backend.formatos import safe_float, safe_int


def _mas_vendidos(desde: str, hasta: str, limite: int):
    return fetchall(
        """
        WITH ventas AS (
            SELECT id_producto, SUM(CONVERT(bigint, cantidad)) AS cantidad, SUM(total_linea) AS monto
            FROM dbo.v_partidas_netas
            WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
            GROUP BY id_producto
        )
        SELECT TOP (?) p.nombre, v.cantidad, v.monto, p.unidad_medida
        FROM ventas v JOIN dbo.producto p ON p.id_producto = v.id_producto
        WHERE v.cantidad > 0
        ORDER BY monto DESC, p.id_producto;
    """,
        (desde, hasta, limite),
    )


def fetch_sales_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de ventas para el periodo indicado: total, transacciones, ticket promedio, método de pago más usado, utilidad bruta y top 10 productos."""
    total_row = fetchone(
        """SELECT ISNULL(SUM(total),0), ISNULL(SUM(transacciones),0),
                  ISNULL(SUM(CASE WHEN transacciones=1 THEN total ELSE 0 END),0),
                  ISNULL(SUM(CASE WHEN transacciones=0 THEN -total ELSE 0 END),0)
           FROM dbo.v_ventas_netas WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));""",
        (fecha_ini, fecha_fin),
    )
    total = safe_float(total_row[0] if total_row else 0)
    trans = safe_int(total_row[1] if total_row else 0)
    avg = promedio_ticket(total, trans)
    mp_row = fetchone(
        "SELECT TOP 1 metodo_pago, COUNT(*) c FROM dbo.v_pagos_venta WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date)) GROUP BY metodo_pago ORDER BY c DESC, metodo_pago;",
        (fecha_ini, fecha_fin),
    )
    metodo = str(mp_row[0]) if mp_row and mp_row[0] else "N/D"
    utilidad_row = fetchone(
        """
        SELECT ISNULL(SUM(costo),0) FROM dbo.costos_periodo(CAST(? AS date),DATEADD(day,1,CAST(? AS date)));
    """,
        (fecha_ini, fecha_fin),
    )
    utilidad = float(Decimal(str(total)) - Decimal(str(utilidad_row[0])))
    top_cols, top_rows = _mas_vendidos(fecha_ini, fecha_fin, 10)
    return {
        "total": total,
        "bruto": safe_float(total_row[2]),
        "devoluciones": safe_float(total_row[3]),
        "transacciones": trans,
        "ticket_promedio": avg,
        "metodo_pago": metodo,
        "top_cols": top_cols,
        "top_rows": top_rows,
        "utilidad": utilidad,
    }


def promedio_ticket(total, transacciones):
    if not transacciones:
        return 0.0
    return float(centavos(Decimal(str(total)) / transacciones))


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
        GROUP BY c.id_proveedor, p.nombre
        ORDER BY SUM(c.total) DESC, c.id_proveedor;
    """,
        (fecha_ini, fecha_fin),
    )
    return {"total": total, "ordenes": ordenes, "prov_cols": prov_cols, "prov_rows": prov_rows}


def fetch_inventory_summary(fecha_ini: str, fecha_fin: str):
    """Obtiene resumen de inventario: productos con stock bajo, sin movimiento
    en el periodo y valor total del inventario."""
    low_cols, low_rows = fetchall(
        "SELECT id_producto, nombre, stock, precio_venta, unidad_medida, stock_minimo FROM dbo.producto p "
        f"WHERE {inventario.VIGENTE} AND (p.stock=0 OR ({inventario.BAJO})) "
        "ORDER BY stock ASC, nombre;"
    )
    no_move_cols, no_move_rows = fetchall(
        f"""
        SELECT p.id_producto, p.nombre, p.stock, p.unidad_medida
        FROM dbo.producto p
        WHERE {inventario.VIGENTE} AND NOT EXISTS (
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
        "SELECT ROUND(ISNULL(SUM(CASE WHEN LOWER(ISNULL(unidad_medida,'pieza'))='granel' "
        "THEN (ISNULL(stock,0)/1000.0) * ISNULL(precio_venta,0) "
        "ELSE ISNULL(stock,0) * ISNULL(precio_venta,0) END),0),2) "
        f"FROM dbo.producto p WHERE {inventario.VIGENTE};"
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
        FROM dbo.v_caja_neta
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY metodo_pago
        ORDER BY metodo_pago;
    """,
        (fecha_ini, fecha_fin),
    )
    total = float(sum(Decimal(str(r[1])) for r in rows))
    return {"cols": cols, "rows": rows, "total": total}


def _secciones_reporte():
    return {
        "ventas": ("sales", fetch_sales_summary),
        "compras": ("purchases", fetch_purchase_summary),
        "inventario": ("inventory", fetch_inventory_summary),
        "corte": ("cash", fetch_cash_summary),
    }


def resumen_seccion(tipo: str, desde: str, hasta: str):
    _, consulta = _secciones_reporte()[tipo]
    return consulta(desde, hasta)


def datos_reporte(desde: str, hasta: str, tipo: str = "reporte"):
    """Comparativo completo o solo las consultas necesarias para una sección."""
    datos = {
        clave: consulta(desde, hasta)
        for nombre, (clave, consulta) in _secciones_reporte().items()
        if tipo in (nombre, "reporte")
    }
    if tipo == "reporte":
        anterior = previous_period_range(date.fromisoformat(desde), date.fromisoformat(hasta))
        inicio, fin = daterange_to_str(*anterior)
        datos.update(anterior_desde=inicio, anterior_hasta=fin, cash_prev=fetch_cash_summary(inicio, fin))
    return datos


def variacion_caja(actual, anterior) -> float | None:
    return percent_change(float(actual.get("total") or 0), float(anterior.get("total") or 0))


def metricas_stock() -> dict[str, int]:
    """Conteos de inventario sin consultar ventas, utilidad ni caja."""
    bajo, agotado = fetchone(f"""
        SELECT COUNT(CASE WHEN {inventario.BAJO} THEN 1 END),
               COUNT(CASE WHEN p.stock=0 THEN 1 END)
        FROM dbo.producto p WHERE {inventario.VIGENTE};
    """)
    return {"stock_bajo": safe_int(bajo), "agotados": safe_int(agotado)}


def ventas_del_corte(desde: str, hasta: str):
    cantidad, primera, ultima = fetchone(
        "SELECT COUNT(*), MIN(fecha), MAX(fecha) FROM dbo.venta "
        "WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));",
        (desde, hasta),
    )
    return cantidad, (primera, ultima)


def fetch_dashboard_metrics():
    """Obtiene todas las métricas del dashboard ejecutivo: ventas del día vs ayer, conteo de transacciones, stock bajo/agotado, últimas ventas y gráfica semanal."""
    today = get_cdmx_now().date()
    yesterday = today - timedelta(days=1)
    h1, h2 = today.isoformat(), yesterday.isoformat()
    stock = metricas_stock()
    ult_cols, ult_rows = fetchall(
        """
        SELECT TOP 5 v.id_venta, ISNULL(c.nombre,'Público general') AS cliente, v.total,
               CASE WHEN v.efectivo_mixto>0 THEN 'EFECTIVO + ' ELSE '' END + v.metodo_pago AS metodo_pago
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
        SELECT CAST(fecha AS date) AS fecha, SUM(total) AS total, SUM(transacciones) AS tickets
        FROM dbo.v_ventas_netas
        WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date))
        GROUP BY CAST(fecha AS date)
        ORDER BY CAST(fecha AS date);
    """,
        (start_7.isoformat(), today.isoformat()),
    )
    day_map = {str(dia): (safe_float(total), safe_int(tickets)) for dia, total, tickets in daily_rows}
    sold_today, sales_count = day_map.get(h1, (0.0, 0))
    sold_yesterday = day_map.get(h2, (0.0, 0))[0]
    chart_week = []
    for i in range(7):
        d = start_7 + timedelta(days=i)
        chart_week.append((d.strftime("%d/%m"), day_map.get(d.isoformat(), (0.0, 0))[0]))

    caja = fetch_cash_summary(h1, h1)
    pay_cols = caja["cols"]
    pay_rows = [("N/D" if metodo is None else metodo, total) for metodo, total in caja["rows"]]
    if not pay_rows:
        pay_cols = ["metodo_pago", "total"]
        pay_rows = [("Sin ventas", 0.0)]

    if not top_rows:
        top_cols = ["nombre", "cantidad", "monto", "unidad_medida"]
        top_rows = [("Sin datos", 0.0, 0.0, "")]

    return {
        "total_hoy": sold_today,
        "fecha_operativa": h1,
        "comparativa_pct": percent_change(sold_today, sold_yesterday),
        "ventas_hoy": sales_count,
        "ticket_promedio": promedio_ticket(sold_today, sales_count),
        **stock,
        "ult_cols": ult_cols,
        "ult_rows": ult_rows,
        "top_cols": top_cols,
        "top_rows": top_rows,
        "pay_cols": pay_cols,
        "pay_rows": pay_rows,
        "chart_week": chart_week,
    }

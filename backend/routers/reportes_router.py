"""Reportes: resumenes, historiales, detalles, periodos y comparativo."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status

from .. import fechas, formatos, reportes
from ..auth import Administrador
from ..utils import json_safe
from .filtros import fecha_iso, rango_fechas

# Sin prefijo: así un único router (el que ya registra app.py) expone tanto
# /api/reportes/* como /api/periodos.
router = APIRouter(tags=["reportes"])

RESUMENES = {
    "ventas": reportes.fetch_sales_summary,
    "compras": reportes.fetch_purchase_summary,
    "inventario": reportes.fetch_inventory_summary,
    "corte": reportes.fetch_cash_summary,
}

PERIODOS = ("HOY", "SEMANA", "QUINCENA", "MES", "MES_ANTERIOR", "CUSTOM")
PATRON_PERIODO = "^(HOY|SEMANA|QUINCENA|MES|MES_ANTERIOR|CUSTOM)$"


def _resumen_textual(
    etiqueta: str,
    fecha_ini: str,
    fecha_fin: str,
    ventas: dict[str, Any],
    compras: dict[str, Any],
    inventario: dict[str, Any],
    corte: dict[str, Any],
    variacion_pct: float,
) -> str:
    """Texto de resumen para la impresión/PDF del frontend, con fechas dd/MM/yyyy."""
    return "\n".join(
        [
            "Resumen",
            f"Periodo: {etiqueta} ({formatos.fecha_mx_segura(fecha_ini)} a {formatos.fecha_mx_segura(fecha_fin)})",
            "",
            "Ventas",
            f"- Ventas netas: ${float(ventas.get('total', 0) or 0):,.2f}",
            f"- Transacciones: {ventas.get('transacciones', 0)}",
            f"- Ticket promedio: ${float(ventas.get('ticket_promedio', 0) or 0):,.2f}",
            f"- Método de pago más usado: {ventas.get('metodo_pago', 'N/D')}",
            f"- Utilidad estimada: ${float(ventas.get('utilidad', 0) or 0):,.2f}",
            "",
            "Compras",
            f"- Total comprado: ${float(compras.get('total', 0) or 0):,.2f}",
            f"- Órdenes: {compras.get('ordenes', 0)}",
            "",
            "Inventario",
            f"- Valor total inventario: ${float(inventario.get('valor_total', 0) or 0):,.2f}",
            f"- Productos stock bajo: {len(inventario.get('low_rows', []))}",
            f"- Productos sin movimiento: {len(inventario.get('no_move_rows', []))}",
            "",
            "Corte de caja",
            f"- Total periodo: ${float(corte.get('total', 0) or 0):,.2f}",
            f"- Comparativa vs periodo anterior: {variacion_pct:.2f}%",
        ]
    )


@router.get("/api/periodos")
def periodos(
    _user: Administrador,
    tipo: Annotated[str, Query(pattern=PATRON_PERIODO)] = "MES",
    desde: str = "",
    hasta: str = "",
) -> dict[str, Any]:
    """Rango de fechas y etiqueta del legado para uno de los 6 periodos."""
    inicio_custom = fin_custom = None
    if tipo == "CUSTOM":
        inicio, fin = rango_fechas(desde, hasta)
        if not inicio or not fin:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="El periodo CUSTOM requiere 'desde' y 'hasta' (YYYY-MM-DD).",
            )
        inicio_custom, fin_custom = date.fromisoformat(inicio), date.fromisoformat(fin)

    inicio, fin, etiqueta = fechas.get_period_dates(tipo, inicio_custom, fin_custom)
    return json_safe(
        {
            "tipo": tipo,
            "desde": inicio.isoformat(),
            "hasta": fin.isoformat(),
            "desde_mx": formatos.fecha_mx_segura(inicio),
            "hasta_mx": formatos.fecha_mx_segura(fin),
            "etiqueta": etiqueta,
        }
    )


@router.get("/api/reportes/comparativo")
def comparativo(_user: Administrador, desde: str = "", hasta: str = "") -> dict[str, Any]:
    """Ventas vs compras, utilidad y corte comparado con el periodo anterior."""
    if not desde or not hasta:
        inicio_periodo, fin_periodo, etiqueta = fechas.get_period_dates("MES")
        desde = desde or inicio_periodo.isoformat()
        hasta = hasta or fin_periodo.isoformat()
    else:
        inicio_periodo, fin_periodo = (
            date.fromisoformat(fecha_iso(desde, "desde")),
            date.fromisoformat(fecha_iso(hasta, "hasta")),
        )
        _, _, etiqueta = fechas.get_period_dates(
            "CUSTOM", date.fromisoformat(desde), date.fromisoformat(hasta)
        )

    inicio, fin = rango_fechas(desde, hasta)
    anterior_inicio, anterior_fin = fechas.previous_period_range(
        date.fromisoformat(inicio), date.fromisoformat(fin)
    )
    anterior_ini_s, anterior_fin_s = anterior_inicio.isoformat(), anterior_fin.isoformat()

    ventas = json_safe(reportes.fetch_sales_summary(inicio, fin))
    compras = json_safe(reportes.fetch_purchase_summary(inicio, fin))
    inventario = json_safe(reportes.fetch_inventory_summary(inicio, fin))
    corte_actual = json_safe(reportes.fetch_cash_summary(inicio, fin))
    corte_anterior = json_safe(reportes.fetch_cash_summary(anterior_ini_s, anterior_fin_s))
    variacion = fechas.percent_change(
        float(corte_actual.get("total", 0) or 0),
        float(corte_anterior.get("total", 0) or 0),
    )
    resumen = _resumen_textual(
        etiqueta, inicio, fin, ventas, compras, inventario, corte_actual, variacion
    )

    return json_safe(
        {
            "desde": inicio,
            "hasta": fin,
            "desde_mx": formatos.fecha_mx_segura(inicio),
            "hasta_mx": formatos.fecha_mx_segura(fin),
            "etiqueta": etiqueta,
            "anterior_desde": anterior_ini_s,
            "anterior_hasta": anterior_fin_s,
            "ventas": ventas,
            "compras": compras,
            "inventario": inventario,
            "utilidad": ventas.get("utilidad", 0),
            "corte_actual": corte_actual,
            "corte_anterior": corte_anterior,
            "variacion_pct": variacion,
            "resumen": resumen,
        }
    )


@router.get("/api/reportes/resumen")
def resumen(
    _user: Administrador,
    tipo: Annotated[str, Query(pattern="^(ventas|compras|inventario|corte)$")] = "ventas",
    desde: str = "2020-01-01",
    hasta: str = "2030-12-31",
) -> dict[str, Any]:
    inicio, fin = rango_fechas(desde, hasta)
    return json_safe(RESUMENES[tipo](inicio, fin))

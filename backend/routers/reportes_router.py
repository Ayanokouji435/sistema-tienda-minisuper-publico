"""Reportes: resumenes, historiales, detalles, periodos y comparativo."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query

from .. import fechas, formatos, reportes
from ..auth import Administrador
from ..utils import json_safe
from .filtros import rango_fechas

# Sin prefijo: así un único router (el que ya registra app.py) expone tanto
# /api/reportes/* como /api/periodos.
router = APIRouter(tags=["reportes"])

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
    variacion_pct: float | None,
) -> str:
    """Texto de resumen para la impresión/PDF del frontend, con fechas dd/MM/yyyy."""
    return "\n".join(
        [
            "Resumen",
            f"Periodo: {etiqueta} ({formatos.fecha_mx_segura(fecha_ini)} a {formatos.fecha_mx_segura(fecha_fin)})",
            "",
            "Ventas",
            f"- Ventas originales: ${ventas.get('bruto', ventas.get('total', 0)):,.2f}",
            f"- Devoluciones y cancelaciones: ${ventas.get('devoluciones', 0):,.2f}",
            f"- Ventas netas: ${float(ventas.get('total', 0) or 0):,.2f}",
            f"- Transacciones: {ventas.get('transacciones', 0)}",
            f"- Ticket promedio: ${float(ventas.get('ticket_promedio', 0) or 0):,.2f}",
            f"- Método de pago más usado: {ventas.get('metodo_pago', 'N/D')}",
            f"- Utilidad bruta estimada: ${float(ventas.get('utilidad', 0) or 0):,.2f}",
            "",
            "Compras",
            f"- Total comprado: ${float(compras.get('total', 0) or 0):,.2f}",
            f"- Órdenes: {compras.get('ordenes', 0)}",
            "",
            "Inventario",
            f"- Valor total inventario: ${float(inventario.get('valor_total', 0) or 0):,.2f}",
            f"- Stock bajo y agotado: {len(inventario.get('low_rows', []))}",
            f"- Productos sin movimiento: {len(inventario.get('no_move_rows', []))}",
            "",
            "Corte de caja",
            f"- Cobros netos sin crédito: ${float(corte.get('total', 0) or 0):,.2f}",
            (f"- Comparativa vs periodo anterior: {variacion_pct:.2f}%"
             if variacion_pct is not None else "- Sin base de comparación en el periodo anterior"),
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
        inicio, fin = rango_fechas(desde, hasta, comparar=True)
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
    primero, hoy, etiqueta = fechas.get_period_dates("MES")
    desde, hasta = desde.strip(), hasta.strip()
    if desde or hasta:
        etiqueta = "Rango personalizado"
    inicio, fin = rango_fechas(desde or primero.isoformat(), hasta or hoy.isoformat(), comparar=True)
    datos = json_safe(reportes.datos_reporte(inicio, fin))
    ventas, compras, inventario = datos["sales"], datos["purchases"], datos["inventory"]
    corte_actual, corte_anterior = datos["cash"], datos["cash_prev"]
    variacion = reportes.variacion_caja(corte_actual, corte_anterior)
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
            "anterior_desde": datos["anterior_desde"],
            "anterior_hasta": datos["anterior_hasta"],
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
    inicio, fin = rango_fechas(desde, hasta, completo=True)
    return json_safe(reportes.resumen_seccion(tipo, inicio, fin))

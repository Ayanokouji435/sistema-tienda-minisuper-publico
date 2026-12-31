"""Una consulta por historial, con permisos distintos para caja y reportes."""

from typing import Any

from fastapi import APIRouter, Depends

from .. import historial
from ..auth import require_admin, require_permission
from ..utils import table_payload
from .filtros import rango_fechas

router = APIRouter()
ventas = [Depends(require_permission("puede_ver_ventas"))]
compras = [Depends(require_permission("puede_crear_compras"))]
administracion = [Depends(require_admin)]


@router.get("/api/ventas/historial", tags=["operaciones"], dependencies=ventas)
@router.get("/api/reportes/ventas", tags=["reportes"], dependencies=administracion)
def historial_ventas(desde: str = "2020-01-01", hasta: str = "2030-12-31") -> dict[str, Any]:
    return table_payload(*historial.fetch_sales_history(*rango_fechas(desde, hasta, completo=True)))


@router.get("/api/compras/historial", tags=["operaciones"], dependencies=compras)
@router.get("/api/reportes/compras", tags=["reportes"], dependencies=administracion)
def historial_compras(desde: str = "2020-01-01", hasta: str = "2030-12-31") -> dict[str, Any]:
    return table_payload(*historial.fetch_purchase_history(*rango_fechas(desde, hasta, completo=True)))


@router.get("/api/ventas/{id_venta}/detalle", tags=["operaciones"], dependencies=ventas)
@router.get("/api/reportes/ventas/{id_venta}/detalle", tags=["reportes"], dependencies=administracion)
def detalle_venta(id_venta: int) -> dict[str, Any]:
    return table_payload(*historial.fetch_sale_detail(id_venta))


@router.get("/api/compras/{id_compra}/detalle", tags=["operaciones"], dependencies=compras)
@router.get("/api/reportes/compras/{id_compra}/detalle", tags=["reportes"], dependencies=administracion)
def detalle_compra(id_compra: int) -> dict[str, Any]:
    return table_payload(*historial.fetch_purchase_detail(id_compra))

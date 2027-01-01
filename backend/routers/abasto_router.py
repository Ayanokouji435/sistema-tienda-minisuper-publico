"""Caducidades y reposición de mercancía según consumo del último mes."""

from datetime import date, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from .. import db, lotes, permisos
from ..auth import require_any_permission, require_permission
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe, table_payload

router = APIRouter(prefix="/api/abasto", tags=["abasto"])
Inventario = Annotated[dict, Depends(require_permission("puede_ver_stock"))]


class Asignar(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    producto: int = Field(gt=0)
    codigo: str = Field(min_length=1, max_length=60)
    caducidad: date
    cantidad: int = Field(strict=True, gt=0, le=2147483647)
    sin_asignar: int = Field(strict=True, ge=0)


@router.post("/lotes")
def asignar(datos: Asignar, user: Annotated[dict, Depends(require_any_permission(*permisos.AJUSTAR))]):
    with db.sql_cursor(commit=True) as cur:
        disponible = cur.execute(
            "SELECT p.stock-ISNULL((SELECT SUM(saldo) FROM dbo.lote_producto WHERE id_producto=p.id_producto),0) "
            "FROM dbo.producto p WITH (UPDLOCK,HOLDLOCK) WHERE p.id_producto=?", datos.producto,
        ).fetchval()
        if disponible != datos.sin_asignar:
            raise HTTPException(409, "Las existencias cambiaron. Actualiza el inventario.")
        lote = lotes.asignar(cur, datos.producto, datos.codigo, datos.caducidad, datos.cantidad, user["id_empleado"])
        return {"id_lote": lote}


@router.get("/lotes")
def consultar(user: Inventario, dias: Annotated[int, Query(ge=1, le=365)] = 30):
    hoy = get_cdmx_now_naive().date()
    cols, filas = db.fetchall(
        "SELECT l.id_lote,p.id_producto,p.nombre AS producto,l.codigo AS lote,l.caducidad,"
        "DATEDIFF(day,?,l.caducidad) AS dias,p.unidad_medida,l.saldo AS cantidad "
        "FROM dbo.lote_producto l JOIN dbo.producto p ON p.id_producto=l.id_producto "
        "WHERE l.saldo>0 ORDER BY l.caducidad,p.nombre,l.id_lote", (hoy,),
    )
    registros = db.filas_como_dict(cols, filas)
    if user["rol"] == "DUENO":
        for lote in registros:
            dias_restantes = lote["dias"]
            if 0 <= dias_restantes <= 7:
                lote["descuento_sugerido"] = 30 if dias_restantes <= 1 else 15 if dias_restantes <= 3 else 10
    _, sin_lote = db.fetchall(
        "SELECT p.id_producto,p.nombre,p.unidad_medida,p.stock-ISNULL(SUM(l.saldo),0) AS disponibles "
        "FROM dbo.producto p LEFT JOIN dbo.lote_producto l ON l.id_producto=p.id_producto "
        "WHERE p.activo=1 AND p.id_estatus=1 AND ISNULL(p.eliminado,0)=0 "
        "GROUP BY p.id_producto,p.nombre,p.unidad_medida,p.stock HAVING p.stock>ISNULL(SUM(l.saldo),0) "
        "ORDER BY p.nombre"
    )
    return json_safe({
        "lotes": registros, "sin_lote": sin_lote,
        "vencidos": sum(1 for f in registros if f["dias"] < 0),
        "proximos": sum(1 for f in registros if 0 <= f["dias"] <= dias),
    })


@router.get("/reposicion")
def reposicion(user: Inventario, dias: Annotated[int, Query(ge=1, le=90)] = 7, todos: bool = False):
    hoy = get_cdmx_now_naive().date()
    cols, filas = db.fetchall("""
        DECLARE @hoy date=?, @dias int=?, @todos bit=?, @dueno bit=?;
        WITH ventas AS (
            SELECT id_producto,
                   SUM(CASE WHEN fecha>=DATEADD(day,-29,@hoy) THEN CAST(cantidad AS BIGINT) ELSE 0 END) cantidad,
                   SUM(CASE WHEN fecha>=DATEADD(day,-28,@hoy) AND fecha<@hoy THEN CAST(cantidad AS BIGINT) *
                       (@dias/7 + CASE WHEN (DATEDIFF(day,@hoy,fecha)%7+7)%7<@dias%7 THEN 1 ELSE 0 END)
                       ELSE 0 END) ponderada
            FROM dbo.v_partidas_netas
            WHERE fecha>=DATEADD(day,-29,@hoy) AND fecha<DATEADD(day,1,@hoy) GROUP BY id_producto
        ), temporada AS (
            SELECT id_producto,SUM(CAST(cantidad AS BIGINT)) cantidad FROM dbo.v_partidas_netas
            WHERE fecha>=DATEADD(day,-364,@hoy) AND fecha<DATEADD(day,@dias-364,@hoy)
            GROUP BY id_producto
        ), pedidos AS (
            SELECT d.id_producto,SUM(CAST(d.solicitado AS BIGINT)-d.recibido) cantidad
            FROM dbo.partida_pedido d JOIN dbo.pedido_compra o ON d.id_pedido=o.id_pedido
            WHERE o.estado IN ('PENDIENTE','PARCIAL') GROUP BY d.id_producto
        ), costos AS (
            SELECT d.id_producto,c.id_proveedor,d.costo,
                   ROW_NUMBER() OVER(PARTITION BY d.id_producto,c.id_proveedor ORDER BY c.fecha DESC,d.id_detalle DESC) pos
            FROM dbo.detalle_compra d JOIN dbo.compra c ON c.id_compra=d.id_compra
            WHERE @dueno=1 AND c.id_proveedor IS NOT NULL
        ), caducos AS (
            SELECT id_producto,SUM(saldo) AS cantidad FROM dbo.lote_producto
            WHERE caducidad<@hoy GROUP BY id_producto
        ), demanda AS (
            SELECT p.nombre AS producto,p.unidad_medida,p.stock-ISNULL(l.cantidad,0) AS disponible,
                   p.stock_minimo,p.stock_maximo,ISNULL(v.cantidad,0) AS ventas_30_dias,
                   p.id_producto,ISNULL(o.cantidad,0) en_camino,t.cantidad temporada_anterior,
                   CEILING(CASE WHEN t.cantidad>0 THEN (ISNULL(v.ponderada,0)+t.cantidad)/5.0
                                ELSE ISNULL(v.ponderada,0)/4.0 END) AS proyeccion
            FROM dbo.producto p LEFT JOIN ventas v ON v.id_producto=p.id_producto
            LEFT JOIN caducos l ON l.id_producto=p.id_producto
            LEFT JOIN temporada t ON t.id_producto=p.id_producto
            LEFT JOIN pedidos o ON o.id_producto=p.id_producto
            WHERE p.activo=1 AND p.id_estatus=1 AND ISNULL(p.eliminado,0)=0
        )
        SELECT producto,unidad_medida,disponible,ventas_30_dias,stock_minimo,en_camino,temporada_anterior,
               CAST(ventas_30_dias/30.0 AS decimal(18,2)) venta_diaria,
               CASE WHEN disponible<=0 THEN 0 WHEN ventas_30_dias>0
                    THEN CAST(disponible*30.0/ventas_30_dias AS decimal(18,1)) END dias_restantes,
               CAST(CASE WHEN proyeccion>0 THEN proyeccion ELSE 0 END AS BIGINT) AS demanda_prevista,
               proveedor_economico,
               CAST(CASE WHEN disponible+en_camino<meta THEN CEILING(meta)-disponible-en_camino ELSE 0 END AS BIGINT) sugerido
        FROM demanda d
        OUTER APPLY (
            SELECT TOP 1 pr.nombre proveedor_economico FROM costos c
            JOIN dbo.proveedor pr ON pr.id_proveedor=c.id_proveedor
            WHERE c.pos=1 AND c.id_producto=d.id_producto AND c.costo>0 AND pr.eliminado=0 AND pr.id_estatus=1
            ORDER BY c.costo,pr.id_proveedor
        ) proveedor
        CROSS APPLY (SELECT CASE WHEN proyeccion>stock_minimo THEN proyeccion ELSE stock_minimo END AS objetivo) a
        CROSS APPLY (SELECT CASE WHEN stock_maximo>0 AND stock_maximo<objetivo
                                 THEN stock_maximo ELSE objetivo END AS meta) b
        WHERE @todos=1 OR disponible+en_camino<meta ORDER BY sugerido DESC,producto
    """, (hoy, dias, int(todos), int(user["rol"] == "DUENO")))
    return table_payload(cols, filas)


@router.get("/perdidas")
def perdidas(user: Inventario):
    hoy = get_cdmx_now_naive().date()
    cols, filas = db.fetchall(
        "SELECT a.fecha,p.nombre AS producto,p.unidad_medida,ABS(a.cantidad) AS cantidad,a.nota,"
        "a.costo_perdida FROM dbo.inventario_ajuste a JOIN dbo.producto p ON p.id_producto=a.id_producto "
        "WHERE a.tipo='MERMA' AND a.fecha>=? AND a.fecha<? ORDER BY a.fecha DESC",
        (hoy-timedelta(days=29), hoy+timedelta(days=1)),
    )
    if user["rol"] != "DUENO":
        return {"tabla": table_payload(cols[:-1], [list(f)[:-1] for f in filas])}
    return json_safe({"tabla": table_payload(cols, filas), "total": sum(f[-1] or 0 for f in filas)})

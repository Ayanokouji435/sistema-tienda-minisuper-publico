"""Rentabilidad y actividad de caja a partir de partidas y devoluciones contabilizadas."""

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import db
from ..auth import Administrador
from ..fechas import get_cdmx_now_naive
from ..utils import centavos, json_safe
from . import exportes_router as exportes
from .filtros import rango_fechas

router = APIRouter(prefix="/api/analisis", tags=["analisis"])
logger = logging.getLogger(__name__)
Frecuencia = Literal["DIARIO", "SEMANAL", "MENSUAL"]


class Meta(BaseModel):
    importe: Decimal = Field(ge=0, decimal_places=2, max_digits=14)


class Programa(BaseModel):
    frecuencia: Frecuencia
    activo: bool


def periodo_cerrado(hoy: date, frecuencia: Frecuencia):
    if frecuencia == "DIARIO":
        ayer = hoy - timedelta(days=1)
        return ayer, ayer
    if frecuencia == "SEMANAL":
        domingo = hoy - timedelta(days=hoy.weekday()+1)
        return domingo - timedelta(days=6), domingo
    ultimo = hoy.replace(day=1) - timedelta(days=1)
    return ultimo.replace(day=1), ultimo


def periodos_pendientes(cur):
    hoy = get_cdmx_now_naive().date()
    programas = cur.execute("SELECT frecuencia,fin FROM dbo.reporte_periodico WHERE activo=1").fetchall()
    for frecuencia, anterior in programas:
        inicio, fin = periodo_cerrado(hoy, frecuencia)
        if not anterior or anterior < fin:
            yield frecuencia, inicio, fin


def generar_pendientes():
    with db.sql_cursor() as cur:
        pendientes = list(periodos_pendientes(cur))
    errores = []
    for frecuencia, inicio, fin in pendientes:
        try:
            fechas = (inicio.isoformat(), fin.isoformat())
            datos = exportes._recoger_datos("reporte", *fechas)
            contenido = exportes._pdf_bytes("reporte", datos, *fechas)
            db.execute(
                "UPDATE dbo.reporte_periodico SET inicio=?,fin=?,generado=?,pdf=? "
                "WHERE frecuencia=? AND activo=1 AND (fin IS NULL OR fin<?)",
                (inicio, fin, get_cdmx_now_naive(), contenido, frecuencia, fin),
            )
        except Exception:
            logger.exception("No se generó el reporte %s", frecuencia)
            errores.append(frecuencia)
    return errores


@router.post("/programar")
def programar(datos: Programa, user: Administrador):
    db.execute("UPDATE dbo.reporte_periodico SET activo=? WHERE frecuencia=?", (datos.activo, datos.frecuencia))
    if datos.activo and datos.frecuencia in generar_pendientes():
        raise HTTPException(500, "Se guardó la programación. La generación del PDF se reintentará automáticamente.")
    return {"ok": True}


@router.get("/descarga/{frecuencia}")
def descargar(frecuencia: Frecuencia, user: Administrador):
    fila = db.fetchone("SELECT fin,pdf FROM dbo.reporte_periodico WHERE frecuencia=?", (frecuencia,))
    if not fila or not fila[1]:
        raise HTTPException(404, "Todavía no se generó el informe.")
    return exportes._respuesta(bytes(fila[1]), f"Reporte-{frecuencia}-{fila[0]}.pdf", "application/pdf")


@router.post("/meta")
def guardar_meta(datos: Meta, user: Administrador):
    mes = get_cdmx_now_naive().date().replace(day=1)
    db.execute(
        "UPDATE dbo.meta_venta WITH (UPDLOCK,HOLDLOCK) SET importe=? WHERE mes=?; "
        "IF @@ROWCOUNT=0 INSERT dbo.meta_venta(mes,importe) VALUES (?,?)",
        (datos.importe, mes, mes, datos.importe),
    )
    return {"ok": True}


def _actual(cur):
    hoy = get_cdmx_now_naive().date()
    mes = hoy.replace(day=1)
    meta = cur.execute("SELECT importe FROM dbo.meta_venta WHERE mes=?", mes).fetchval()
    dias = dict(cur.execute(
        "SELECT CAST(fecha AS date),SUM(total) FROM dbo.v_ventas_netas WHERE fecha>=? AND fecha<? "
        "GROUP BY CAST(fecha AS date)", min(mes, hoy-timedelta(days=28)), hoy+timedelta(days=1),
    ).fetchall())
    proyeccion = []
    for n in range(30):
        dia = hoy + timedelta(days=n)
        muestra = [dias.get(hoy+timedelta(days=n % 7, weeks=-i), 0) for i in range(1, 5)]
        proyeccion.append(dict(fecha=dia, previsto=centavos(sum(muestra, Decimal(0)) / 4)))
    return dict(meta=meta or 0, vendido=sum(v for dia,v in dias.items() if dia>=mes),
                proyeccion=proyeccion[:7], proyeccion_30=proyeccion, mes=mes, programas=db.registros(cur,
                "SELECT frecuencia,activo,inicio,fin,generado FROM dbo.reporte_periodico ORDER BY frecuencia"))


@router.get("")
def analizar(desde: str, hasta: str, user: Administrador):
    inicio, fin = rango_fechas(desde, hasta, completo=True)
    with db.sql_cursor() as cur:
        datos = _actual(cur)
        datos["margenes"] = db.registros(cur, """
            DECLARE @desde date=?, @hasta date=DATEADD(day,1,CAST(? AS date));
            WITH saldos AS (
                SELECT id_producto, ventas, costo, estimadas, CAST(0 AS decimal(18,2)) merma
                FROM dbo.costos_periodo(@desde,@hasta)
                UNION ALL
                SELECT id_producto,0,0,0,costo_perdida FROM dbo.inventario_ajuste
                WHERE fecha>=@desde AND fecha<@hasta AND costo_perdida>0
            )
            SELECT CASE WHEN GROUPING(p.id_producto)=0 THEN 'productos'
                        WHEN GROUPING(p.id_categoria)=0 THEN 'categorias' ELSE 'proveedores' END grupo,
                   CASE WHEN GROUPING(p.id_producto)=0 THEN MAX(p.nombre)
                        WHEN GROUPING(p.id_categoria)=0 THEN COALESCE(MAX(c.nombre),'Sin categoría')
                        ELSE COALESCE(MAX(pr.nombre),'Sin proveedor') END nombre,
                   SUM(l.ventas) ventas,SUM(l.costo) costo,
                   SUM(l.ventas-l.costo) utilidad, SUM(l.estimadas) partidas_estimadas,
                   SUM(l.merma) mermas,
                   SUM(l.ventas-l.costo-l.merma) utilidad_tras_mermas
            FROM saldos l JOIN dbo.producto p ON p.id_producto=l.id_producto
            LEFT JOIN dbo.categoria c ON c.id_categoria=p.id_categoria
            LEFT JOIN dbo.proveedor pr ON pr.id_proveedor=p.id_proveedor_principal
            GROUP BY GROUPING SETS ((p.id_producto),(p.id_categoria),(p.id_proveedor_principal))
            ORDER BY utilidad DESC,nombre
        """, inicio, fin)
        datos["horas"] = db.registros(cur, """
            SELECT (DATEDIFF(day,'19000101',fecha)%7+7)%7 dia,DATEPART(hour,fecha) hora,
                   SUM(transacciones) tickets,SUM(total) ventas_netas
            FROM dbo.v_ventas_netas WHERE fecha>=? AND fecha<DATEADD(day,1,CAST(? AS date))
            GROUP BY (DATEDIFF(day,'19000101',fecha)%7+7)%7,DATEPART(hour,fecha)
            ORDER BY tickets DESC,ventas_netas DESC,dia,hora
        """, inicio, fin)
        for fila in datos["horas"]:
            fila["dia"] = ("Lunes","Martes","Miércoles","Jueves","Viernes","Sábado","Domingo")[fila["dia"]]
            fila["hora"] = f"{fila['hora']:02d}:00"
        datos["pares"] = db.registros(cur, """
            WITH cesta AS (
                SELECT DISTINCT v.id_venta,d.id_producto FROM dbo.venta v
                JOIN dbo.detalle_venta d ON v.id_venta=d.id_venta
                WHERE v.fecha>=? AND v.fecha<DATEADD(day,1,CAST(? AS date))
                AND d.cantidad>ISNULL((SELECT SUM(r.cantidad) FROM dbo.detalle_devolucion r
                                      WHERE r.id_detalle=d.id_detalle),0)
            )
            SELECT TOP 100 MAX(p.nombre) producto,MAX(q.nombre) junto_con,COUNT(*) tickets
            FROM cesta a JOIN cesta b ON a.id_venta=b.id_venta AND b.id_producto>a.id_producto
            JOIN dbo.producto p ON p.id_producto=a.id_producto JOIN dbo.producto q ON q.id_producto=b.id_producto
            GROUP BY a.id_producto,b.id_producto ORDER BY tickets DESC,a.id_producto,b.id_producto
        """, inicio, fin)
        datos["periodos"] = db.registros(cur, """
            SELECT YEAR(fecha) anio,MONTH(fecha) mes,SUM(total) ventas,SUM(transacciones) tickets
            FROM dbo.v_ventas_netas WHERE fecha>=? AND fecha<DATEADD(day,1,CAST(? AS date))
            GROUP BY GROUPING SETS ((YEAR(fecha),MONTH(fecha)),(YEAR(fecha)))
            ORDER BY anio DESC,mes DESC
        """, inicio, fin)
    return json_safe(datos)

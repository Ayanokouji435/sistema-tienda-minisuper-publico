"""Asistencia individual y supervisión de la tienda."""

from datetime import timedelta

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import db, reportes
from ..auth import Administrador, UsuarioActual
from ..fechas import desde_utc, get_cdmx_now_naive
from ..utils import json_safe
from .dashboard_router import avisos_dueno

router = APIRouter(prefix="/api/control", tags=["control"])


class Marca(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # La salida identifica exactamente la jornada que se vio en pantalla.
    jornada: int | None = Field(gt=0, le=9223372036854775807)


@router.post("/asistencia")
def marcar(datos: Marca, user: UsuarioActual):
    empleado = user["id_empleado"]
    with db.sql_cursor(commit=True) as cur:
        abierta = cur.execute(
            "SELECT id_asistencia FROM dbo.asistencia WITH (UPDLOCK,HOLDLOCK) "
            "WHERE id_empleado=? AND salida IS NULL", empleado,
        ).fetchval()
        if abierta != datos.jornada:
            raise HTTPException(409, "La jornada cambió. Actualiza la pantalla antes de continuar.")
        ahora = get_cdmx_now_naive()
        if abierta is None:
            abierta = cur.execute(
                "INSERT dbo.asistencia(id_empleado,entrada) OUTPUT inserted.id_asistencia VALUES (?,?)",
                empleado, ahora,
            ).fetchval()
        else:
            cur.execute("UPDATE dbo.asistencia SET salida=? WHERE id_asistencia=? AND entrada<=?",
                        ahora, abierta, ahora)
            if not cur.rowcount:
                raise HTTPException(409, "La hora del equipo es anterior a la entrada.")
        return {"jornada": abierta}


@router.get("/asistencia")
def asistencia(user: UsuarioActual):
    ahora = get_cdmx_now_naive()
    with db.sql_cursor() as cur:
        filas = db.registros(cur, """
            SELECT a.id_asistencia,a.id_empleado,e.nombre AS empleado,a.entrada,a.salida,
                   DATEDIFF_BIG(SECOND,a.entrada,COALESCE(a.salida,?))/60 minutos
            FROM dbo.asistencia a JOIN dbo.empleado e ON a.id_empleado=e.id_empleado
            WHERE (a.id_empleado=? OR ?='DUENO') AND (a.entrada>=? OR a.salida IS NULL)
            ORDER BY a.entrada DESC,a.id_asistencia DESC
        """, ahora, user["id_empleado"], user["rol"], ahora.date() - timedelta(days=29))
    actual = next((f for f in filas if f["id_empleado"] == user["id_empleado"] and not f["salida"]), None)
    return json_safe({"actual": actual, "filas": filas})


@router.get("/bitacora")
def bitacora(user: Administrador, antes: int | None = None):
    if antes is not None and not 0 < antes <= 9223372036854775807:
        raise HTTPException(422, "Registro inválido.")
    with db.sql_cursor() as cur:
        filas = db.registros(cur, """
            SELECT TOP 201 id,fecha,usuario,accion,detalle,ip,
                   CASE WHEN exito=1 THEN 'Correcto' ELSE 'Fallido' END resultado
            FROM dbo.auth_auditoria WHERE id<? ORDER BY id DESC
        """, antes or 9223372036854775807)
    for fila in filas:
        fila["fecha"] = desde_utc(fila["fecha"])
    return json_safe({"filas": filas[:200], "antes": filas[199]["id"] if len(filas) > 200 else None})


@router.get("/avisos")
def avisos(user: Administrador):
    hoy = get_cdmx_now_naive().date()
    resumen = {**avisos_dueno(), **reportes.metricas_stock()}
    with db.sql_cursor() as cur:
        ultimo = None
        if cur.execute("SELECT OBJECT_ID('dbo.respaldo_bd_historial','U')").fetchval():
            ultimo = cur.execute(
                "SELECT MAX(fecha) FROM dbo.respaldo_bd_historial "
                "WHERE operacion LIKE 'BACKUP[_]%' AND estado='OK' AND base_datos=DB_NAME()"
            ).fetchval()
        resumen["respaldo"] = int(ultimo is None or ultimo.date() < hoy - timedelta(days=7))
        alertas = db.registros(cur, """
            DECLARE @desde date=?, @hasta date=?;
            SELECT e.nombre empleado, 'Cancelaciones' motivo, COUNT(*) casos
            FROM dbo.devolucion d JOIN dbo.empleado e ON e.id_empleado=d.id_empleado
            WHERE d.tipo='CANCELACION' AND d.fecha>=@desde AND d.fecha<@hasta
            GROUP BY e.id_empleado,e.nombre HAVING COUNT(*)>=3
            UNION ALL
            SELECT e.nombre, 'Descuento autorizado de 20 % o más', COUNT(DISTINCT v.id_venta)
            FROM dbo.autorizacion_precio a JOIN dbo.venta v ON a.id_venta=v.id_venta
            JOIN dbo.empleado e ON e.id_empleado=v.id_empleado
            WHERE v.fecha>=@desde AND v.fecha<@hasta AND a.catalogo>0 AND a.aplicado<=0.8*a.catalogo
            GROUP BY e.id_empleado,e.nombre
            UNION ALL
            SELECT e.nombre, 'Devoluciones frecuentes', COUNT(DISTINCT d.id_venta)
            FROM dbo.devolucion d JOIN dbo.empleado e ON e.id_empleado=d.id_empleado
            WHERE d.tipo<>'CANCELACION' AND d.fecha>=@desde AND d.fecha<@hasta
            GROUP BY e.id_empleado,e.nombre HAVING COUNT(DISTINCT d.id_venta)>=3
            UNION ALL
            SELECT e.nombre, 'Diferencia de caja', COUNT(*)
            FROM dbo.turno_caja t JOIN dbo.empleado e ON e.id_empleado=t.id_empleado
            WHERE t.cierre>=@desde AND t.cierre<@hasta AND t.esperado<>t.contado
            GROUP BY e.id_empleado,e.nombre
            ORDER BY casos DESC,empleado
        """, hoy - timedelta(days=6), hoy + timedelta(days=1))
    return json_safe({"resumen": resumen, "alertas": alertas, "ultimo": ultimo})

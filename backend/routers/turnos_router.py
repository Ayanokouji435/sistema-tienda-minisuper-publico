"""Apertura, conciliación y movimientos de efectivo de cada cajero."""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import db, turnos, sql_comun
from ..auth import require_permission
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe

router = APIRouter(prefix="/api/turnos", tags=["turnos"])
Cajero = Annotated[dict, Depends(require_permission("puede_crear_ventas"))]
Dinero = Annotated[Decimal, Field(ge=0, decimal_places=2, max_digits=12)]


class Datos(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Apertura(Datos):
    fondo: Dinero


class Movimiento(Datos):
    operacion: UUID
    tipo: Literal["ENTRADA", "RETIRO", "GASTO"]
    importe: Dinero = Field(gt=0)
    motivo: str = Field(min_length=3, max_length=200)


class Cierre(Datos):
    contado: Dinero
    esperado: Decimal = Field(decimal_places=2, max_digits=14)
    nota: str = Field(default="", max_length=300)


@router.get("")
def listar(user: Cajero):
    with db.sql_cursor() as cur:
        cur.execute(
            "SELECT t.*,r.reservado,t.esperado-r.reservado disponible FROM dbo.v_saldos_turno t "
            "CROSS APPLY (SELECT ISNULL(SUM(efectivo),0) reservado FROM dbo.reembolso_proveedor "
            "WHERE id_turno=t.id_turno AND estado='PENDIENTE') r WHERE (id_empleado=? OR ?='DUENO') "
            "ORDER BY CASE WHEN cierre IS NULL THEN 0 ELSE 1 END, id_turno DESC",
            user["id_empleado"], user["rol"],
        )
        return json_safe(db.registros(cur))


@router.get("/{turno}/movimientos")
def movimientos(turno: int, user: Cajero):
    with db.sql_cursor() as cur:
        cur.execute(
            "SELECT m.id_movimiento,m.fecha,m.tipo,m.importe,m.motivo,e.nombre AS empleado "
            "FROM dbo.movimiento_caja m JOIN dbo.turno_caja t ON t.id_turno=m.id_turno "
            "JOIN dbo.empleado e ON e.id_empleado=m.id_empleado "
            "WHERE t.id_turno=? AND (t.id_empleado=? OR ?='DUENO') ORDER BY m.id_movimiento DESC",
            turno, user["id_empleado"], user["rol"],
        )
        return json_safe(db.registros(cur))


@router.post("")
def abrir(datos: Apertura, user: Cajero):
    empleado = user["id_empleado"]
    with db.sql_cursor(commit=True) as cur:
        previo = turnos.ultimo(cur, empleado)
        if previo and previo.cierre is None:
            raise HTTPException(409, "Ya tienes un turno abierto.")
        turnos.comprobar_pendientes(cur, empleado)
        turno = cur.execute(
            "INSERT dbo.turno_caja(id_empleado,apertura,fondo) OUTPUT INSERTED.id_turno VALUES (?,?,?)",
            empleado, get_cdmx_now_naive(), datos.fondo,
        ).fetchval()
        return {"id_turno": turno}


@router.post("/{turno}/movimientos")
def registrar(turno: int, datos: Movimiento, user: Cajero):
    with db.sql_cursor(commit=True) as cur:
        empleado = turnos.bloquear_abierto(cur, turno, user)
        anterior = cur.execute(
            "SELECT id_turno,tipo,importe,motivo FROM dbo.movimiento_caja WITH (UPDLOCK,HOLDLOCK) "
            "WHERE operacion=?", str(datos.operacion),
        ).fetchone()
        if anterior:
            if tuple(anterior) != (turno, datos.tipo, datos.importe, datos.motivo):
                raise HTTPException(409, "La operación anterior ya se guardó. Revisa el historial.")
            return {"ok": True}
        if datos.tipo != "ENTRADA" and datos.importe > turnos.saldo(cur, turno):
            raise HTTPException(409, "La salida supera el efectivo disponible en el turno.")
        cur.execute(
            sql_comun.INSERTAR_MOVIMIENTO_CAJA, turno, get_cdmx_now_naive(), empleado, datos.tipo,
            datos.importe, datos.motivo, str(datos.operacion),
        )
        return {"ok": True}


@router.post("/{turno}/cierre")
def cerrar(turno: int, datos: Cierre, user: Cajero):
    with db.sql_cursor(commit=True) as cur:
        empleado = turnos.bloquear_abierto(cur, turno, user, permitir_dueno=True)
        turnos.comprobar_pendientes(cur, empleado)
        esperado = turnos.saldo(cur, turno)
        if esperado != datos.esperado:
            raise HTTPException(409, "El efectivo esperado cambió. Actualiza y verifica el conteo.")
        cur.execute(
            "UPDATE dbo.turno_caja SET cierre=?,cerrado_por=?,esperado=?,contado=?,nota=? "
            "WHERE id_turno=? AND cierre IS NULL",
            get_cdmx_now_naive(), user["id_empleado"], esperado, datos.contado, datos.nota or None, turno,
        )
        return json_safe({"esperado": esperado, "contado": datos.contado, "diferencia": datos.contado - esperado})

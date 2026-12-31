"""Apertura, conciliación y movimientos de efectivo de cada cajero."""

import hmac
import json
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import ajustes, db, turnos, sql_comun
from ..auth import Administrador, Cajero, JWT_SECRET
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe

router = APIRouter(prefix="/api/turnos", tags=["turnos"])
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


DENOMINACIONES = (100000, 50000, 20000, 10000, 5000, 2000, 1000, 500, 200, 100, 50, 20, 10, 5)


class Politica(Datos):
    ciego: bool


def _ciego(cur):
    return cur.execute(sql_comun.LEER_AJUSTE, "cierre_ciego").fetchval() == "1"


def _revision(turno, saldo):
    # Vincula la confirmación al efectivo visto al cargar el turno sin revelarlo.
    return hmac.digest(JWT_SECRET.encode(), f"turno:{turno}:{saldo:.2f}".encode(), "sha256").hex()


@router.get("/politica")
def politica(user: Cajero):
    with db.sql_cursor() as cur:
        return {"ciego": _ciego(cur), "centavos": DENOMINACIONES}


@router.post("/politica")
def configurar(datos: Politica, user: Administrador):
    with db.sql_cursor(commit=True) as cur:
        ajustes.guardar_ajuste(cur, "cierre_ciego", "1" if datos.ciego else "0")
    return {"ciego": datos.ciego}


class Cierre(Datos):
    contado: Dinero
    esperado: Decimal | None = Field(default=None, decimal_places=2, max_digits=14)
    revision: str = Field(default="", pattern="^[a-f0-9]{64}$")
    arqueo: dict[str, Annotated[int, Field(ge=0, le=999999, strict=True)]] | None = None
    nota: str = Field(default="", max_length=300)


@router.get("")
def listar(user: Cajero):
    with db.sql_cursor() as cur:
        cur.execute(
            "SELECT t.*,c.ciego,c.arqueo,r.reservado,t.esperado-r.reservado disponible FROM dbo.v_saldos_turno t "
            "JOIN dbo.turno_caja c ON c.id_turno=t.id_turno "
            "CROSS APPLY (SELECT ISNULL(SUM(efectivo),0) reservado FROM dbo.reembolso_proveedor "
            "WHERE id_turno=t.id_turno AND estado='PENDIENTE') r WHERE (t.id_empleado=? OR ?='DUENO') "
            "ORDER BY CASE WHEN t.cierre IS NULL THEN 0 ELSE 1 END, t.id_turno DESC",
            user["id_empleado"], user["rol"],
        )
        filas = db.registros(cur)
        for fila in filas:
            if fila["arqueo"]:
                fila["arqueo"] = json.loads(fila["arqueo"])
            if fila["ciego"] and not fila["cierre"] and user["rol"] != "DUENO":
                fila["revision"] = _revision(fila["id_turno"], fila["esperado"])
                for campo in ("efectivo", "esperado", "disponible", "tarjeta", "transferencia",
                              "entradas", "retiros", "gastos", "reembolsos", "fondo"):
                    del fila[campo]
        return json_safe(filas)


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
            "INSERT dbo.turno_caja(id_empleado,apertura,fondo,ciego) OUTPUT INSERTED.id_turno VALUES (?,?,?,?)",
            empleado, get_cdmx_now_naive(), datos.fondo, _ciego(cur),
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
        ciego = cur.execute("SELECT ciego FROM dbo.turno_caja WHERE id_turno=?", turno).fetchval()
        if datos.arqueo is not None:
            permitidas = {str(d) for d in DENOMINACIONES}
            if not datos.arqueo or datos.arqueo.keys() - permitidas:
                raise HTTPException(422, "El arqueo contiene denominaciones inválidas.")
            if sum(int(d) * n for d, n in datos.arqueo.items()) != datos.contado * 100:
                raise HTTPException(422, "El desglose no coincide con el efectivo contado.")
        if ciego and user["rol"] != "DUENO":
            vigente = hmac.compare_digest(_revision(turno, esperado), datos.revision)
        else:
            vigente = esperado == datos.esperado
        if not vigente:
            raise HTTPException(409, "El efectivo esperado cambió. Actualiza y verifica el conteo.")
        cur.execute(
            "UPDATE dbo.turno_caja SET cierre=?,cerrado_por=?,esperado=?,contado=?,nota=?,arqueo=? "
            "WHERE id_turno=? AND cierre IS NULL",
            get_cdmx_now_naive(), user["id_empleado"], esperado, datos.contado, datos.nota or None,
            json.dumps(datos.arqueo) if datos.arqueo else None, turno,
        )
        return json_safe({"esperado": esperado, "contado": datos.contado, "diferencia": datos.contado - esperado})

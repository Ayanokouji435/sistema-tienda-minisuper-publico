"""Anticipos y depósitos de efectivo que no son ingresos por venta."""

import json
from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import Field

from .. import db, lotes, operaciones, sql_comun, turnos
from ..auth import Administrador, Cajero
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe
from .turnos_router import Datos, Dinero
from .ventas_write_router import Cotizacion, calcular_cotizacion, _producto_para_operacion

router = APIRouter(prefix="/api/reservas", tags=["reservas"])


class Apartar(Cotizacion):
    cliente: int = Field(gt=0)
    vence: date
    anticipo: Dinero = Field(gt=0)


class Accion(Datos):
    operacion: UUID
    folio: int = Field(gt=0, le=9223372036854775807)
    saldo: Dinero = Field(gt=0)


class Abono(Accion):
    importe: Dinero = Field(gt=0)


class Envase(Datos):
    operacion: UUID
    concepto: str = Field(min_length=2, max_length=90)
    deposito: Dinero = Field(gt=0)
    cantidad: int = Field(gt=0, le=99999, strict=True)


class Retorno(Datos):
    operacion: UUID
    folio: int = Field(gt=0, le=9223372036854775807)
    cantidad: int = Field(gt=0, le=99999, strict=True)
    pendientes: int = Field(gt=0, le=99999, strict=True)


def _turno(cur, user, operacion):
    turno = turnos.turno_venta(cur, user["id_empleado"])
    if not turno:
        raise HTTPException(409, "Abre tu turno de caja para registrar el efectivo.")
    if cur.execute(
        "SELECT 1 FROM dbo.movimiento_caja WITH (UPDLOCK,HOLDLOCK) WHERE operacion=? "
        "UNION ALL SELECT 1 FROM dbo.abono_apartado WITH (UPDLOCK,HOLDLOCK) WHERE operacion=?",
        str(operacion), str(operacion),
    ).fetchval():
        raise HTTPException(409, "La operación ya se registró. Actualiza la lista antes de continuar.")
    return turno


def _movimiento(cur, user, turno, operacion, importe, motivo, *, aplicar_anticipo=False):
    if abs(importe) >= 10**10:
        raise HTTPException(422, "El importe excede el límite de caja.")
    if importe < 0 and not aplicar_anticipo and -importe > turnos.saldo(cur, turno):
        raise HTTPException(409, "No hay suficiente efectivo en el turno para devolver el depósito.")
    cur.execute(sql_comun.INSERTAR_MOVIMIENTO_CAJA, turno, get_cdmx_now_naive(), user["id_empleado"],
                "ENTRADA" if importe > 0 else "RETIRO", abs(importe), motivo, str(operacion))


def _pago(cur, folio, turno, operacion, importe):
    cur.execute("INSERT dbo.abono_apartado(id_apartado,id_turno,operacion,fecha,importe) VALUES (?,?,?,?,?)",
                folio, turno, str(operacion), get_cdmx_now_naive(), importe)


@router.post("/apartados")
def apartar(datos: Apartar, user: Cajero):
    if datos.revision or datos.anticipo >= datos.total or datos.total >= 10**10:
        raise HTTPException(422, "Usa una venta nueva y un anticipo menor al precio total.")
    hoy = get_cdmx_now_naive()
    if datos.vence < hoy.date():
        raise HTTPException(422, "La fecha de entrega ya pasó.")
    with db.sql_cursor(commit=True) as cur:
        turno = _turno(cur, user, datos.id)
        if not cur.execute(
            "SELECT 1 FROM dbo.cliente WHERE id_cliente=? AND ISNULL(eliminado,0)=0 AND id_estatus=1 "
            "AND nombre NOT IN ('Público general','Publico general')", datos.cliente,
        ).fetchval():
            raise HTTPException(422, "Selecciona un cliente registrado.")
        detalle = calcular_cotizacion(cur, datos, reservar=True)["filas"]
        folio = cur.execute(
            "INSERT dbo.apartado(id_cliente,fecha,vence,detalle,total,pagado) "
            "OUTPUT inserted.id_apartado VALUES (?,?,?,?,?,?)",
            datos.cliente, hoy, datos.vence, json.dumps(detalle), datos.total, datos.anticipo,
        ).fetchval()
        _movimiento(cur, user, turno, datos.id, datos.anticipo, f"Anticipo de apartado #{folio}")
        _pago(cur, folio, turno, datos.id, datos.anticipo)
        return {"folio": folio}


def _abierto(cur, datos):
    fila = cur.execute(
        "SELECT id_cliente,detalle,total,pagado FROM dbo.apartado WITH (UPDLOCK,HOLDLOCK) "
        "WHERE id_apartado=? AND estado='ACTIVO'", datos.folio,
    ).fetchone()
    if not fila or fila.total - fila.pagado != datos.saldo:
        raise HTTPException(409, "El saldo cambió. Actualiza antes de continuar.")
    return fila


@router.post("/abonar")
def abonar(datos: Abono, user: Cajero):
    if datos.importe > datos.saldo:
        raise HTTPException(422, "El abono supera el saldo pendiente.")
    with db.sql_cursor(commit=True) as cur:
        turno = _turno(cur, user, datos.operacion)
        fila = _abierto(cur, datos)
        venta = None
        if datos.importe < datos.saldo:
            _movimiento(cur, user, turno, datos.operacion, datos.importe, f"Abono de apartado #{datos.folio}")
            cur.execute("UPDATE dbo.apartado SET pagado=pagado+? WHERE id_apartado=?", datos.importe, datos.folio)
        else:
            # Liberación y venta son atómicas. El saldo del turno sólo aumenta por el último abono.
            detalle = json.loads(fila.detalle)
            cur.execute("UPDATE dbo.apartado SET estado='ENTREGADO',pagado=total WHERE id_apartado=?", datos.folio)
            for item in detalle:
                producto = item["id_producto"]
                _, unidad, stock = _producto_para_operacion(cur, producto, 409)
                if unidad != item["unidad"] or item["cantidad"] > lotes.disponible(cur, producto, stock):
                    raise HTTPException(409, "Revisa la unidad, existencias y caducidades antes de entregar.")
            venta = operaciones.guardar_venta(cur, empleado=user["id_empleado"], cliente=fila.id_cliente,
                                              metodo="EFECTIVO", detalle=detalle, pago=fila.total, cambio=Decimal(0))
            cur.execute("UPDATE dbo.apartado SET id_venta=? WHERE id_apartado=?", venta, datos.folio)
            _movimiento(cur, user, turno, datos.operacion, -fila.pagado,
                        f"Aplicación de anticipos #{datos.folio} a venta #{venta}", aplicar_anticipo=True)
        _pago(cur, datos.folio, turno, datos.operacion, datos.importe)
        return {"venta": venta}


@router.post("/cancelar")
def cancelar_apartado(datos: Accion, user: Administrador):
    with db.sql_cursor(commit=True) as cur:
        turno = _turno(cur, user, datos.operacion)
        fila = _abierto(cur, datos)
        _movimiento(cur, user, turno, datos.operacion, -fila.pagado, f"Devolución de apartado #{datos.folio}")
        _pago(cur, datos.folio, turno, datos.operacion, -fila.pagado)
        cur.execute("UPDATE dbo.apartado SET estado='CANCELADO',pagado=0 WHERE id_apartado=?", datos.folio)
        return {"ok": True}


@router.post("/envases")
def registrar_envase(datos: Envase, user: Cajero):
    with db.sql_cursor(commit=True) as cur:
        turno = _turno(cur, user, datos.operacion)
        folio = cur.execute(
            "INSERT dbo.envase(operacion,id_turno,fecha,concepto,deposito,cantidad) "
            "OUTPUT inserted.id_envase VALUES (?,?,?,?,?,?)",
            str(datos.operacion), turno, get_cdmx_now_naive(), datos.concepto, datos.deposito, datos.cantidad,
        ).fetchval()
        _movimiento(cur, user, turno, datos.operacion, datos.deposito * datos.cantidad, f"Depósito de envases #{folio}")
        return {"folio": folio}


@router.post("/retornar")
def retornar(datos: Retorno, user: Cajero):
    with db.sql_cursor(commit=True) as cur:
        turno = _turno(cur, user, datos.operacion)
        deposito = cur.execute(
            "SELECT deposito FROM dbo.envase WITH (UPDLOCK,HOLDLOCK) WHERE id_envase=? AND cantidad-devueltos=?",
            datos.folio, datos.pendientes,
        ).fetchval()
        if not deposito or datos.cantidad > datos.pendientes:
            raise HTTPException(409, "Verifica los envases que siguen pendientes.")
        _movimiento(cur, user, turno, datos.operacion, -deposito * datos.cantidad, f"Retorno de envases #{datos.folio}")
        cur.execute("UPDATE dbo.envase SET devueltos=devueltos+? WHERE id_envase=?", datos.cantidad, datos.folio)
        cur.execute("INSERT dbo.retorno_envase(operacion,id_envase,id_turno,fecha,cantidad) VALUES (?,?,?,?,?)",
                    str(datos.operacion), datos.folio, turno, get_cdmx_now_naive(), datos.cantidad)
        return {"ok": True}


@router.get("")
def consultar(user: Cajero):
    with db.sql_cursor() as cur:
        apartados = db.registros(cur, """
            SELECT a.id_apartado folio,c.nombre cliente,a.fecha,a.vence,a.total,a.pagado,a.total-a.pagado saldo,
                   a.detalle,CASE WHEN a.vence<? THEN 1 ELSE 0 END vencido
            FROM dbo.apartado a JOIN dbo.cliente c ON c.id_cliente=a.id_cliente
            WHERE a.estado='ACTIVO' ORDER BY a.vence,a.id_apartado
        """, get_cdmx_now_naive().date())
        for a in apartados:
            a["detalle"] = json.loads(a["detalle"])
        pagos = db.registros(cur, """
            SELECT TOP 300 p.fecha,a.id_apartado folio,p.id_turno,p.importe,a.estado,a.id_venta
            FROM dbo.abono_apartado p JOIN dbo.apartado a ON a.id_apartado=p.id_apartado ORDER BY p.fecha DESC
        """)
        envases = db.registros(cur, """
            SELECT id_envase folio,concepto,fecha,deposito,cantidad-devueltos pendientes
            FROM dbo.envase WHERE cantidad>devueltos ORDER BY id_envase DESC
        """)
        return json_safe(dict(apartados=apartados, pagos=pagos, envases=envases))

"""Carritos sin reserva de inventario ni datos de pago."""

import json
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import db
from .fechas import get_cdmx_now_naive


class Referencia(BaseModel):
    id: UUID
    revision: int = Field(gt=0, strict=True)


class Partida(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id_producto: int = Field(gt=0, strict=True)
    cantidad: int = Field(gt=0, le=2147483647, strict=True)


class Borrador(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    revision: int = Field(ge=0, strict=True)
    cliente: int | None = Field(default=None, gt=0)
    detalle: list[Partida] = Field(min_length=1, max_length=500)


def listar(empleado):
    with db.sql_cursor() as cur:
        filas = cur.execute(
            "SELECT s.id,s.revision,s.fecha,s.cliente,c.nombre,s.detalle,JSON_VALUE(s.cotizacion,'$.total') cotizado "
            "FROM dbo.carrito_suspendido s LEFT JOIN dbo.cliente c ON c.id_cliente=s.cliente "
            "WHERE s.empleado=? AND s.estado='SUSPENDIDO' ORDER BY s.fecha DESC", empleado,
        ).fetchall()
        return [
            dict(id=str(f.id), revision=f.revision, fecha=f.fecha.isoformat(), cliente=f.cliente,
                 nombre=f.nombre or "Público general", detalle=json.loads(f.detalle), cotizado=f.cotizado)
            for f in filas
        ]


def guardar(datos, empleado, *, cotizar=None):
    ids = {p.id_producto for p in datos.detalle}
    if len(ids) != len(datos.detalle):
        raise HTTPException(422, "Revisa los productos repetidos.")
    detalle = json.dumps([p.model_dump() for p in datos.detalle])
    with db.sql_cursor(commit=True) as cur:
        if datos.cliente and not cur.execute(
            "SELECT 1 FROM dbo.cliente WHERE id_cliente=? AND id_estatus=1 AND ISNULL(eliminado,0)=0",
            datos.cliente,
        ).fetchval():
            raise HTTPException(409, "El cliente ya no está activo.")
        if cur.execute(
            "SELECT COUNT(*) FROM dbo.producto WHERE activo=1 AND id_estatus=1 AND ISNULL(eliminado,0)=0 "
            "AND id_producto IN (SELECT TRY_CAST(value AS INT) FROM OPENJSON(?))", json.dumps(list(ids)),
        ).fetchval() != len(ids):
            raise HTTPException(409, "Hay productos que ya no están activos.")
        cotizacion = json.dumps(cotizar(cur, datos)) if cotizar else None
        previo = cur.execute(
            "SELECT empleado,estado,revision,detalle,cliente,cotizacion FROM dbo.carrito_suspendido WITH (UPDLOCK,HOLDLOCK) "
            "WHERE id=?", str(datos.id),
        ).fetchone()
        if previo and previo.empleado == empleado and previo.estado == "SUSPENDIDO":
            if (previo.revision == datos.revision + 1 and previo.cliente == datos.cliente
                    and previo.detalle == detalle and previo.cotizacion == cotizacion):
                return {"revision": previo.revision}
            if previo.revision == datos.revision:
                cur.execute(
                    "UPDATE dbo.carrito_suspendido SET cliente=?,detalle=?,cotizacion=?,fecha=?,revision=revision+1 WHERE id=?",
                    datos.cliente, detalle, cotizacion, get_cdmx_now_naive(), str(datos.id),
                )
                return {"revision": datos.revision + 1}
        if previo or datos.revision:
            raise HTTPException(409, "El carrito cambió. Actualiza la lista antes de continuar.")
        cur.execute(
            "INSERT dbo.carrito_suspendido(id,empleado,cliente,fecha,detalle,cotizacion) VALUES (?,?,?,?,?,?)",
            str(datos.id), empleado, datos.cliente, get_cdmx_now_naive(), detalle, cotizacion,
        )
        return {"revision": 1}


def finalizar(cur, empleado, referencia, estado):
    if referencia is None:
        return
    cur.execute(
        "UPDATE dbo.carrito_suspendido SET estado=? "
        "WHERE id=? AND empleado=? AND estado='SUSPENDIDO' AND revision=?",
        estado, str(referencia.id), empleado, referencia.revision,
    )
    if cur.rowcount != 1:
        raise HTTPException(409, "Este carrito se modificó o ya fue atendido. Revisa el historial y los cobros pendientes.")


def comprobar_intento(cur, intento):
    if intento and cur.execute(
        "SELECT 1 FROM dbo.intento_caja WITH (UPDLOCK,HOLDLOCK) WHERE intento=?", str(intento),
    ).fetchval():
        raise HTTPException(409, "Este intento ya se procesó. Revisa el historial y los cobros pendientes.")


def registrar_intento(cur, empleado, intento, carrito, *, venta=None, orden=None):
    if intento:
        cur.execute(
            "INSERT dbo.intento_caja(intento,empleado,id_venta,orden,carrito) VALUES (?,?,?,?,?)",
            str(intento), empleado, venta, orden, str(carrito.id) if carrito else None,
        )


def resolver_orden(cur, orden, *, pagada=False):
    # El llamador acaba de cambiar PENDIENTE bajo bloqueo. Al vencer se devuelve
    # el mismo folio con las cantidades editadas y sin precios, PIN ni datos de pago.
    cur.execute(
        "UPDATE s SET estado=?,revision=revision+1,fecha=? FROM dbo.carrito_suspendido s "
        "JOIN dbo.intento_caja i ON i.carrito=s.id AND i.empleado=s.empleado "
        "WHERE i.orden=? AND s.estado='ORDEN'",
        "COBRADO" if pagada else "SUSPENDIDO", get_cdmx_now_naive(), orden,
    )


def preparar_orden(cur, empleado, referencia, cliente, detalle):
    if referencia:
        finalizar(cur, empleado, referencia, "ORDEN")
        partidas = [{"id_producto": p["id_producto"], "cantidad": p["cantidad"]} for p in detalle]
        cur.execute(
            "UPDATE dbo.carrito_suspendido SET detalle=?,cliente=?,cotizacion=NULL WHERE id=?",
            json.dumps(partidas), cliente, str(referencia.id),
        )

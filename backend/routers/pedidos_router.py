"""Órdenes y comprobantes de proveedor. Sólo una recepción contabiliza una compra."""

import base64
import binascii
from decimal import Decimal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .. import db, operaciones
from ..auth import Administrador, Comprador
from ..fechas import get_cdmx_now_naive
from ..cfdi import MAX_BYTES, conceptos, leer_comprobante, partidas_caja
from ..utils import json_safe
from .cfdi_router import Archivo

router = APIRouter(prefix="/api/compras", tags=["compras"])


class Recepcion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pedido: int = Field(gt=0, le=9223372036854775807)
    revision: int = Field(gt=0, le=2147483647)


@router.get("/pedidos")
def pedidos(user: Comprador):
    with db.sql_cursor() as cur:
        filas = db.registros(cur, """
            SELECT o.id_pedido,o.id_proveedor,o.fecha,o.revision,o.estado,p.nombre proveedor,
                   e.nombre empleado,d.id_producto,f.nombre,d.unidad,d.solicitado,d.recibido,
                   d.costo*CASE WHEN d.unidad='granel' THEN 1000 ELSE 1 END costo
            FROM dbo.pedido_compra o JOIN dbo.proveedor p ON o.id_proveedor=p.id_proveedor
            JOIN dbo.empleado e ON e.id_empleado=o.id_empleado
            JOIN dbo.partida_pedido d ON d.id_pedido=o.id_pedido JOIN dbo.producto f ON f.id_producto=d.id_producto
            WHERE o.estado IN ('PENDIENTE','PARCIAL') OR o.id_pedido IN (
                SELECT TOP 100 id_pedido FROM dbo.pedido_compra ORDER BY id_pedido DESC
            ) ORDER BY o.id_pedido DESC,f.nombre
        """)
        ordenes = {}
        for fila in filas:
            orden = ordenes.setdefault(fila["id_pedido"], {
                k: fila[k] for k in ("id_pedido","id_proveedor","fecha","revision","estado","proveedor","empleado")
            })
            orden.setdefault("detalle", []).append({k: v for k, v in fila.items() if k not in orden})
    return json_safe(list(ordenes.values()))


@router.post("/pedidos/cancelar")
def cancelar_pendiente(datos: Recepcion, user: Administrador):
    with db.sql_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE dbo.pedido_compra SET estado='CANCELADO',cancelado_por=?,revision=revision+1 "
            "WHERE id_pedido=? AND revision=? AND estado IN ('PENDIENTE','PARCIAL')",
            user["id_empleado"], datos.pedido, datos.revision,
        )
        if cur.rowcount != 1:
            raise HTTPException(409, "La orden cambió. Actualiza la lista.")
    return {"ok": True}


def guardar_pedido(cur, operacion, proveedor, empleado, detalle):
    if len({d["id_producto"] for d in detalle}) != len(detalle):
        raise HTTPException(422, "Incluye una sola partida por producto en la orden.")
    if cur.execute("SELECT 1 FROM dbo.pedido_compra WITH (UPDLOCK,HOLDLOCK) WHERE operacion=?",
                   str(operacion)).fetchval():
        raise HTTPException(409, "La orden ya se guardó. Revisa las órdenes de compra.")
    pedido = cur.execute(
        "INSERT dbo.pedido_compra(operacion,id_proveedor,id_empleado,fecha) OUTPUT inserted.id_pedido "
        "VALUES (?,?,?,?)", str(operacion), proveedor, empleado, get_cdmx_now_naive(),
    ).fetchval()
    cur.executemany(
        "INSERT dbo.partida_pedido(id_pedido,id_producto,unidad,solicitado,costo) "
        "SELECT ?,id_producto,unidad_medida,?,? FROM dbo.producto WHERE id_producto=?",
        [(pedido, d["cantidad"], Decimal(str(d["costo"])), d["id_producto"]) for d in detalle],
    )
    return {"id_pedido": pedido}


def recibir(cur, datos: Recepcion, proveedor, cantidades):
    fila = cur.execute(
        "SELECT estado FROM dbo.pedido_compra WITH (UPDLOCK,HOLDLOCK) "
        "WHERE id_pedido=? AND id_proveedor=? AND revision=?", datos.pedido, proveedor, datos.revision,
    ).fetchval()
    if fila not in ("PENDIENTE", "PARCIAL"):
        raise HTTPException(409, "La orden cambió o el proveedor no coincide. Vuelve a abrirla.")
    for producto, cantidad in cantidades.items():
        cur.execute(
            "UPDATE d SET recibido=recibido+? FROM dbo.partida_pedido d JOIN dbo.producto p "
            "ON p.id_producto=d.id_producto WHERE d.id_pedido=? AND d.id_producto=? "
            "AND d.unidad=p.unidad_medida AND d.solicitado-d.recibido>=?",
            cantidad, datos.pedido, producto, cantidad,
        )
        if cur.rowcount != 1:
            raise HTTPException(409, f"El producto #{producto} o su cantidad no coincide con lo pendiente.")
    cur.execute(
        "UPDATE dbo.pedido_compra SET revision=revision+1,estado=CASE WHEN EXISTS "
        "(SELECT 1 FROM dbo.partida_pedido WHERE id_pedido=? AND recibido<solicitado) "
        "THEN 'PARCIAL' ELSE 'COMPLETO' END WHERE id_pedido=?", datos.pedido, datos.pedido,
    )


def _desglosar(xml):
    raiz, datos = leer_comprobante(xml)
    partidas = conceptos(raiz)
    if len(partidas) > 500 or any(p["importe"] <= 0 for p in partidas):
        raise HTTPException(422, "Se admiten hasta 500 conceptos con cantidad y costo positivos.")
    if sum(p["importe"] for p in partidas) != datos["total"]:
        raise HTTPException(422, "Las partidas con impuestos, redondeadas a centavos, no suman el total del XML.")
    return datos, partidas


def leer_partidas(xml):
    datos, partidas = _desglosar(xml)
    for p in partidas:
        precio = operaciones.precio_unitario(p["importe"] / p["unidades"])
        operaciones.validar_importe(p["unidades"], precio, p["importe"])
        p["precio"] = precio * (1000 if p["granel"] else 1)
    return json_safe({**datos, "partidas": partidas, "xml": base64.b64encode(xml).decode("ascii")})


@router.post("/factura-xml")
def factura_xml(archivo: Archivo, user: Comprador):
    return leer_partidas(archivo.file.read(MAX_BYTES + 1))


def comprobar_factura(cur, contenido, total, recibidas):
    try:
        xml = base64.b64decode(contenido, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(422, "Vuelve a cargar el XML.") from None
    datos, partidas = _desglosar(xml)
    if datos["total"] != total:
        raise HTTPException(422, f"El total debe coincidir con el XML ({datos['total']:.2f}). Revisa cantidades e impuestos.")
    if partidas_caja(partidas) != sorted(recibidas):
        raise HTTPException(422, "Las cantidades, unidades o importes recibidos no coinciden con las partidas del XML.")
    if cur.execute("SELECT 1 FROM dbo.factura_compra WITH (UPDLOCK,HOLDLOCK) WHERE folio=?",
                   datos["folio"]).fetchval():
        raise HTTPException(409, "Ya se registró una compra con este folio fiscal.")
    return datos["folio"], datos["emisor"], xml

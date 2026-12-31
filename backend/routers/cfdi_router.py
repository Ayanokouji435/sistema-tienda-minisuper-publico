"""Archivo local de CFDI de ingreso y vinculación de XML externos. Solo el dueño."""

import json
from decimal import Decimal
from typing import Annotated

import pyodbc
from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from .. import db
from ..auth import Administrador
from ..cfdi import (
    CFDI, MAX_BYTES, conceptos, importe_con_impuestos, leer_comprobante, numero_xml, partidas_caja,
)
from ..errors import es_error_duplicado
from ..formatos import is_granel_unit
from ..utils import centavos

router = APIRouter(prefix="/api/ventas/{venta}/cfdi", tags=["cfdi"])
Archivo = Annotated[UploadFile, File()]


def leer_xml(contenido: bytes):
    return leer_comprobante(contenido)[1]


def _venta(cur, venta, bloquear=False):
    lock = "WITH (UPDLOCK,HOLDLOCK)" if bloquear else ""
    fila = cur.execute(
        f"SELECT estado,total,metodo_pago,efectivo_mixto,fecha FROM dbo.venta {lock} WHERE id_venta=?", venta,
    ).fetchone()
    if not fila:
        raise HTTPException(404, "Venta no encontrada.")
    motivo = ""
    if fila.estado != "CERRADA" or fila.total <= 0 or cur.execute(
        "SELECT 1 FROM dbo.devolucion WHERE id_venta=?", venta,
    ).fetchval():
        motivo = "La venta tiene ajustes o ya no está cerrada. Revisa el comprobante con tu contador."
    elif cur.execute(
        "SELECT 1 FROM dbo.reembolso_proveedor WHERE id_venta=? AND estado='PENDIENTE'", venta,
    ).fetchval():
        motivo = "Hay un reembolso pendiente. Resuélvelo antes de vincular una factura."
    return fila, motivo


@router.get("")
def consultar(venta: int, _user: Administrador, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with db.sql_cursor() as cur:
        fila, aviso = _venta(cur, venta)
        historial = cur.execute(
            "SELECT id_cfdi,folio,emisor,receptor,registrado,motivo FROM dbo.cfdi_venta "
            "WHERE id_venta=? ORDER BY id_cfdi DESC", venta,
        ).fetchall()
    return dict(total=float(fila.total), metodo=fila.metodo_pago, efectivo_mixto=float(fila.efectivo_mixto),
                fecha=fila.fecha.isoformat(), aviso=aviso, historial=[
                    dict(id=h.id_cfdi, folio=str(h.folio).upper(), emisor=h.emisor, receptor=h.receptor,
                         registrado=h.registrado.isoformat()+"Z", motivo=h.motivo) for h in historial
                ])


def _revisar(cur, venta, datos, guardar=False, *, raiz=None):
    fila, aviso = _venta(cur, venta, guardar)
    if aviso:
        raise HTTPException(409, aviso)
    if fila.total != datos["total"]:
        raise HTTPException(409, "El total del XML no coincide con el importe de la venta.")
    if raiz is not None:
        cantidades = partidas_caja(conceptos(raiz))
        partidas = cur.execute(
            "SELECT p.unidad_medida,d.cantidad,d.total_linea FROM dbo.detalle_venta d "
            "JOIN dbo.producto p ON p.id_producto=d.id_producto WHERE d.id_venta=?", venta,
        ).fetchall()
        if cantidades != sorted((is_granel_unit(u), c, importe) for u, c, importe in partidas):
            raise HTTPException(409, "Las unidades, cantidades o importes por partida del XML no coinciden con la venta.")
    if cur.execute(
        "SELECT 1 FROM dbo.cfdi_venta WHERE retirado IS NULL AND (id_venta=? OR folio=?)",
        venta, datos["folio"],
    ).fetchval():
        raise HTTPException(409, "La venta o el folio fiscal ya tienen un vínculo. Actualiza el detalle.")
    return cur.execute("SELECT ISNULL(MAX(id_cfdi),0) FROM dbo.cfdi_venta WHERE id_venta=?", venta).fetchval()


@router.post("/revisar")
def revisar(venta: int, archivo: Archivo, _user: Administrador, response: Response):
    response.headers["Cache-Control"] = "no-store"
    raiz, datos = leer_comprobante(archivo.file.read(MAX_BYTES + 1))
    with db.sql_cursor() as cur:
        revision = _revisar(cur, venta, datos, raiz=raiz)
    return {**datos, "revision": revision, "total": float(datos["total"])}


def validar_timbrado(contenido, solicitud):
    raiz, datos = leer_comprobante(contenido)
    if (raiz.get("Serie") != solicitud["Serie"] or raiz.get("Folio") != solicitud["Folio"]
            or datos["receptor"] != solicitud["Receiver"]["Rfc"]):
        raise HTTPException(409, "El XML no corresponde al timbrado pendiente. Verifica serie, folio y receptor.")
    nodos = raiz.findall(CFDI + "Conceptos/" + CFDI + "Concepto")
    if (raiz.get("FormaPago") != solicitud["PaymentForm"] or raiz.get("MetodoPago") != solicitud["PaymentMethod"]
            or len(nodos) != len(solicitud["Items"])):
        raise HTTPException(409, "La forma de pago o las partidas del XML no coinciden con la solicitud.")
    for nodo, item in zip(nodos, solicitud["Items"]):
        traslados = nodo.findall(CFDI + "Impuestos/" + CFDI + "Traslados/" + CFDI + "Traslado")
        impuestos = item.get("Taxes", [])
        if (nodo.get("ClaveProdServ") != item["ProductCode"] or nodo.get("ClaveUnidad") != item["UnitCode"]
                or numero_xml(nodo.get("Cantidad", "")) != Decimal(str(item["Quantity"]))
                or centavos(numero_xml(nodo.get("Importe", ""))) != centavos(Decimal(str(item["Subtotal"])))
                or centavos(importe_con_impuestos(nodo)) != Decimal(str(item["Total"]))
                or numero_xml(nodo.get("Descuento", "0")) != 0 or len(traslados) != len(impuestos)
                or nodo.get("ObjetoImp") != item["TaxObject"]):
            raise HTTPException(409, "Los conceptos del XML no corresponden a las partidas enviadas.")
        for traslado, iva in zip(traslados, impuestos):
            if (traslado.get("Impuesto") != "002" or traslado.get("TipoFactor") != "Tasa"
                    or numero_xml(traslado.get("TasaOCuota", "")) != Decimal(str(iva["Rate"]))
                    or centavos(numero_xml(traslado.get("Importe", ""))) != centavos(Decimal(str(iva["Total"])))):
                raise HTTPException(409, "El IVA timbrado no coincide con el solicitado.")
    return datos


def registrar(cur, venta, datos, contenido, user):
    cur.execute(
        "INSERT dbo.cfdi_venta(id_venta,folio,emisor,receptor,total,comprobante,registrado_por) "
        "VALUES (?,?,?,?,?,?,?)", venta, datos["folio"], datos["emisor"], datos["receptor"],
        datos["total"], contenido, user["id_empleado"],
    )


@router.post("")
def vincular(venta: int, archivo: Archivo, user: Administrador,
             huella: Annotated[str, Form(pattern=r"^[a-f0-9]{64}$")],
             revision: Annotated[int, Form(ge=0)], confirmado: Annotated[bool, Form()]):
    contenido = archivo.file.read(MAX_BYTES + 1)
    raiz, datos = leer_comprobante(contenido)
    if not confirmado or datos["huella"] != huella:
        raise HTTPException(409, "Revisa el mismo XML y confirma su correspondencia con la venta.")
    try:
        with db.sql_cursor(commit=True) as cur:
            if _revisar(cur, venta, datos, True, raiz=raiz) != revision:
                raise HTTPException(409, "El historial cambió. Revisa el XML otra vez.")
            pendiente = cur.execute("SELECT solicitud FROM dbo.timbrado WHERE id_venta=? "
                                    "AND ambiente='PRODUCCION' AND comprobante IS NULL", venta).fetchval()
            if pendiente:
                validar_timbrado(contenido, json.loads(pendiente))
                cur.execute("UPDATE dbo.timbrado SET comprobante=? WHERE id_venta=? AND ambiente='PRODUCCION'",
                            contenido, venta)
            registrar(cur, venta, datos, contenido, user)
    except pyodbc.IntegrityError as exc:
        if es_error_duplicado(exc) or any(codigo in str(exc) for codigo in ("2601", "2627")):
            raise HTTPException(409, "El folio fiscal o la venta ya tienen un vínculo.") from None
        raise
    return {"ok": True}


class Retiro(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    motivo: str = Field(min_length=5, max_length=200)


@router.post("/{registro}/desvincular")
def desvincular(venta: int, registro: int, datos: Retiro, user: Administrador):
    with db.sql_cursor(commit=True) as cur:
        _venta(cur, venta, True)
        cur.execute(
            "UPDATE dbo.cfdi_venta SET retirado=SYSUTCDATETIME(),retirado_por=?,motivo=? "
            "WHERE id_cfdi=? AND id_venta=? AND retirado IS NULL",
            user["id_empleado"], datos.motivo, registro, venta,
        )
        if cur.rowcount != 1:
            raise HTTPException(409, "El vínculo ya cambió. Actualiza la venta.")
    return {"ok": True}


@router.get("/{registro}/xml")
def descargar(venta: int, registro: int, _user: Administrador):
    fila = db.fetchone("SELECT folio,comprobante FROM dbo.cfdi_venta WHERE id_cfdi=? AND id_venta=?",
                       (registro, venta))
    if not fila:
        raise HTTPException(404, "Comprobante no encontrado.")
    return Response(bytes(fila[1]), media_type="application/octet-stream", headers={
        "Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="CFDI-{fila[0]}.xml"',
    })

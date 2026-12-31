"""Emisión de una factura individual a partir de los importes cerrados en caja."""

import base64
from decimal import Decimal, ROUND_HALF_UP
import json
import re
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import Field

from .. import db, pasarelas
from ..cfdi import RFC
from ..fechas import get_cdmx_now_naive
from ..formatos import is_granel_unit
from ..auth import Administrador
from . import cfdi_router as cfdi
from .servicios_router import config
from .turnos_router import Datos

router = APIRouter(prefix="/api/ventas/{venta}/timbrado", tags=["cfdi"])


class Concepto(Datos):
    id: int
    clave: str = Field(pattern=r"^[0-9]{8}$")
    iva: Literal["16", "8", "0", "NO"]


class Factura(Datos):
    ambiente: Literal["PRUEBAS", "PRODUCCION"]
    rfc: str = Field(pattern=f"^{RFC.pattern}$")
    nombre: str = Field(min_length=2, max_length=254)
    regimen: str = Field(pattern=r"^[0-9]{3}$")
    cp: str = Field(pattern=r"^[0-9]{5}$")
    uso: str = Field(pattern=r"^[A-Z]{1,2}[0-9]{2}$")
    forma: Literal["01", "03", "04", "28"]
    conceptos: list[Concepto] = Field(min_length=1)
    confirmado: Literal[True]


def _partidas(cur, venta):
    return cur.execute(
        "SELECT d.id_detalle,p.nombre,p.unidad_medida,d.cantidad,d.total_linea FROM dbo.detalle_venta d "
        "JOIN dbo.producto p ON p.id_producto=d.id_producto WHERE d.id_venta=? ORDER BY d.id_detalle", venta,
    ).fetchall()


@router.get("")
def estado(venta: int, user: Administrador):
    with db.sql_cursor() as cur:
        cuenta = config(cur, "FACTURAMA")
        fila = cur.execute(
            "SELECT solicitud, DATALENGTH(comprobante) FROM dbo.timbrado WHERE id_venta=? AND ambiente=?",
            venta, cuenta["modo"],
        ).fetchone()
        return dict(**cuenta, finalizado=bool(fila and fila[1]),
                    pendiente=json.loads(fila[0])["Receiver"]["Rfc"] if fila and not fila[1] else None,
                    partidas=[dict(id=p.id_detalle, nombre=p.nombre, total=float(p.total_linea))
                              for p in _partidas(cur, venta)] if cuenta["modo"] != "APAGADO" else [])


def _concepto(p, entrada):
    granel = is_granel_unit(p.unidad_medida)
    cantidad = Decimal(p.cantidad) / (1000 if granel else 1)
    if p.id_detalle != entrada.id or p.total_linea <= 0 or cantidad <= 0:
        raise HTTPException(422, "Revisa los conceptos de la venta. Solo se admiten importes positivos.")
    tasa = Decimal(entrada.iva if entrada.iva != "NO" else 0) / 100
    base = (p.total_linea / (1 + tasa)).quantize(Decimal(".000001"), ROUND_HALF_UP)
    precio = (base / cantidad).quantize(Decimal(".000001"), ROUND_HALF_UP)
    item = dict(ProductCode=entrada.clave, Description=p.nombre, Unit="Kilogramo" if granel else "Pieza",
                UnitCode="KGM" if granel else "H87", UnitPrice=float(precio), Quantity=float(cantidad),
                Subtotal=float(base), Total=float(p.total_linea), TaxObject="01" if entrada.iva == "NO" else "02")
    if entrada.iva != "NO":
        item["Taxes"] = [dict(Name="IVA", Base=float(base), Rate=float(tasa),
                              Total=float(p.total_linea - base), IsRetention=False)]
    return item


def _preparar(cur, venta, fila, cuenta, datos):
    formas = {"EFECTIVO": ["01"], "TRANSFERENCIA": ["03"], "TARJETA": ["04", "28"]}
    if fila.efectivo_mixto or datos.forma not in formas.get(fila.metodo_pago, []):
        raise HTTPException(422, "Elige la forma de pago del ticket. Para crédito o pagos mixtos usa el XML externo.")
    partidas = _partidas(cur, venta)
    if len(partidas) != len(datos.conceptos) or sum(p.total_linea for p in partidas) != fila.total:
        raise HTTPException(409, "Revisa las partidas y el total del ticket antes de facturar.")
    return dict(NameId="1", Currency="MXN", Serie=cuenta["serie"], Folio=str(venta), CfdiType="I",
                PaymentForm=datos.forma, PaymentMethod="PUE", ExpeditionPlace=cuenta["cp"],
                Date=get_cdmx_now_naive().isoformat(timespec="seconds"), Exportation="01",
                Receiver=dict(Rfc=datos.rfc, Name=datos.nombre, FiscalRegime=datos.regimen,
                              TaxZipCode=datos.cp, CfdiUse=datos.uso),
                Items=[_concepto(p, ent) for p, ent in zip(partidas, datos.conceptos)])


def _solicitar(venta, ambiente, acceso, solicitud, *, inicial):
    # La solicitud ya está confirmada en disco. Serializar sólo el envío de este folio
    # entre cajas y conservar Folio y Date si se pierde la respuesta.
    rechazo = None
    with db.sql_cursor(commit=True) as cur:
        intento = cur.execute(
            "SELECT solicitud,externo,DATALENGTH(comprobante) FROM dbo.timbrado WITH (UPDLOCK,HOLDLOCK) "
            "WHERE id_venta=? AND ambiente=?", venta, ambiente,
        ).fetchone()
        if not intento or intento[2] or json.loads(intento[0]) != solicitud:
            raise HTTPException(409, "El intento cambió. Actualiza la venta.")
        if intento.externo:
            return intento.externo
        try:
            respuesta = pasarelas._api(ambiente, acceso, "/3/cfdis", solicitud)
        except pasarelas.SolicitudRechazada as exc:
            if not inicial:
                raise
            cur.execute("DELETE dbo.timbrado WHERE id_venta=? AND ambiente=?", venta, ambiente)
            rechazo = exc
        else:
            externo = respuesta.get("Id") if isinstance(respuesta, dict) else None
            if not isinstance(externo, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", externo):
                raise HTTPException(502, "Falta el ID de Facturama. Consulta la operación antes de continuar.")
            cur.execute("UPDATE dbo.timbrado SET externo=? WHERE id_venta=? AND ambiente=?", externo, venta, ambiente)
            return externo
    raise rechazo


@router.post("/{ambiente}")
def emitir(venta: int, ambiente: Literal["PRUEBAS", "PRODUCCION"], user: Administrador, datos: Factura | None = None):
    with db.sql_cursor(commit=True) as cur:
        cuenta = config(cur, "FACTURAMA", bloquear=True)
        if cuenta["modo"] != ambiente or (datos and datos.ambiente != ambiente):
            raise HTTPException(409, "El ambiente cambió. Actualiza el detalle.")
        acceso = pasarelas.acceso(cur, ambiente)
        fila, aviso = cfdi._venta(cur, venta, True)
        if aviso or cur.execute("SELECT 1 FROM dbo.cfdi_venta WHERE id_venta=? AND retirado IS NULL", venta).fetchval():
            raise HTTPException(409, aviso or "La venta ya cuenta con una factura.")
        previo = cur.execute(
            "SELECT solicitud,externo,DATALENGTH(comprobante) FROM dbo.timbrado WHERE id_venta=? AND ambiente=?",
            venta, ambiente,
        ).fetchone()
        if previo:
            if datos or previo[2]:
                raise HTTPException(409, "Existe un intento anterior. Actualiza el detalle.")
            solicitud, externo = json.loads(previo[0]), previo[1]
        else:
            if not datos:
                raise HTTPException(409, "Faltan los datos de facturación.")
            solicitud, externo = _preparar(cur, venta, fila, cuenta, datos), None
            cur.execute("INSERT dbo.timbrado(id_venta,ambiente,solicitud,iniciado_por) VALUES (?,?,?,?)",
                        venta, ambiente, json.dumps(solicitud), user["id_empleado"])
    if not externo:
        externo = _solicitar(venta, ambiente, acceso, solicitud, inicial=not previo)
    archivo = pasarelas._api(ambiente, acceso, "/cfdi/xml/issued/" + externo)
    try:
        contenido = base64.b64decode(archivo["Content"], validate=True)
    except (KeyError, ValueError, TypeError):
        raise HTTPException(502, "No llegó el XML. Retoma el intento para descargarlo.") from None
    fiscal = cfdi.validar_timbrado(contenido, solicitud)
    if fiscal["total"] != fila.total:
        raise HTTPException(409, "El total del XML no corresponde al ticket. Consulta al proveedor.")
    with db.sql_cursor(commit=True) as cur:
        if ambiente == "PRODUCCION":
            cfdi._revisar(cur, venta, fiscal, True)
            cfdi.registrar(cur, venta, fiscal, contenido, user)
        cur.execute("UPDATE dbo.timbrado SET comprobante=? WHERE id_venta=? AND ambiente=? "
                    "AND externo=? AND comprobante IS NULL", contenido, venta, ambiente, externo)
        if cur.rowcount != 1:
            raise HTTPException(409, "Actualiza la venta para consultar el resultado.")
    return {"folio": fiscal["folio"]}


@router.get("/prueba")
def prueba(venta: int, user: Administrador):
    fila = db.fetchone("SELECT comprobante FROM dbo.timbrado WHERE id_venta=? AND ambiente='PRUEBAS'", (venta,))
    if not fila or not fila[0]:
        raise HTTPException(404, "No hay comprobante de prueba.")
    return Response(bytes(fila[0]), media_type="application/octet-stream", headers={"Cache-Control": "no-store"})

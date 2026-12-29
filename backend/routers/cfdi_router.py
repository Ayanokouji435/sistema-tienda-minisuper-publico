"""Archivo local de CFDI de ingreso emitidos fuera de la caja. Solo el dueño."""

import re
from decimal import Decimal
from hashlib import sha256
from typing import Annotated
from uuid import UUID
from xml.etree.ElementTree import ParseError

import pyodbc
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from .. import db
from ..auth import Administrador
from ..errors import es_error_duplicado

router = APIRouter(prefix="/api/ventas/{venta}/cfdi", tags=["cfdi"])
CFDI = "{http://www.sat.gob.mx/cfd/4}"
TIMBRE = "{http://www.sat.gob.mx/TimbreFiscalDigital}TimbreFiscalDigital"
RFC = re.compile(r"[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{3}")
MAX_BYTES = 2_000_000
Archivo = Annotated[UploadFile, File()]


def _unico(padre, etiqueta):
    nodos = padre.findall(etiqueta)
    if len(nodos) != 1:
        raise HTTPException(422, "Faltan datos del comprobante o hay secciones duplicadas.")
    return nodos[0]


def leer_xml(contenido: bytes):
    """Controles locales de coherencia. La verificación fiscal corresponde al SAT."""
    if len(contenido) > MAX_BYTES:
        raise HTTPException(413, "El XML supera 2 MB.")
    try:
        raiz = fromstring(contenido, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ParseError, DefusedXmlException, ValueError, LookupError, OverflowError):
        raise HTTPException(422, "No se pudo leer el XML. Selecciona el archivo original del CFDI.") from None
    if (raiz.tag != CFDI + "Comprobante" or raiz.get("Version") != "4.0"
            or raiz.get("TipoDeComprobante") != "I" or raiz.get("Moneda") != "MXN"
            or raiz.find(CFDI + "InformacionGlobal") is not None):
        raise HTTPException(422, "Selecciona un CFDI 4.0 de ingreso en MXN para una sola venta.")
    importe = raiz.get("Total", "")
    if not re.fullmatch(r"[0-9]{1,10}(?:\.[0-9]{1,2})?", importe) or Decimal(importe) <= 0:
        raise HTTPException(422, "Revisa el total del CFDI.")
    emisor = _unico(raiz, CFDI + "Emisor")
    receptor = _unico(raiz, CFDI + "Receptor")
    for persona in (emisor, receptor):
        if not RFC.fullmatch(persona.get("Rfc", "")) or not persona.get("Nombre", "").strip():
            raise HTTPException(422, "Revisa el RFC y el nombre del emisor y del receptor.")
    if _unico(raiz, CFDI + "Conceptos").find(CFDI + "Concepto") is None:
        raise HTTPException(422, "El XML no contiene conceptos.")
    timbre = _unico(_unico(raiz, CFDI + "Complemento"), TIMBRE)
    folio = timbre.get("UUID", "")
    if (not re.fullmatch(r"[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}", folio)
            or not UUID(folio).int or timbre.get("Version") != "1.1"
            or not timbre.get("SelloSAT", "").strip() or not raiz.get("Sello", "").strip()
            or timbre.get("SelloCFD") != raiz.get("Sello")
            or not timbre.get("FechaTimbrado", "").strip()):
        raise HTTPException(422, "El timbre está incompleto o no coincide con el comprobante.")
    return dict(folio=folio.upper(), emisor=emisor.get("Rfc"), receptor=receptor.get("Rfc"),
                nombre_emisor=emisor.get("Nombre"), nombre_receptor=receptor.get("Nombre"),
                fecha=timbre.get("FechaTimbrado"), total=Decimal(importe), huella=sha256(contenido).hexdigest())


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


def _revisar(cur, venta, datos, guardar=False):
    fila, aviso = _venta(cur, venta, guardar)
    if aviso:
        raise HTTPException(409, aviso)
    if fila.total != datos["total"]:
        raise HTTPException(409, "El total del XML no coincide con el importe de la venta.")
    if cur.execute(
        "SELECT 1 FROM dbo.cfdi_venta WHERE retirado IS NULL AND (id_venta=? OR folio=?)",
        venta, datos["folio"],
    ).fetchval():
        raise HTTPException(409, "La venta o el folio fiscal ya tienen un vínculo. Actualiza el detalle.")
    return cur.execute("SELECT ISNULL(MAX(id_cfdi),0) FROM dbo.cfdi_venta WHERE id_venta=?", venta).fetchval()


@router.post("/revisar")
def revisar(venta: int, archivo: Archivo, _user: Administrador, response: Response):
    response.headers["Cache-Control"] = "no-store"
    datos = leer_xml(archivo.file.read(MAX_BYTES + 1))
    with db.sql_cursor() as cur:
        revision = _revisar(cur, venta, datos)
    return {**datos, "revision": revision, "total": float(datos["total"])}


@router.post("")
def vincular(venta: int, archivo: Archivo, user: Administrador,
             huella: Annotated[str, Form(pattern=r"^[a-f0-9]{64}$")],
             revision: Annotated[int, Form(ge=0)], confirmado: Annotated[bool, Form()]):
    contenido = archivo.file.read(MAX_BYTES + 1)
    datos = leer_xml(contenido)
    if not confirmado or datos["huella"] != huella:
        raise HTTPException(409, "Revisa el mismo XML y confirma su correspondencia con la venta.")
    try:
        with db.sql_cursor(commit=True) as cur:
            if _revisar(cur, venta, datos, True) != revision:
                raise HTTPException(409, "El historial cambió. Revisa el XML otra vez.")
            cur.execute(
                "INSERT dbo.cfdi_venta(id_venta,folio,emisor,receptor,total,comprobante,registrado_por) "
                "VALUES (?,?,?,?,?,?,?)", venta, datos["folio"], datos["emisor"], datos["receptor"],
                datos["total"], contenido, user["id_empleado"],
            )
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

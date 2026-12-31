"""Servicios de mostrador. El envío se registra antes de contactar al proveedor."""

import base64
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field, SecretStr

from .. import ajustes, db, pasarelas, sql_comun, turnos
from ..auth import Administrador, Cajero
from ..fechas import get_cdmx_now_naive
from ..utils import json_safe
from .turnos_router import Datos, Dinero

router = APIRouter(prefix="/api/servicios", tags=["servicios"])
RUTA = "/api0001/customer/"


class Cuenta(Datos):
    canal: Literal["ALISTAE", "FACTURAMA"]
    modo: Literal["APAGADO", "PRUEBAS", "PRODUCCION"]
    usuario: str = Field(default="", max_length=100, pattern=r"^[^:\s]*$")
    secreto: SecretStr = Field(default=SecretStr(""), exclude=True)
    prefijo: str = Field(default="", pattern=r"^[A-Za-z0-9]{0,14}$")
    cp: str = Field(default="", pattern=r"^([0-9]{5})?$")
    serie: str = Field(default="", pattern=r"^[A-Z]{0,10}$")


def config(cur, canal, *, bloquear=False):
    lock = "WITH (UPDLOCK,HOLDLOCK)" if bloquear else ""
    valor = cur.execute(f"SELECT valor FROM dbo.app_config {lock} WHERE clave=?", "servicios." + canal).fetchval()
    return json.loads(valor) if valor else {"modo": "APAGADO"}


@router.put("/cuenta")
def configurar(datos: Cuenta, user: Administrador):
    alistae = datos.canal == "ALISTAE"
    publicar = {"modo": datos.modo}
    secreto = datos.secreto.get_secret_value()
    with db.sql_cursor(commit=True) as cur:
        config(cur, datos.canal, bloquear=True)
        if cur.execute("SELECT 1 FROM dbo.servicio_caja WHERE estado='PENDIENTE'" if alistae else
                       "SELECT 1 FROM dbo.timbrado WHERE ambiente='PRODUCCION' AND comprobante IS NULL").fetchval():
            raise HTTPException(409, "Resuelve las operaciones pendientes del proveedor antes de cambiar la cuenta.")
        if datos.modo != "APAGADO":
            if not datos.usuario or not secreto or len(secreto.encode()) > 400:
                raise HTTPException(422, "Completa el usuario y la clave del proveedor.")
            if alistae:
                if (datos.modo != "PRODUCCION" or not datos.prefijo or len(datos.usuario) > 20
                        or not re.fullmatch("[0-9a-fA-F]{32}", secreto)):
                    raise HTTPException(422, "Verifica el usuario, SharedKey y clave MD5 de Alistae.")
                acceso = json.dumps(dict(user=datos.usuario, password=secreto, prefijo=datos.prefijo))
            else:
                if not datos.cp or not datos.serie:
                    raise HTTPException(422, "Faltan el código postal y la serie exclusiva de esta tienda.")
                publicar.update(cp=datos.cp, serie=datos.serie)
                acceso = "Basic " + base64.b64encode(f"{datos.usuario}:{secreto}".encode()).decode()
                anterior = "PRUEBAS" if datos.modo == "PRODUCCION" else "PRODUCCION"
                cur.execute("DELETE dbo.app_config WHERE clave=?", "cobros.acceso." + anterior)
            pasarelas.guardar_secreto(cur, "ALISTAE" if alistae else datos.modo, acceso)
        else:
            for clave in (["ALISTAE"] if alistae else ["PRODUCCION", "PRUEBAS"]):
                cur.execute("DELETE dbo.app_config WHERE clave=?", "cobros.acceso." + clave)
        ajustes.guardar_ajuste(cur, "servicios." + datos.canal, json.dumps(publicar))
    return publicar


@router.get("")
def historial(user: Cajero):
    with db.sql_cursor() as cur:
        filas = db.registros(cur, """
            SELECT TOP 100 s.operacion,s.fecha,s.folio,s.concepto,s.referencia,s.importe,s.estado,s.autorizacion
            FROM dbo.servicio_caja s JOIN dbo.turno_caja t ON s.id_turno=t.id_turno
            WHERE ?=1 OR t.id_empleado=?
            ORDER BY CASE WHEN s.estado='PENDIENTE' THEN 0 ELSE 1 END,s.fecha DESC
        """, int(user["rol"] == "DUENO"), user["id_empleado"])
        for fila in filas:
            fila["operacion"] = str(fila["operacion"])
        return dict(filas=json_safe(filas), servicios=config(cur, "ALISTAE")["modo"],
                    facturas=config(cur, "FACTURAMA"))


def _cuenta(cur):
    if config(cur, "ALISTAE", bloquear=True)["modo"] != "PRODUCCION":
        raise HTTPException(409, "El dueño debe activar Alistae en Servicios.")
    return json.loads(pasarelas.acceso(cur, "ALISTAE"))


def _decimal(valor):
    try:
        numero = Decimal(str(valor))
        if numero.is_finite() and 0 <= numero < 10**8 and numero == numero.quantize(Decimal(".01")):
            return numero
    except InvalidOperation:
        pass
    return None


def _productos():
    productos = pasarelas._api("ALISTAE", "", RUTA + "getProducts")
    if not isinstance(productos, list):
        raise HTTPException(502, "No se pudo leer el catálogo de Alistae.")
    for p in productos:
        if not isinstance(p, dict):
            continue
        importe = _decimal(p.get("amount"))
        sku = str(p.get("sku", ""))
        if importe is not None and re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", sku):
            nombre = f"{p.get('branch', '')} · {p.get('description', '')}"
            yield dict(sku=sku, nombre=nombre[:160], importe=importe)


@router.get("/catalogo")
def catalogo(user: Cajero):
    with db.sql_cursor() as cur:
        _cuenta(cur)
    return json_safe(list(_productos()))


class Servicio(Datos):
    operacion: UUID
    sku: str = Field(min_length=1, max_length=20)
    referencia: str = Field(pattern=r"^[A-Za-z0-9-]{1,20}$")
    importe: Dinero = Field(gt=0, lt=10**8)


def _resolver(operacion, user, respuesta, manual=None):
    with db.sql_cursor(commit=True) as cur:
        fila = cur.execute(
            "SELECT * FROM dbo.servicio_caja WITH (UPDLOCK,HOLDLOCK) WHERE operacion=?", str(operacion)
        ).fetchone()
        if not fila:
            raise HTTPException(404, "Operación inexistente.")
        if fila.estado != "PENDIENTE":
            return {"estado": fila.estado}
        autorizacion = None
        if manual:
            estado, autorizacion = manual
        elif not isinstance(respuesta, dict) or respuesta.get("id") != fila.folio:
            return {"estado": "PENDIENTE"}
        elif respuesta.get("code") == "00":
            if (respuesta.get("product") != fila.sku or respuesta.get("reference") != fila.referencia
                    or _decimal(respuesta.get("amount")) != fila.importe or not respuesta.get("transaction")
                    or not respuesta.get("auth")):
                return {"estado": "PENDIENTE"}
            estado, autorizacion = "APROBADO", str(respuesta["auth"])[:100]
        elif respuesta.get("code") in ("20", "21"):
            estado = "RECHAZADO"
        else:
            return {"estado": "PENDIENTE"}
        if estado == "APROBADO":
            empleado = cur.execute("SELECT id_empleado FROM dbo.turno_caja WHERE id_turno=? AND cierre IS NULL",
                                   fila.id_turno).fetchval()
            if not empleado:
                raise HTTPException(409, "Revisa el turno original con el dueño.")
            cur.execute(sql_comun.INSERTAR_MOVIMIENTO_CAJA, fila.id_turno, get_cdmx_now_naive(), empleado,
                        "ENTRADA", fila.importe, "Servicio Alistae " + fila.folio, str(operacion))
        cur.execute("UPDATE dbo.servicio_caja SET estado=?,autorizacion=?,resuelto_por=? WHERE operacion=?",
                    estado, autorizacion, user["id_empleado"] if manual else None, str(operacion))
        return {"estado": estado}


def _consultar(operacion, user, cuenta):
    try:
        resultado = pasarelas._api("ALISTAE", "", RUTA + "query", cuenta)
    except HTTPException:
        resultado = None
    return _resolver(operacion, user, resultado)


@router.post("")
def enviar(datos: Servicio, user: Cajero):
    with db.sql_cursor() as cur:
        _cuenta(cur)
    producto = next((p for p in _productos() if p["sku"] == datos.sku), None)
    if not producto or producto["importe"] not in (0, datos.importe):
        raise HTTPException(409, "Actualiza el catálogo y revisa el importe.")
    with db.sql_cursor(commit=True) as cur:
        cuenta = _cuenta(cur)
        turno = turnos.turno_venta(cur, user["id_empleado"])
        if not turno:
            raise HTTPException(409, "Abre tu turno antes de cobrar servicios.")
        if cur.execute(
            "SELECT 1 FROM dbo.servicio_caja WHERE operacion=? OR (sku=? AND referencia=? AND "
            "(estado='PENDIENTE' OR (estado='APROBADO' AND fecha>DATEADD(minute,-2,?))))",
            str(datos.operacion), datos.sku, datos.referencia, get_cdmx_now_naive(),
        ).fetchval():
            raise HTTPException(409, "Revisa la operación reciente en el historial. No se volvió a enviar.")
        cuenta["id"] = cuenta.pop("prefijo") + uuid4().hex[:16].upper()
        cur.execute(
            "INSERT dbo.servicio_caja(operacion,folio,id_turno,fecha,sku,concepto,referencia,importe) "
            "VALUES (?,?,?,?,?,?,?,?)", str(datos.operacion), cuenta["id"], turno, get_cdmx_now_naive(),
            datos.sku, producto["nombre"], datos.referencia, datos.importe,
        )
    try:
        resultado = pasarelas._api("ALISTAE", "", RUTA + "doTransaction", {
            **cuenta, "sku": datos.sku, "reference": datos.referencia,
            "amount": "0.0" if producto["importe"] else str(datos.importe),
        })
    except HTTPException:
        return _consultar(datos.operacion, user, cuenta)
    return _resolver(datos.operacion, user, resultado)


@router.post("/{operacion}/consultar")
def consultar(operacion: UUID, user: Cajero):
    with db.sql_cursor() as cur:
        cuenta = _cuenta(cur)
        folio = cur.execute(
            "SELECT s.folio FROM dbo.servicio_caja s JOIN dbo.turno_caja t ON s.id_turno=t.id_turno "
            "WHERE s.operacion=? AND s.estado='PENDIENTE' AND (?=1 OR t.id_empleado=?)",
            str(operacion), int(user["rol"] == "DUENO"), user["id_empleado"],
        ).fetchval()
        if not folio:
            raise HTTPException(409, "Actualiza el historial de servicios.")
    cuenta.pop("prefijo")
    return _consultar(operacion, user, dict(cuenta, id=folio))


class Conciliacion(Datos):
    estado: Literal["APROBADO", "RECHAZADO"]
    comprobante: str = Field(min_length=5, max_length=100)


@router.post("/{operacion}/conciliar")
def conciliar(operacion: UUID, datos: Conciliacion, user: Administrador):
    if not db.fetchone("SELECT 1 FROM dbo.servicio_caja WHERE operacion=? AND fecha<DATEADD(minute,-3,?)",
                       (str(operacion), get_cdmx_now_naive())):
        raise HTTPException(409, "Espera tres minutos y consulta el estado antes de conciliar.")
    return _resolver(operacion, user, None, (datos.estado, datos.comprobante))

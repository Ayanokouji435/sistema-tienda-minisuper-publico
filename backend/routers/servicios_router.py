"""Servicios de mostrador. El envío se registra antes de contactar al proveedor."""

import base64
from decimal import Decimal, InvalidOperation
import json
import re
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import Field, SecretStr

from .. import ajustes, db, pasarelas, servidor, sql_comun, turnos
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
    comision: Dinero = Decimal(0)
    celulares: str = Field(default="", max_length=1200, pattern=r"^[a-zA-Z0-9_., -]*$")
    url: str = Field(default="", max_length=300)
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
            if (not datos.usuario and not (alistae and datos.url)) or not secreto or len(secreto.encode()) > 400:
                raise HTTPException(422, "Completa el usuario y la clave del proveedor.")
            if alistae and datos.url:
                servidor.validar(datos.url, secreto)
                if datos.modo != "PRODUCCION":
                    raise HTTPException(422, "Usa producción con el servidor de recargas.")
                publicar.update(url=datos.url)
                acceso = json.dumps(dict(url=datos.url, token=secreto, prefijo=datos.prefijo))
            elif alistae:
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
        if alistae:
            if datos.modo != "APAGADO":
                if datos.comision > 9999:
                    raise HTTPException(422, "Revisa la comisión por recarga.")
                codigos = [c.strip() for c in datos.celulares.split(",") if c.strip()]
                if any(not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", c) for c in codigos):
                    raise HTTPException(422, "Usa códigos de producto separados por coma.")
                if not datos.url and datos.comision and not codigos:
                    raise HTTPException(422, "Indica los códigos de tiempo aire a los que se aplica la comisión.")
                publicar.update(comision=str(datos.comision), celulares=",".join(codigos))
            publicar["revision"] = uuid4().hex
        ajustes.guardar_ajuste(cur, "servicios." + datos.canal, json.dumps(publicar))
    return publicar


@router.get("")
def historial(user: Cajero):
    with db.sql_cursor() as cur:
        filas = db.registros(cur, """
            SELECT TOP 100 s.operacion,s.fecha,s.folio,s.concepto,s.referencia,s.importe,s.celular,s.comision,s.estado,s.autorizacion
            FROM dbo.servicio_caja s JOIN dbo.turno_caja t ON s.id_turno=t.id_turno
            WHERE ?=1 OR t.id_empleado=?
            ORDER BY CASE WHEN s.estado='PENDIENTE' THEN 0 ELSE 1 END,s.fecha DESC
        """, int(user["rol"] == "DUENO"), user["id_empleado"])
        for fila in filas:
            fila["operacion"] = str(fila["operacion"])
        recargas = config(cur, "ALISTAE")
        return dict(filas=json_safe(filas), servicios=recargas["modo"],
                    comision=float(recargas.get("comision", 0)), celulares=recargas.get("celulares", ""),
                    revision=recargas.get("revision", ""), personalizado=bool(recargas.get("url")),
                    url=recargas.get("url", "") if user["rol"] == "DUENO" else "",
                    facturas=config(cur, "FACTURAMA"))


def _cuenta(cur, revision=None):
    actual = config(cur, "ALISTAE", bloquear=True)
    if revision is not None and actual.get("revision", "") != revision:
        raise HTTPException(409, "Cambió el proveedor. Actualiza el historial y carga el catálogo.")
    if actual["modo"] != "PRODUCCION":
        raise HTTPException(409, "El dueño debe activar las recargas en Servicios.")
    return json.loads(pasarelas.acceso(cur, "ALISTAE"))


def _decimal(valor):
    try:
        numero = Decimal(str(valor))
        if numero.is_finite() and 0 <= numero < 10**8 and numero == numero.quantize(Decimal(".01")):
            return numero
    except InvalidOperation:
        pass
    return None


def _productos(cuenta):
    productos = (servidor.solicitar(cuenta, "/getProducts") if "url" in cuenta else
                 pasarelas._api("ALISTAE", "", RUTA + "getProducts"))
    if not isinstance(productos, list):
        raise HTTPException(502, "No se pudo leer el catálogo del proveedor.")
    vistos = set()
    for p in productos:
        if not isinstance(p, dict):
            continue
        importe = _decimal(p.get("amount"))
        sku = str(p.get("sku", ""))
        if importe is not None and re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", sku):
            if sku in vistos:
                raise HTTPException(502, "El proveedor devolvió códigos duplicados. Revisa el catálogo.")
            vistos.add(sku)
            nombre = f"{p.get('branch', '')} · {p.get('description', '')}"
            yield dict(sku=sku, nombre=nombre[:160], importe=importe)


@router.get("/catalogo")
def catalogo(user: Cajero):
    with db.sql_cursor() as cur:
        cuenta = _cuenta(cur)
    return json_safe(list(_productos(cuenta)))


class Servicio(Datos):
    operacion: UUID
    revision: str | None = Field(default=None, max_length=32)
    sku: str = Field(min_length=1, max_length=20)
    referencia: str = Field(pattern=r"^[A-Za-z0-9-]{1,20}$")
    importe: Dinero = Field(gt=0, lt=10**8)
    comision: Dinero = Decimal(0)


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
                        "ENTRADA", fila.importe + fila.comision,
                        ("Recarga celular " if fila.celular else "Servicio ") + fila.folio, str(operacion))
        cur.execute("UPDATE dbo.servicio_caja SET estado=?,autorizacion=?,resuelto_por=? WHERE operacion=?",
                    estado, autorizacion, user["id_empleado"] if manual else None, str(operacion))
        return {"estado": estado}


def _consultar(operacion, user, cuenta):
    try:
        resultado = (servidor.solicitar(cuenta, "/query", {"id": cuenta["id"]}) if "url" in cuenta else
                     pasarelas._api("ALISTAE", "", RUTA + "query", cuenta))
    except HTTPException:
        resultado = None
    return _resolver(operacion, user, resultado)


@router.post("")
def enviar(datos: Servicio, user: Cajero):
    with db.sql_cursor() as cur:
        inicial = _cuenta(cur, datos.revision)
        if "url" in inicial and not datos.revision:
            raise HTTPException(409, "Vuelve a cargar el catálogo del servidor.")
    producto = {p["sku"]: p for p in _productos(inicial)}.get(datos.sku)
    if not producto or producto["importe"] not in (0, datos.importe):
        raise HTTPException(409, "Actualiza el catálogo y revisa el importe.")
    with db.sql_cursor(commit=True) as cur:
        cuenta = _cuenta(cur, datos.revision)
        if cuenta != inicial:
            raise HTTPException(409, "El proveedor cambió durante el cobro.")
        opciones = config(cur, "ALISTAE")
        celular = "url" in cuenta or datos.sku in opciones.get("celulares", "").split(",")
        comision = Decimal(opciones.get("comision", 0)) if celular else Decimal(0)
        if celular and not re.fullmatch("[0-9]{10}", datos.referencia):
            raise HTTPException(422, "El número de celular debe tener diez dígitos.")
        if datos.comision != comision or (celular and not datos.revision):
            raise HTTPException(409, "Actualiza el catálogo y confirma de nuevo la comisión.")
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
            "INSERT dbo.servicio_caja(operacion,folio,id_turno,fecha,sku,concepto,referencia,importe,celular,comision) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)", str(datos.operacion), cuenta["id"], turno, get_cdmx_now_naive(),
            datos.sku, producto["nombre"], datos.referencia, datos.importe, celular, comision,
        )
    try:
        solicitud = dict(id=cuenta["id"], sku=datos.sku, reference=datos.referencia)
        if "url" in cuenta:
            solicitud["amount"] = format(datos.importe, ".2f")
            resultado = servidor.solicitar(cuenta, "/doTransaction", solicitud, clave=cuenta["id"])
        else:
            solicitud["amount"] = "0.0" if producto["importe"] else str(datos.importe)
            resultado = pasarelas._api("ALISTAE", "", RUTA + "doTransaction", {**cuenta, **solicitud})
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

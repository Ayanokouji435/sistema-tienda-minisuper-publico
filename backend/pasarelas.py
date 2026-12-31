"""Checkouts alojados. La caja nunca recibe datos de tarjeta ni acepta retornos del navegador."""

import base64
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.client import HTTPException as ErrorHTTP, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from .ajustes import guardar_ajuste
from .utils import numero_finito
from backend import sql_comun

MP = "MERCADO_PAGO"
CLIP = "CLIP"
HOSTS = {
    MP: "api.mercadopago.com", CLIP: "api.payclip.com", "ALISTAE": "api.alistae.com",
    "PRUEBAS": "apisandbox.facturama.mx", "PRODUCCION": "api.facturama.mx",
}
TIPOS = {
    "TARJETA": {"credit_card", "debit_card", "prepaid_card"},
    "TRANSFERENCIA": {"bank_transfer"},
}


@dataclass(frozen=True)
class Solicitud:
    identificador: str
    enlace: str
    comercio: str = ""


def _cifrado(crear=False):
    from .auth import _restringir_acl

    ruta = Path(os.getenv("APPDATA") or Path.home() / ".config") / "MiniSuper" / "cobros.key"
    if crear and not ruta.exists():
        ruta.parent.mkdir(parents=True, exist_ok=True)
        try:
            with ruta.open("xb") as f:
                _restringir_acl(ruta)
                f.write(Fernet.generate_key())
        except FileExistsError:
            pass
    return Fernet(ruta.read_bytes())


def guardar_acceso(cur, proveedor, clave, secreto=""):
    if not clave and not secreto:
        acceso(cur, proveedor)
        return
    if not re.fullmatch(r"[!-~]{6,500}", clave) or (
        proveedor == CLIP and (":" in clave or not re.fullmatch(r"[!-~]{6,500}", secreto))
    ):
        raise HTTPException(422, "Completa las credenciales del proveedor sin espacios.")
    if proveedor == MP and clave.upper().startswith("TEST-"):
        raise HTTPException(422, "Usa las credenciales de producción para la caja.")
    cabecera = ("Basic " + base64.b64encode(f"{clave}:{secreto}".encode()).decode()
                if proveedor == CLIP else "Bearer " + clave)
    guardar_secreto(cur, proveedor, cabecera)


def guardar_secreto(cur, proveedor, cabecera):
    valor = _cifrado(crear=True).encrypt(f"{proveedor}|{cabecera}".encode()).decode()
    guardar_ajuste(cur, "cobros.acceso." + proveedor, valor)


def acceso(cur, proveedor):
    cur.execute(sql_comun.LEER_AJUSTE, ("cobros.acceso." + proveedor,))
    fila = cur.fetchone()
    if not fila:
        raise HTTPException(422, "El dueño debe configurar las credenciales de " + proveedor.replace("_", " ").title() + ".")
    try:
        canal, valor = _cifrado().decrypt(fila[0].encode()).decode().split("|", 1)
        if canal == proveedor:
            return valor
    except (OSError, InvalidToken, ValueError):
        pass
    raise HTTPException(409, "Vuelve a guardar las credenciales en este equipo y perfil de Windows.")


class SolicitudRechazada(HTTPException):
    """La pasarela rechazó explícitamente la solicitud antes de procesarla."""


def _api(proveedor, autorizacion, ruta, datos=None, *, operacion=None):
    # Destinos fijos, verificación TLS del sistema y sin redirecciones ni reenvíos de POST.
    conexion = HTTPSConnection(HOSTS[proveedor], timeout=8 if proveedor in (MP, CLIP) else 60)
    try:
        cabeceras = {"Content-Type": "application/json", "Accept": "application/json"}
        if autorizacion:
            cabeceras["Authorization"] = autorizacion
        if operacion:
            cabeceras["X-Idempotency-Key" if proveedor == MP else "Idempotency-Key"] = str(operacion)
        conexion.request(
            "GET" if datos is None else "POST", ruta,
            body=None if datos is None else json.dumps(datos).encode(),
            headers=cabeceras,
        )
        respuesta = conexion.getresponse()
        if proveedor in ("PRUEBAS", "PRODUCCION") and respuesta.status in (400, 401, 403, 422):
            raise SolicitudRechazada(422, "Facturama rechazó la solicitud. Revisa los datos fiscales y la cuenta.")
        if operacion and respuesta.status in (401, 403):
            raise SolicitudRechazada(502, "El proveedor denegó el acceso. Verifica las credenciales y permisos.")
        if operacion and ruta == "/v1/orders" and respuesta.status in (400, 422):
            raise SolicitudRechazada(502, "Mercado Pago rechazó la orden. Revisa la terminal y el importe.")
        if proveedor == MP and operacion and ruta == "/v1/orders" and respuesta.status == 409:
            # Otros conflictos, incluidos los de idempotencia, pueden corresponder a una orden aceptada.
            resultado = json.loads(respuesta.read(65536))
            errores = resultado.get("errors") if isinstance(resultado, dict) else None
            if (isinstance(errores, list) and len(errores) == 1 and isinstance(errores[0], dict)
                    and errores[0].get("code") == "already_queued_order_on_terminal"):
                raise SolicitudRechazada(409, "Point tiene otra orden en espera. Finalízala en la terminal antes de continuar.")
        if respuesta.status in (401, 403):
            raise HTTPException(502, "El proveedor rechazó el acceso. Revisa las credenciales y permisos.")
        if respuesta.status in (400, 422):
            raise HTTPException(502, "El proveedor rechazó la solicitud. Revisa el importe y los métodos habilitados.")
        if respuesta.status not in (200, 201):
            raise HTTPException(502, "El proveedor no confirmó la consulta. Intenta más tarde.")
        limite = 3_000_000 if ruta.startswith("/cfdi/xml/") else 2_000_000
        return json.loads(respuesta.read(limite), parse_float=Decimal)
    except (OSError, ErrorHTTP, ValueError, RecursionError):
        raise HTTPException(502, "No se pudo consultar al proveedor. Comprueba la conexión.") from None
    finally:
        conexion.close()


def _revisar():
    raise HTTPException(409, "No se pudo validar el cobro. Revisa la operación en el proveedor antes de volver a cobrar.")


def exigir(condicion, *, mensaje):
    if not condicion:
        raise HTTPException(409, mensaje)


def _importe(valor, *, error=None, no_finito=None) -> Decimal:
    try:
        return numero_finito(valor, error or "", no_finito=no_finito)
    except ValueError as exc:
        if error:
            raise HTTPException(409, str(exc)) from None
        _revisar()


def _id(valor, longitud=64, *, error=None):
    if not isinstance(valor, (str, int)) or isinstance(valor, bool) or not re.fullmatch(
        r"[a-zA-Z0-9_-]+", str(valor)
    ) or len(str(valor)) > longitud:
        if error:
            raise HTTPException(409, error)
        _revisar()
    return str(valor)


def medios_mercado_pago(autorizacion, metodos):
    medios = _api(MP, autorizacion, "/v1/payment_methods")
    if not isinstance(medios, list):
        raise HTTPException(502, "Mercado Pago no devolvió los métodos de pago.")
    tipos = {m["payment_type_id"] for m in medios if isinstance(m, dict)
             and m.get("status") == "active" and isinstance(m.get("payment_type_id"), str)}
    for metodo in metodos:
        if not tipos.intersection(TIPOS[metodo]):
            raise HTTPException(422, f"La cuenta de Mercado Pago no tiene activo el método {metodo.lower()}.")
    return tipos


def crear(proveedor, autorizacion, orden, metodo, total):
    texto = "Venta MiniSuper " + orden
    if proveedor == CLIP:
        if metodo != "TARJETA" or total < 1:
            raise HTTPException(422, "Clip requiere un cobro con tarjeta de al menos $1.00.")
        resultado = _api(CLIP, autorizacion, "/v2/checkout", {
            "amount": float(total), "currency": "MXN", "purchase_description": texto,
            "custom_payment_options": {"payment_method_types": ["debit", "credit"]},
        })
        if not isinstance(resultado, dict) or resultado.get("status") != "CHECKOUT_CREATED":
            _revisar()
        solicitud = Solicitud(_id(resultado.get("payment_request_id")), resultado.get("payment_request_url"))
        dominios = ("payclip.com", "clip.mx")
    else:
        tipos = medios_mercado_pago(autorizacion, [metodo])
        ahora = datetime.now(timezone.utc)
        excluidos = tipos - TIPOS[metodo]
        resultado = _api(MP, autorizacion, "/checkout/preferences", {
            "items": [{"id": orden, "title": texto, "quantity": 1, "currency_id": "MXN",
                       "unit_price": float(total)}],
            "external_reference": orden,
            "payment_methods": {"excluded_payment_types": [{"id": t} for t in sorted(excluidos)]},
            "expires": True, "expiration_date_from": ahora.isoformat(timespec="milliseconds"),
            "expiration_date_to": (ahora + timedelta(minutes=30)).isoformat(timespec="milliseconds"),
        })
        if not isinstance(resultado, dict) or resultado.get("external_reference") != orden:
            _revisar()
        solicitud = Solicitud(_id(resultado.get("id"), 160), resultado.get("init_point"),
                              _id(resultado.get("collector_id")))
        dominios = ("mercadopago.com.mx", "mercadopago.com")
    if not isinstance(solicitud.enlace, str) or len(solicitud.enlace) > 1024:
        _revisar()
    url = urlsplit(solicitud.enlace)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or not any(url.hostname == d or url.hostname.endswith("." + d) for d in dominios)):
        _revisar()
    return solicitud


def consultar(proveedor, autorizacion, orden, metodo, total, solicitud):
    """Solo un pago acreditado por el importe exacto devuelve una referencia."""
    if proveedor == CLIP:
        r = _api(CLIP, autorizacion, "/v2/checkout/" + _id(solicitud.identificador))
        if not isinstance(r, dict) or r.get("payment_request_id") != solicitud.identificador:
            _revisar()
        if r.get("status") in {"CHECKOUT_EXPIRED", "CHECKOUT_CANCELLED"}:
            return "VENCIDA", None
        if r.get("status") in {"CHECKOUT_CREATED", "CHECKOUT_PENDING"}:
            return "PENDIENTE", None
        if (r.get("status") != "CHECKOUT_COMPLETED" or r.get("currency") != "MXN"
                or _importe(r.get("amount")) != total or metodo != "TARJETA"):
            _revisar()
        return "PAGADA", _id(r.get("receipt_no"))

    resultado = _api(MP, autorizacion, "/v1/payments/search?external_reference=" + _id(orden)
                     + "&sort=date_created&criteria=desc&limit=50")
    if not isinstance(resultado, dict) or not isinstance(resultado.get("results"), list):
        _revisar()
    pagos = resultado["results"]
    # Nunca liquidar ni cerrar una orden con una página incompleta de intentos.
    pagina = resultado.get("paging")
    if pagina is not None:
        if not isinstance(pagina, dict) or pagina.get("offset") != 0 or pagina.get("total") != len(pagos):
            _revisar()
    elif len(pagos) >= 50:
        _revisar()
    if any(not isinstance(p, dict) or p.get("external_reference") != orden for p in pagos):
        _revisar()
    if any(p.get("status") in ("refunded", "charged_back") for p in pagos):
        _revisar()
    aprobados = [p for p in pagos if p.get("status") == "approved"]
    if not aprobados:
        if not pagos:
            return "SIN_INTENTOS", None
        if all(p.get("status") in ("rejected", "cancelled") for p in pagos):
            return "SIN_PAGO_ACTIVO", None
        return "PENDIENTE", None
    if len(aprobados) != 1:
        _revisar()
    p = aprobados[0]
    if (p.get("live_mode") is not True or str(p.get("collector_id")) != solicitud.comercio
            or p.get("currency_id") != "MXN" or _importe(p.get("transaction_amount")) != total
            or p.get("payment_type_id") not in TIPOS[metodo]
            or _importe(p.get("transaction_amount_refunded", 0)) != 0
            or p.get("status_detail") != "accredited"):
        _revisar()
    return "PAGADA", _id(p.get("id"))

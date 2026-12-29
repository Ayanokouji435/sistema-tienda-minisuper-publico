"""Mercado Pago Point en modo PDV. Guardar antes de enviar y verificar antes de vender."""

from functools import partial
import re
from uuid import UUID

from fastapi import HTTPException

from . import carritos, db, pasarelas

MP = pasarelas.MP


_ERROR_PROVEEDOR = "La orden Point no coincide con la venta. Verifica la operación en Mercado Pago."
_exigir = partial(pasarelas.exigir, mensaje=_ERROR_PROVEEDOR)


def _objeto(valor):
    _exigir(isinstance(valor, dict))
    return valor


def validar_terminal(acceso, terminal):
    for inicio in range(0, 500, 50):
        r = _objeto(pasarelas._api(MP, acceso, f"/terminals/v1/list?limit=50&offset={inicio}"))
        filas = _objeto(r.get("data")).get("terminals")
        _exigir(isinstance(filas, list))
        for fila in filas:
            if _objeto(fila).get("id") == terminal:
                if fila.get("operating_mode") != "PDV":
                    raise HTTPException(409, "La terminal está asociada a la cuenta. Activa el modo PDV en Mercado Pago.")
                return
        if len(filas) < 50:
            break
    raise HTTPException(409, "El ID de terminal no aparece entre las terminales de esta cuenta.")


def reservar(cur, terminal, intento):
    if not intento:
        raise HTTPException(422, "Actualiza la caja antes de enviar una orden a Point.")
    if cur.execute(
        "SELECT 1 FROM dbo.orden_cobro WITH (UPDLOCK,HOLDLOCK) WHERE terminal_point=? AND estado='PENDIENTE'",
        terminal,
    ).fetchval():
        raise HTTPException(409, "Esta terminal tiene una orden pendiente. Revisa Ventas antes de continuar.")


def _id(valor):
    _exigir(isinstance(valor, str) and re.fullmatch(r"ORD[A-Za-z0-9]{6,100}", valor))
    return valor


def crear(acceso, orden, terminal, total):
    try:
        r = _objeto(pasarelas._api(MP, acceso, "/v1/orders", {
            "type": "point", "external_reference": orden, "expiration_time": "PT15M",
            "transactions": {"payments": [{"amount": f"{total:.2f}"}]},
            "config": {"point": {"terminal_id": terminal, "print_on_terminal": "no_ticket"}},
            "description": "Venta MiniSuper " + orden,
        }, operacion=UUID(orden)))
        _exigir(r.get("external_reference") == orden and r.get("type") == "point")
        identificador = _id(r.get("id"))
        comercio = pasarelas._id(r.get("user_id"))
    except pasarelas.SolicitudRechazada:
        with db.sql_cursor(commit=True) as cur:
            cur.execute(
                "UPDATE dbo.orden_cobro SET estado='VENCIDA' WHERE orden=? AND solicitud=? AND estado='PENDIENTE'",
                orden, "LOCAL-" + orden,
            )
            if cur.rowcount == 1:
                carritos.resolver_orden(cur, orden)
        raise
    except HTTPException:
        # Un timeout puede ocurrir después de la aceptación. No repetir el POST.
        return False
    _vincular(orden, identificador, comercio)
    return True


def _vincular(orden, identificador, comercio):
    with db.sql_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE dbo.orden_cobro SET solicitud=?,comercio=? WHERE orden=? AND solicitud=? AND estado='PENDIENTE'",
            identificador, comercio, orden, "LOCAL-" + orden,
        )
        if cur.rowcount != 1:
            raise HTTPException(409, "La orden ya cambió. Actualiza los cobros pendientes.")


def leer(acceso, identificador, orden, terminal, comercio, total):
    r = _objeto(pasarelas._api(MP, acceso, "/v1/orders/" + _id(identificador)))
    _exigir(r.get("id") == identificador and r.get("external_reference") == orden and r.get("type") == "point"
            and r.get("country_code") == "MEX" and r.get("processing_mode") == "automatic"
            and r.get("live_mode", True) is True and r.get("currency", "MXN") == "MXN"
            and (not comercio or str(r.get("user_id")) == comercio))
    configuracion = _objeto(_objeto(r.get("config")).get("point"))
    _exigir(configuracion.get("terminal_id") == terminal)
    pagos = _objeto(r.get("transactions")).get("payments")
    _exigir(isinstance(pagos, list) and len(pagos) == 1)
    pago = _objeto(pagos[0])
    _exigir(pasarelas._importe(pago.get("amount")) == total)
    return r, pago


def consultar(acceso, orden, fila, recuperar=None):
    local = fila.solicitud == "LOCAL-" + orden
    if local and not recuperar:
        raise HTTPException(409, "Falta el ID de la orden Point. Consulta la referencia en Mercado Pago sin reenviar el cobro.")
    identificador = recuperar if local else fila.solicitud
    r, pago = leer(acceso, identificador, orden, fila.terminal_point, fila.comercio, fila.total)
    if local:
        _vincular(orden, identificador, pasarelas._id(r.get("user_id")))
    estado = r.get("status")
    if estado in ("created", "at_terminal"):
        return "PENDIENTE", None
    if estado in ("expired", "failed", "canceled"):
        _exigir(pago.get("status") in ("created", "expired", "failed", "canceled")
                and not pasarelas._importe(pago.get("paid_amount", 0)))
        return "VENCIDA", None
    if estado == "action_required":
        raise HTTPException(409, "Mercado Pago solicita revisión. Comprueba la terminal y el estado del pago antes de continuar.")
    _exigir(estado == "processed" and r.get("status_detail") in ("processed", "accredited")
            and pago.get("status") == "processed" and pago.get("status_detail") == "accredited"
            and _objeto(pago.get("payment_method")).get("type") in pasarelas.TIPOS["TARJETA"]
            and pasarelas._importe(pago.get("paid_amount")) == fila.total
            and not pasarelas._importe(pago.get("refunded_amount", 0))
            and not r["transactions"].get("refunds"))
    return "PAGADA", pasarelas._id(pago.get("id"))

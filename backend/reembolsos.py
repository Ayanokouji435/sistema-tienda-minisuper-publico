"""Reembolsos de pagos por QR. La única escritura remota ocurre tras autorización del dueño."""

from functools import partial
import re

from fastapi import HTTPException

from . import pasarelas, point
from .pasarelas import CLIP, MP


def pago_original(cur, venta):
    # Un folio manual, incluso con el mismo proveedor, no identifica un pago verificado.
    return cur.execute(
        "SELECT o.proveedor,o.orden,o.solicitud,o.comercio,o.total,c.referencia pago,o.metodo,o.terminal_point "
        "FROM dbo.orden_cobro o JOIN dbo.cobro_electronico c ON o.id_venta=c.id_venta "
        "AND o.proveedor=c.canal WHERE o.id_venta=? AND o.estado='PAGADA' "
        "AND o.proveedor IN ('MERCADO_PAGO','CLIP')", venta,
    ).fetchone()


def pendiente(cur, venta):
    return cur.execute(
        "SELECT operacion,id_empleado,proveedor,pago,solicitud,externo,efectivo,electronico,id_turno,"
        "CASE WHEN creado<=DATEADD(minute,-30,SYSUTCDATETIME()) THEN 1 ELSE 0 END puede_aclarar "
        "FROM dbo.reembolso_proveedor WHERE id_venta=? AND estado='PENDIENTE'", venta,
    ).fetchone()


_ERROR_PROVEEDOR = "No coincide la información del proveedor. Revisa el pago y los reembolsos en su panel."
_exigir = partial(pasarelas.exigir, mensaje=_ERROR_PROVEEDOR)


_monto = partial(
    pasarelas._importe, error="El proveedor no confirmó el importe.", no_finito=_ERROR_PROVEEDOR
)


def validar_pago(original, acceso, anterior):
    """No envía dinero si la cuenta cambió o el pago ya no corresponde a la venta."""
    _exigir(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", original.pago))
    if original.terminal_point:
        r, pago = point.leer(acceso, original.solicitud, original.orden, original.terminal_point,
                             original.comercio, original.total)
        _exigir(r.get("status") == "processed" and pago.get("id") == original.pago
                and _monto(pago.get("paid_amount")) == original.total
                and _monto(pago.get("refunded_amount", 0)) == anterior)
    elif original.proveedor == MP:
        _exigir(original.pago.isdigit())
        r = pasarelas._api(MP, acceso, "/v1/payments/" + original.pago)
        _exigir(isinstance(r, dict) and str(r.get("id")) == original.pago
                and r.get("status") == "approved" and r.get("live_mode") is True
                and r.get("external_reference") == original.orden
                and str(r.get("collector_id")) == original.comercio
                and r.get("payment_type_id") in pasarelas.TIPOS[original.metodo]
                and r.get("currency_id") == "MXN" and _monto(r.get("transaction_amount")) == original.total
                and _monto(r.get("transaction_amount_refunded")) == anterior)
    else:
        _exigir(original.proveedor == CLIP and original.metodo == "TARJETA")
        solicitud = pasarelas.Solicitud(original.solicitud, "", original.comercio)
        estado, recibo = pasarelas.consultar(CLIP, acceso, original.orden, original.metodo, original.total, solicitud)
        _exigir(estado == "PAGADA" and recibo == original.pago)


identificador = partial(
    pasarelas._id, longitud=56, error="Revisa el identificador de reembolso en el panel del proveedor."
)


def enviar(original, acceso, importe, operacion):
    datos = {"amount": float(importe)}
    if original.terminal_point:
        ruta = "/v1/orders/" + original.solicitud + "/refund"
        datos = {} if importe == original.total else {
            "transactions": [{"id": original.pago, "amount": f"{importe:.2f}"}],
        }
    elif original.proveedor == MP:
        ruta = "/v1/payments/" + original.pago + "/refunds"
        if importe == original.total:
            datos = {}
    else:
        ruta = "/refunds"
        datos["reference"] = {"type": "receipt", "id": original.pago}
        # El motivo escrito en caja puede contener información privada.
        datos["reason"] = "Devolucion MiniSuper " + str(operacion)
    r = pasarelas._api(original.proveedor, acceso, ruta, datos, operacion=operacion)
    _exigir(isinstance(r, dict))
    if original.terminal_point:
        _exigir(r.get("id") == original.solicitud)
        filas = _devoluciones_point(r, original.pago, importe)
        _exigir(len(filas) == 1)
        return identificador(filas[0].get("id"))
    return identificador(r.get("id"))


def _devoluciones_point(r, pago, importe):
    _exigir(isinstance(r.get("transactions"), dict))
    filas = r["transactions"].get("refunds")
    _exigir(isinstance(filas, list))
    return [f for f in filas if isinstance(f, dict) and f.get("transaction_id") == pago
            and _monto(f.get("amount")) == importe]


def verificar(original, acceso, importe, operacion, externo, *, rechazo=False):
    """Solo consulta. Incluso con un ID anotado por el dueño se comprueba la referencia original."""
    externo = identificador(externo)
    if original.terminal_point:
        orden, pago = point.leer(acceso, original.solicitud, original.orden, original.terminal_point,
                                 original.comercio, original.total)
        _exigir(pago.get("id") == original.pago)
        filas = [f for f in _devoluciones_point(orden, original.pago, importe) if f.get("id") == externo]
        _exigir(len(filas) == 1)
        r = filas[0]
        if not rechazo:
            _exigir(orden.get("status_detail") in ("refunded", "partially_refunded")
                    and r.get("status") == "processed" and _monto(pago.get("refunded_amount")) >= importe)
            return "MP-" + externo.upper()
    elif original.proveedor == MP:
        _exigir(original.pago.isdigit() and externo.isdigit())
        lista = pasarelas._api(MP, acceso, "/v1/payments/" + original.pago + "/refunds")
        _exigir(isinstance(lista, list))
        filas = [f for f in lista if isinstance(f, dict) and str(f.get("id")) == externo]
        _exigir(len(filas) == 1 and str(filas[0].get("payment_id")) == original.pago)
        r = filas[0]
    else:
        r = pasarelas._api(CLIP, acceso, "/refunds/" + externo)
        _exigir(isinstance(r, dict) and r.get("id") == externo and r.get("currency") == "MXN")
        ref = r.get("reference")
        _exigir(isinstance(ref, dict) and ref.get("type") == "receipt" and ref.get("id") == original.pago
                and r.get("reason") == "Devolucion MiniSuper " + str(operacion))
    _exigir(_monto(r.get("amount")) == importe)
    if rechazo:
        if r.get("status") not in ("declined", "rejected", "cancelled", "failed"):
            raise HTTPException(409, "El proveedor no confirmó el rechazo. Verifica el reembolso sin enviar otro.")
        return None
    if r.get("status") != "approved":
        raise HTTPException(409, "El proveedor aún no confirma el reembolso. Verifica su estado antes de continuar.")
    return ("MP-" if original.proveedor == MP else "CLIP-") + externo.upper()

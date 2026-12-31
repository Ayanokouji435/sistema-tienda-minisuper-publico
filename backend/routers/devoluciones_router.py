"""Correcciones autorizadas sin borrar la venta, sus partidas ni el comprobante."""

import re
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .. import autorizaciones, db, fidelidad, lotes, pasarelas, reembolsos, turnos, sql_comun
from ..auth import Administrador
from ..fechas import get_cdmx_now_naive
from ..utils import centavos, json_safe

router = APIRouter(prefix="/api/ventas/{venta}/devoluciones", tags=["devoluciones"])


class Partida(BaseModel):
    id_detalle: int = Field(gt=0)
    cantidad: int = Field(gt=0, strict=True)
    reponer: bool = Field(strict=True)


class Solicitud(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    tipo: Literal["CANCELACION", "DEVOLUCION"]
    partidas: list[Partida] = Field(min_length=1, max_length=500)
    revision: int = Field(ge=0)


class Confirmacion(Solicitud):
    operacion: UUID
    motivo: str = Field(min_length=3, max_length=200)
    referencia: str = Field(default="", max_length=64)
    efectivo: Decimal = Field(ge=0, decimal_places=2)
    electronico: Decimal = Field(ge=0, decimal_places=2)
    credito: Decimal = Field(default=Decimal("0"), ge=0, decimal_places=2)
    confirmado: bool = Field(strict=True)
    id_turno: int | None = Field(default=None, gt=0)


class Reembolso(Confirmacion):
    password: SecretStr = Field(exclude=True)


class ConsultaReembolso(BaseModel):
    operacion: UUID
    externo: str = Field(default="", max_length=56)


class Aclaracion(BaseModel):
    operacion: UUID
    password: SecretStr = Field(exclude=True)
    folio: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{2,63}$")
    sin_reembolso: bool = Field(strict=True)


def _detalle(cur, venta, bloquear=False):
    lock = "WITH (UPDLOCK,HOLDLOCK)" if bloquear else ""
    fila = cur.execute(
        f"SELECT estado,metodo_pago,total,efectivo_mixto FROM dbo.venta {lock} WHERE id_venta=?", venta,
    ).fetchone()
    if not fila:
        raise HTTPException(404, "Venta no encontrada.")
    cur.execute(
        "SELECT d.id_detalle,d.id_producto,p.nombre,p.unidad_medida,d.cantidad,d.total_linea,"
        "d.cantidad-ISNULL(SUM(r.cantidad),0) AS disponible,ISNULL(SUM(r.importe),0) AS devuelto "
        "FROM dbo.detalle_venta d JOIN dbo.producto p ON p.id_producto=d.id_producto "
        "LEFT JOIN dbo.detalle_devolucion r ON r.id_detalle=d.id_detalle "
        "WHERE d.id_venta=? GROUP BY d.id_detalle,d.id_producto,p.nombre,p.unidad_medida,d.cantidad,d.total_linea "
        "ORDER BY d.id_producto,d.id_detalle", venta,
    )
    partidas = db.registros(cur)
    cur.execute(
        "SELECT r.id_devolucion,r.fecha,r.tipo,r.motivo,r.efectivo,r.electronico,r.credito,r.referencia,"
        "e.nombre AS responsable FROM dbo.devolucion r JOIN dbo.empleado e ON e.id_empleado=r.id_empleado "
        "WHERE r.id_venta=? ORDER BY r.id_devolucion DESC", venta,
    )
    historial = db.registros(cur)
    return dict(
        estado=fila.estado, metodo=fila.metodo_pago, total=fila.total,
        saldo=cur.execute(sql_comun.SALDO_VENTA, venta).fetchval()
        if fila.metodo_pago == "CREDITO" else 0,
        efectivo=fila.total if fila.metodo_pago == "EFECTIVO" else fila.efectivo_mixto,
        revision=len(historial), partidas=partidas, historial=historial,
    )


def _cotizar(datos, solicitud):
    if datos["estado"] != "CERRADA" or solicitud.revision != datos["revision"]:
        raise HTTPException(409, "La venta ya cambió. Actualiza el detalle antes de continuar.")
    if datos["metodo"] not in ("EFECTIVO", "TARJETA", "TRANSFERENCIA", "CREDITO"):
        raise HTTPException(409, "Revisa con el dueño el método de pago de esta venta.")
    seleccion = {p.id_detalle: p for p in solicitud.partidas}
    if len(seleccion) != len(solicitud.partidas):
        raise HTTPException(422, "Cada partida debe indicarse una sola vez.")
    cancelar = solicitud.tipo == "CANCELACION"
    if cancelar and datos["revision"]:
        raise HTTPException(409, "Hay devoluciones previas. Devuelve solo las partidas restantes.")
    lineas = []
    for d in datos["partidas"]:
        p = seleccion.pop(d["id_detalle"], None)
        if cancelar and (not p or p.cantidad != d["cantidad"] or not p.reponer):
            raise HTTPException(422, "La cancelación repone todos los artículos de la venta.")
        if not p:
            continue
        if p.cantidad > d["disponible"]:
            raise HTTPException(409, "La cantidad supera lo que queda por devolver.")
        acumulada = d["cantidad"] - d["disponible"] + p.cantidad
        importe = centavos(d["total_linea"] * acumulada / d["cantidad"])
        lineas.append((p, d["id_producto"], importe - d["devuelto"]))
    if seleccion:
        raise HTTPException(422, "La partida no pertenece a esta venta.")
    total = sum(importe for _, _, importe in lineas)
    disponible = datos["efectivo"] - sum(h["efectivo"] for h in datos["historial"])
    efectivo = min(total, disponible)
    restante = datos["total"] - sum(h["efectivo"] + h["electronico"] + h["credito"] for h in datos["historial"])
    credito = min(total, datos["saldo"])
    if datos["metodo"] == "CREDITO":
        efectivo = total - credito
    if total > restante or efectivo < 0:
        raise HTTPException(409, "El reembolso supera el saldo de la venta.")
    return lineas, dict(efectivo=efectivo, electronico=total-efectivo-credito, credito=credito, total=total)


@router.get("")
def consultar(venta: int, _user: Administrador):
    with db.sql_cursor() as cur:
        datos = _detalle(cur, venta)
        original = reembolsos.pago_original(cur, venta)
        datos["proveedor"] = original.proveedor if original else None
        pendiente = reembolsos.pendiente(cur, venta)
        if pendiente:
            datos["pendiente"] = dict(
                operacion=str(pendiente.operacion), externo=pendiente.externo,
                electronico=pendiente.electronico, efectivo=pendiente.efectivo,
                turno=pendiente.id_turno, puede_aclarar=bool(pendiente.puede_aclarar),
            )
        return json_safe(datos)


@router.post("/cotizar")
def cotizar(venta: int, solicitud: Solicitud, _user: Administrador):
    with db.sql_cursor() as cur:
        _, importes = _cotizar(_detalle(cur, venta), solicitud)
        return json_safe(importes)


@router.post("")
def registrar(venta: int, solicitud: Confirmacion, user: Administrador):
    return _registrar(venta, solicitud, user)


def _registrar(venta, solicitud, user, *, externo=None, preparar=False):
    if not solicitud.confirmado:
        raise HTTPException(422, "Verifica la entrega del reembolso.")
    empleado = user["id_empleado"]
    fecha = get_cdmx_now_naive()
    turno = solicitud.id_turno
    with db.sql_cursor(commit=True) as cur:
        if solicitud.efectivo:
            if turno is None:
                raise HTTPException(422, "Selecciona el turno que entrega el efectivo.")
            turnos.bloquear_abierto(cur, turno, user, permitir_dueno=True)
        elif turno:
            raise HTTPException(422, "Esta operación no requiere efectivo.")
        datos = _detalle(cur, venta, bloquear=True)
        if cur.execute("SELECT 1 FROM dbo.timbrado WHERE id_venta=? AND ambiente='PRODUCCION' "
                       "AND comprobante IS NULL", venta).fetchval():
            raise HTTPException(409, "Resuelve el timbrado pendiente antes de modificar la venta.")
        pendiente = reembolsos.pendiente(cur, venta)
        if externo:
            if not pendiente or UUID(str(pendiente.operacion)) != solicitud.operacion:
                raise HTTPException(409, "El reembolso ya cambió. Revisa el historial.")
        elif pendiente:
            raise HTTPException(409, "Hay un reembolso pendiente. Consulta el resultado sin volver a enviarlo.")
        partidas, importes = _cotizar(datos, solicitud)
        if any(getattr(solicitud, k) != importes[k] for k in ("efectivo", "electronico", "credito")):
            raise HTTPException(409, "El importe cambió. Vuelve a consultar la venta.")
        if turno and solicitud.efectivo > turnos.saldo(cur, turno, exceptuar=solicitud.operacion if externo else None):
            raise HTTPException(409, "El turno elegido no tiene suficiente efectivo.")
        if preparar:
            return _reservar(cur, venta, solicitud, empleado, partidas, datos)
        if not externo and cur.execute(
            "SELECT 1 FROM dbo.reembolso_proveedor WHERE operacion=?", str(solicitud.operacion),
        ).fetchval():
            raise HTTPException(409, "Este intento ya se utilizó. Revisa el resultado en el proveedor.")
        referencia = solicitud.referencia.upper() if solicitud.electronico else None
        if solicitud.electronico and (
            not re.fullmatch(r"[A-Z0-9][A-Z0-9._/-]{2,63}", referencia)
            or re.fullmatch(r"[0-9]{13,19}", re.sub(r"[-./_]", "", referencia))
        ):
            raise HTTPException(422, "Indica el folio del reembolso externo sin datos de tarjeta.")
        if cur.execute(
            "SELECT 1 FROM dbo.devolucion WITH (UPDLOCK,HOLDLOCK) WHERE operacion=? OR referencia=?",
            str(solicitud.operacion), referencia,
        ).fetchone():
            raise HTTPException(409, "Ya se registró esa operación o referencia. Consulta el historial.")
        folio = cur.execute(
            "INSERT dbo.devolucion(operacion,id_venta,fecha,id_empleado,id_turno,tipo,motivo,efectivo,electronico,credito,referencia) "
            "OUTPUT INSERTED.id_devolucion VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            str(solicitud.operacion), venta, fecha, empleado, turno, solicitud.tipo, solicitud.motivo,
            solicitud.efectivo, solicitud.electronico, solicitud.credito, referencia,
        ).fetchval()
        for p, producto, importe in partidas:
            cur.execute(
                "INSERT dbo.detalle_devolucion(id_devolucion,id_detalle,cantidad,importe,reponer) VALUES (?,?,?,?,?)",
                folio, p.id_detalle, p.cantidad, importe, p.reponer,
            )
            if p.reponer:
                cur.execute(
                    "UPDATE dbo.producto SET stock=stock+?,actualizado_en=SYSDATETIME() "
                    "WHERE id_producto=? AND ISNULL(eliminado,0)=0 AND activo=1",
                    p.cantidad, producto,
                )
                if cur.rowcount != 1:
                    raise HTTPException(409, "Revisa el producto inactivo antes de reponerlo.")
                lotes.reponer(cur, producto, p.cantidad, empleado, venta, folio)
                cur.execute(
                    "INSERT dbo.movimiento_inventario(fecha,id_producto,tipo,cantidad,referencia_tipo,"
                    "referencia_id,id_empleado,nota) VALUES (?,?,'E',?,'VENTA',?,?,?)",
                    fecha, producto, p.cantidad, venta, empleado, f"{solicitud.tipo} #{folio}",
                )
        fidelidad.devolver(cur, venta, folio)
        if solicitud.tipo == "CANCELACION":
            cur.execute("UPDATE dbo.venta SET estado='CANCELADA' WHERE id_venta=?", venta)
        if externo:
            cur.execute(
                "UPDATE dbo.reembolso_proveedor SET estado='REGISTRADO',externo=?,resuelto=SYSUTCDATETIME(),"
                "resuelto_por=? WHERE operacion=?", externo, empleado, str(solicitud.operacion),
            )
        return json_safe({"folio": folio, **importes})


def _reservar(cur, venta, solicitud, empleado, partidas, datos):
    original = reembolsos.pago_original(cur, venta)
    if not original or not solicitud.electronico or solicitud.referencia or solicitud.credito:
        raise HTTPException(409, "El reembolso automático requiere un pago verificado en esta venta.")
    if original.total != datos["total"] - datos["efectivo"]:
        raise HTTPException(409, "El cobro original no coincide con el importe electrónico de la venta.")
    if cur.execute(
        "SELECT 1 FROM dbo.reembolso_proveedor WITH (UPDLOCK,HOLDLOCK) WHERE operacion=? "
        "UNION ALL SELECT 1 FROM dbo.devolucion WHERE operacion=?",
        str(solicitud.operacion), str(solicitud.operacion),
    ).fetchval():
        raise HTTPException(409, "Este intento ya se utilizó. Revisa el historial antes de continuar.")
    for p, producto, _ in partidas:
        if p.reponer and not cur.execute(
            "SELECT 1 FROM dbo.producto WHERE id_producto=? AND activo=1 AND ISNULL(eliminado,0)=0 "
            "AND stock<=2147483647-?", producto, p.cantidad,
        ).fetchval():
            raise HTTPException(409, "Revisa el producto y sus existencias antes de reponerlo.")
    acceso = pasarelas.acceso(cur, original.proveedor)
    cur.execute(
        "INSERT dbo.reembolso_proveedor(operacion,id_venta,id_empleado,id_turno,efectivo,electronico,"
        "proveedor,pago,solicitud) VALUES (?,?,?,?,?,?,?,?,?)",
        str(solicitud.operacion), venta, empleado, solicitud.id_turno, solicitud.efectivo, solicitud.electronico,
        original.proveedor, original.pago, solicitud.model_dump_json(),
    )
    return original, acceso, sum(h["electronico"] for h in datos["historial"])


def _rechazar(venta, operacion, empleado, motivo, *, aclaracion=False):
    with db.sql_cursor(commit=True) as cur:
        cur.execute("SELECT id_venta FROM dbo.venta WITH (UPDLOCK,HOLDLOCK) WHERE id_venta=?", venta).fetchone()
        fila = reembolsos.pendiente(cur, venta)
        if not fila or UUID(str(fila.operacion)) != operacion:
            raise HTTPException(409, "La operación ya cambió. Revisa el historial.")
        if aclaracion and not fila.puede_aclarar:
            raise HTTPException(409, "Espera 30 minutos y verifica el resultado con el proveedor.")
        cur.execute(
            "UPDATE dbo.reembolso_proveedor SET estado='RECHAZADO',resolucion=?,resuelto=SYSUTCDATETIME(),"
            "resuelto_por=? WHERE operacion=?", motivo, empleado, str(operacion),
        )


@router.post("/reembolsar")
def reembolsar(venta: int, solicitud: Reembolso, user: Administrador):
    autorizaciones.confirmar_dueno(user, solicitud.password, "reembolso")
    # Confirmar el intento antes de salir a internet. No mantener bloqueos durante solicitudes HTTP.
    original, acceso, anterior = _registrar(venta, solicitud, user, preparar=True)
    try:
        reembolsos.validar_pago(original, acceso, anterior)
    except HTTPException:
        _rechazar(venta, solicitud.operacion, user["id_empleado"], "Pago no validado. Sin envío.")
        raise
    try:
        externo = reembolsos.enviar(original, acceso, solicitud.electronico, solicitud.operacion)
    except pasarelas.SolicitudRechazada:
        _rechazar(venta, solicitud.operacion, user["id_empleado"], "El proveedor denegó el acceso.")
        raise
    except HTTPException:
        raise HTTPException(409, "Resultado incierto. Consulta el panel del proveedor. No repitas el reembolso.") from None
    # Si falla el registro local, conservar el identificador para consultar y terminar tras un reinicio.
    with db.sql_cursor(commit=True) as cur:
        cur.execute(
            "UPDATE dbo.reembolso_proveedor SET externo=? WHERE operacion=? AND estado='PENDIENTE'",
            externo, str(solicitud.operacion),
        )
    return verificar(venta, ConsultaReembolso(operacion=solicitud.operacion), user)


@router.post("/verificar")
def verificar(venta: int, consulta: ConsultaReembolso, user: Administrador):
    with db.sql_cursor() as cur:
        fila = reembolsos.pendiente(cur, venta)
        if not fila or UUID(str(fila.operacion)) != consulta.operacion:
            raise HTTPException(409, "No existe esa solicitud pendiente. Revisa el historial.")
        original = reembolsos.pago_original(cur, venta)
        if not original or fila.pago != original.pago or fila.proveedor != original.proveedor:
            raise HTTPException(409, "El pago ya no coincide con el de la solicitud.")
        acceso = pasarelas.acceso(cur, fila.proveedor)
    solicitud = Confirmacion.model_validate_json(fila.solicitud)
    externo = fila.externo or consulta.externo.strip()
    referencia = reembolsos.verificar(original, acceso, fila.electronico, solicitud.operacion, externo)
    solicitud.referencia = referencia
    return _registrar(venta, solicitud, user, externo=externo)


@router.post("/aclarar")
def aclarar(venta: int, solicitud: Aclaracion, user: Administrador):
    if not solicitud.sin_reembolso:
        raise HTTPException(422, "Se requiere confirmación del proveedor de que no hubo devolución.")
    autorizaciones.confirmar_dueno(user, solicitud.password, "reembolso")
    with db.sql_cursor() as cur:
        fila = reembolsos.pendiente(cur, venta)
        if not fila or UUID(str(fila.operacion)) != solicitud.operacion or not fila.puede_aclarar:
            raise HTTPException(409, "Comprueba el estado de la solicitud y espera 30 minutos desde su creación.")
        original = reembolsos.pago_original(cur, venta)
        if not original or original.pago != fila.pago or original.proveedor != fila.proveedor:
            raise HTTPException(409, "La solicitud no coincide con el cobro original.")
        acceso = pasarelas.acceso(cur, fila.proveedor)
        previo = cur.execute(
            "SELECT ISNULL(SUM(electronico),0) FROM dbo.devolucion WHERE id_venta=?", venta,
        ).fetchval()
    reembolsos.validar_pago(original, acceso, previo)
    if fila.externo:
        reembolsos.verificar(original, acceso, fila.electronico, solicitud.operacion, fila.externo, rechazo=True)
    _rechazar(venta, solicitud.operacion, user["id_empleado"],
              "Sin reembolso confirmado por el dueño. Aclaración " + solicitud.folio, aclaracion=True)
    return {"ok": True}

"""Órdenes recuperables. Las consultas HTTPS se hacen fuera de las transacciones de caja."""

import json
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException

from backend import sql_comun
from . import carritos, cobros, db, lotes, operaciones, pasarelas, point, turnos


def iniciar(empleado, venta):
    orden = uuid4().hex
    with db.sql_cursor() as cur:
        turno = turnos.turno_venta(cur, empleado)
        datos = cobros.leer(cur)
        proveedor = datos.proveedor(venta["metodo"])
        if not proveedor or datos.version != venta["version"]:
            raise HTTPException(409, "Cambió la configuración de cobro. Abre otra vez la venta.")
        acceso = pasarelas.acceso(cur, proveedor)
    terminal = datos.terminal if datos.tarjeta == "POINT" and venta["metodo"] == "TARJETA" else None
    intento = venta.get("intento")
    if terminal:
        point.validar_terminal(acceso, terminal)
        solicitud = pasarelas.Solicitud("LOCAL-" + orden, "")
    else:
        solicitud = pasarelas.crear(proveedor, acceso, orden, venta["metodo"], venta["total"])
    with db.sql_cursor(commit=True) as cur:
        if turnos.turno_venta(cur, empleado) != turno:
            raise HTTPException(409, "El turno cambió antes de iniciar el cobro.")
        carritos.comprobar_intento(cur, intento)
        if cobros.leer(cur).version != datos.version:
            raise HTTPException(409, "La configuración cambió antes de iniciar el cobro.")
        if terminal:
            point.reservar(cur, terminal, intento)
        # Durante la consulta HTTPS otra caja pudo vender el último artículo.
        # Tomar los bloqueos en el mismo orden que una venta de contado.
        for item in venta["detalle"]:
            producto = item["id_producto"]
            fila = cur.execute(
                "SELECT stock,unidad_medida FROM dbo.producto WITH (UPDLOCK,HOLDLOCK) "
                "WHERE id_producto=? AND activo=1 AND ISNULL(eliminado,0)=0 AND ISNULL(id_estatus,1)=1",
                producto,
            ).fetchone()
            if (not fila or (fila.unidad_medida or "pieza") != item["unidad_medida"]
                    or item["cantidad"] > lotes.disponible(cur, producto, fila.stock)):
                raise HTTPException(409, "Cambió la disponibilidad del producto. Revisa el carrito antes de cobrar.")
        carritos.preparar_orden(cur, empleado, venta["carrito"], venta["cliente_carrito"], venta["detalle"])
        cur.execute(
            "INSERT dbo.orden_cobro (orden,empleado,cliente,metodo,proveedor,total,detalle,"
            "solicitud,comercio,enlace,efectivo_mixto,terminal_point,intento_point) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (orden, empleado, venta["cliente"], venta["metodo"], proveedor, venta["total"],
             json.dumps(venta["detalle"]), solicitud.identificador, solicitud.comercio, solicitud.enlace,
             venta["efectivo_mixto"], terminal, str(intento) if terminal else None),
        )
        carritos.registrar_intento(cur, empleado, intento or uuid4(), venta["carrito"], orden=orden)
    vinculada = point.crear(acceso, orden, terminal, venta["total"]) if terminal else True
    return {"orden": orden, "total": float(venta["total"]), "metodo": venta["metodo"],
            "proveedor": proveedor, "efectivo_mixto": float(venta["efectivo_mixto"]),
            "terminal_point": terminal, "requiere_id": not vinculada,
            "qr": cobros.generar_qr(solicitud.enlace) if not terminal else None, "estado": "PENDIENTE"}


def por_verificar():
    # No mantener bloqueos al consultar a la pasarela. Las órdenes recién
    # emitidas ya se consultan desde la pantalla del QR.
    return db.fetchall(
        "SELECT orden,empleado FROM dbo.orden_cobro WHERE estado='PENDIENTE' "
        "AND (terminal_point IS NULL OR solicitud NOT LIKE 'LOCAL-%') "
        "AND creada <= DATEADD(second,-30,SYSUTCDATETIME()) ORDER BY creada,orden"
    )[1]


def recientes(user):
    _, filas = db.fetchall(
        "SELECT TOP (30) orden,metodo,proveedor,total,creada,efectivo_mixto,estado,id_venta,terminal_point "
        "FROM dbo.orden_cobro WHERE estado IN ('VENCIDA','PAGADA') "
        "AND (empleado=? OR ?='DUENO') ORDER BY creada DESC,orden",
        (user["id_empleado"], user["rol"]),
    )
    return [{"orden": o, "metodo": m, "proveedor": p, "total": float(t),
             "efectivo_mixto": float(efectivo), "creada": fecha.isoformat() + "Z",
             "estado": estado, "id_venta": venta, "terminal_point": terminal}
            for o, m, p, t, fecha, efectivo, estado, venta, terminal in filas]


def pendientes(user):
    with db.sql_cursor() as cur:
        if cur.execute("SELECT OBJECT_ID(N'dbo.orden_cobro', N'U')").fetchval() is None:
            return []
        cur.execute(
            "SELECT orden,metodo,proveedor,total,creada,efectivo_mixto,terminal_point,solicitud FROM dbo.orden_cobro "
            "WHERE estado='PENDIENTE' AND (empleado=? OR ?='DUENO') ORDER BY creada DESC",
            (user["id_empleado"], user["rol"]),
        )
        return [{"orden": o, "metodo": m, "proveedor": p, "total": float(t),
                 "efectivo_mixto": float(efectivo), "creada": fecha.isoformat() + "Z",
                 "terminal_point": terminal, "requiere_id": bool(terminal and solicitud == "LOCAL-" + o)}
                for o, m, p, t, fecha, efectivo, terminal, solicitud in cur.fetchall()]


def _leer(cur, orden, user, bloquear=False):
    bloqueo = "WITH (UPDLOCK,HOLDLOCK)" if bloquear else ""
    cur.execute(
        "SELECT empleado,cliente,metodo,proveedor,total,efectivo_mixto,detalle,solicitud,comercio,enlace,"
        "estado,id_venta,terminal_point,DATEDIFF(minute,creada,SYSUTCDATETIME()) minutos "
        f"FROM dbo.orden_cobro {bloqueo} WHERE orden=? AND (empleado=? OR ?='DUENO')",
        (orden, user["id_empleado"], user["rol"]),
    )
    fila = cur.fetchone()
    if not fila:
        raise HTTPException(404, "Cobro no encontrado.")
    return fila


def verificar(orden, user, mostrar_qr=False, *, recuperar=None):
    with db.sql_cursor() as cur:
        fila = _leer(cur, orden, user)
        if fila.estado != "PENDIENTE":
            return {"estado": fila.estado, "id_venta": fila.id_venta, "total": float(fila.total)}
        acceso = pasarelas.acceso(cur, fila.proveedor)
    solicitud = pasarelas.Solicitud(fila.solicitud, fila.enlace, fila.comercio)
    if fila.terminal_point:
        estado, referencia = point.consultar(acceso, orden, fila, recuperar)
    else:
        estado, referencia = pasarelas.consultar(
            fila.proveedor, acceso, orden, fila.metodo, fila.total, solicitud,
        )
    if estado in ("SIN_INTENTOS", "SIN_PAGO_ACTIVO"):
        estado = "VENCIDA" if fila.minutos >= 1440 else "PENDIENTE"
    if estado == "PENDIENTE":
        # Un SPEI iniciado antes de vencer el enlace puede acreditarse más tarde.
        vencido = not fila.terminal_point and fila.proveedor == pasarelas.MP and fila.minutos >= 30
        respuesta = {"estado": estado, "enlace_vencido": vencido}
        if mostrar_qr and not vencido and not fila.terminal_point:
            respuesta["qr"] = cobros.generar_qr(fila.enlace)
        return respuesta

    with db.sql_cursor(commit=True) as cur:
        # Dos cajas o una respuesta perdida deben devolver la misma venta.
        turnos.ultimo(cur, fila.empleado)
        fila = _leer(cur, orden, user, bloquear=True)
        if fila.estado != "PENDIENTE":
            return {"estado": fila.estado, "id_venta": fila.id_venta, "total": float(fila.total)}
        if estado == "VENCIDA":
            cur.execute("UPDATE dbo.orden_cobro SET estado='VENCIDA' WHERE orden=?", (orden,))
            carritos.resolver_orden(cur, orden)
            return {"estado": estado}
        if estado != "PAGADA" or not referencia:
            raise HTTPException(409, "El proveedor no confirmó el pago.")
        # La cotización queda fijada al emitir el enlace. El stock se vuelve a validar.
        detalle = json.loads(fila.detalle)
        for item in detalle:
            stock = cur.execute(
                sql_comun.STOCK_DISPONIBLE,
                (item["id_producto"],),
            ).fetchval()
            if stock is None or stock < item["cantidad"]:
                raise HTTPException(409, "Pago aprobado. Falta inventario para registrar la venta. "
                                    "Revisa las existencias y reintenta esta orden sin volver a cobrar.")
        venta = operaciones.guardar_venta(
            cur, empleado=fila.empleado, cliente=fila.cliente, metodo=fila.metodo,
            detalle=detalle, pago=fila.total + fila.efectivo_mixto, cambio=Decimal(0),
            efectivo_mixto=fila.efectivo_mixto,
        )
        cobros.guardar_referencia(cur, venta, fila.proveedor, referencia)
        cur.execute("UPDATE dbo.orden_cobro SET estado='PAGADA',id_venta=? WHERE orden=?", (venta, orden))
        carritos.resolver_orden(cur, orden, pagada=True)
        return {"estado": estado, "id_venta": venta, "total": float(fila.total)}

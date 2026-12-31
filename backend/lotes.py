"""El saldo sin lote se deduce del stock físico menos las unidades asignadas."""

from fastapi import HTTPException

from backend import sql_comun
from .fechas import get_cdmx_now_naive


# La propia orden es la reserva. Al cambiar de estado se libera en la misma
# transacción, incluso si se pierde la respuesta de la caja o se reinicia.
RESERVAS_SQL = """
    SELECT d.id_producto,SUM(CONVERT(bigint,d.cantidad)) reservado
    FROM (
        SELECT detalle FROM dbo.orden_cobro WHERE estado='PENDIENTE'
        UNION ALL SELECT detalle FROM dbo.apartado WHERE estado='ACTIVO'
    ) o
    CROSS APPLY OPENJSON(o.detalle) WITH (id_producto int, cantidad int) d
    GROUP BY d.id_producto
"""


def reservado(cur, producto):
    return cur.execute(
        f"SELECT reservado FROM ({RESERVAS_SQL}) r WHERE id_producto=?", producto,
    ).fetchval() or 0


def disponible(cur, producto, stock):
    """El llamador ya tiene el bloqueo de actualización del producto."""
    vencido = cur.execute(
        "SELECT ISNULL(SUM(saldo),0) FROM dbo.lote_producto WHERE id_producto=? AND caducidad<?",
        producto, get_cdmx_now_naive().date(),
    ).fetchval()
    return max(0, stock - vencido - reservado(cur, producto))


def proteger_reserva(cur, producto, restante):
    if restante < reservado(cur, producto):
        raise HTTPException(409, "Hay unidades reservadas para cobros pendientes o apartados. Revisa Ventas antes de continuar.")


def _mover(cur, lote, empleado, cantidad, tipo, referencia, venta=None):
    cur.execute(
        "UPDATE dbo.lote_producto SET saldo=saldo+? WHERE id_lote=? AND saldo+?>=0",
        cantidad, lote, cantidad,
    )
    if cur.rowcount != 1:
        raise HTTPException(409, "El saldo del lote cambió. Vuelve a consultar el inventario.")
    cur.execute(
        "INSERT dbo.movimiento_lote(id_lote,fecha,id_empleado,variacion,tipo,referencia,id_venta) "
        "VALUES (?,?,?,?,?,?,?)",
        lote, get_cdmx_now_naive(), empleado, cantidad, tipo, referencia, venta,
    )


def asignar(cur, producto, codigo, caducidad, cantidad, empleado, compra=None):
    stock = cur.execute(
        sql_comun.STOCK_DISPONIBLE, producto,
    ).fetchval()
    if stock is None:
        raise HTTPException(404, "Producto no disponible.")
    asignado = cur.execute(
        sql_comun.SALDO_LOTES, producto,
    ).fetchval()
    if stock - asignado < cantidad:
        raise HTTPException(409, f"Solo hay {stock - asignado} unidades sin lote.")
    if caducidad < get_cdmx_now_naive().date() and cantidad > disponible(cur, producto, stock):
        raise HTTPException(409, "No puedes asignar a un lote vencido las unidades reservadas para cobros pendientes.")
    fila = cur.execute(
        "SELECT id_lote,caducidad FROM dbo.lote_producto WHERE id_producto=? AND codigo=?", producto, codigo,
    ).fetchone()
    if fila and fila.caducidad != caducidad:
        raise HTTPException(409, "El código de lote ya tiene otra fecha de caducidad.")
    lote = fila.id_lote if fila else cur.execute(
        "INSERT dbo.lote_producto(id_producto,codigo,caducidad,saldo) OUTPUT INSERTED.id_lote VALUES (?,?,?,0)",
        producto, codigo, caducidad,
    ).fetchval()
    _mover(cur, lote, empleado, cantidad, "COMPRA" if compra else "ASIGNACION", compra)
    return lote


def salida(cur, producto, cantidad, empleado, *, venta=None, ajuste=None, lote=None):
    if lote is not None:
        if not cur.execute(
            "SELECT 1 FROM dbo.lote_producto WHERE id_lote=? AND id_producto=?", lote, producto,
        ).fetchval():
            raise HTTPException(409, "El lote no corresponde al producto.")
        _mover(cur, lote, empleado, -cantidad, "AJUSTE", ajuste)
        return

    # Se llama después de la salida física, dentro de la misma transacción.
    filas = cur.execute(
        "SELECT id_lote,saldo,caducidad FROM dbo.lote_producto "
        "WHERE id_producto=? AND saldo>0 ORDER BY caducidad,id_lote", producto,
    ).fetchall()
    if not filas:
        return
    stock = cur.execute("SELECT stock FROM dbo.producto WHERE id_producto=?", producto).fetchval()
    hoy = get_cdmx_now_naive().date()
    if venta and stock < sum(f.saldo for f in filas if f.caducidad < hoy):
        raise HTTPException(409, "El stock disponible incluye mercancía caducada. Revisa los lotes.")
    for fila in filas:
        if venta and fila.caducidad < hoy:
            continue
        tomar = min(fila.saldo, cantidad)
        _mover(cur, fila.id_lote, empleado, -tomar, "VENTA" if venta else "AJUSTE", venta or ajuste, venta)
        cantidad -= tomar
        if not cantidad:
            break


def reponer(cur, producto, cantidad, empleado, venta, devolucion):
    filas = cur.execute(
        "SELECT l.id_lote,-SUM(m.variacion) AS disponibles FROM dbo.movimiento_lote m "
        "JOIN dbo.lote_producto l ON l.id_lote=m.id_lote "
        "WHERE m.id_venta=? AND l.id_producto=? GROUP BY l.id_lote,l.caducidad "
        "HAVING SUM(m.variacion)<0 ORDER BY l.caducidad,l.id_lote", venta, producto,
    ).fetchall()
    for fila in filas:
        tomar = min(cantidad, fila.disponibles)
        _mover(cur, fila.id_lote, empleado, tomar, "DEVOLUCION", devolucion, venta)
        cantidad -= tomar
        if not cantidad:
            break

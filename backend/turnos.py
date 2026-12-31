"""Turnos por empleado. Ventas, altas de órdenes y cierres comparten el mismo bloqueo."""

from fastapi import HTTPException


def ultimo(cur, empleado):
    return cur.execute(
        "SELECT TOP 1 id_turno,cierre FROM dbo.turno_caja WITH (UPDLOCK,HOLDLOCK) "
        "WHERE id_empleado=? ORDER BY id_turno DESC", empleado,
    ).fetchone()


def turno_venta(cur, empleado):
    # Las tiendas sin turnos conservan el flujo diario hasta su primera apertura.
    fila = ultimo(cur, empleado)
    if fila and fila.cierre is not None:
        raise HTTPException(409, "Abre tu turno en Turnos de caja antes de vender.")
    return fila.id_turno if fila else None


def comprobar_pendientes(cur, empleado):
    if cur.execute(
        "SELECT 1 FROM dbo.servicio_caja s JOIN dbo.turno_caja t ON s.id_turno=t.id_turno "
        "WHERE t.id_empleado=? AND s.estado='PENDIENTE'", empleado,
    ).fetchval():
        raise HTTPException(409, "Revisa las recargas o pagos pendientes en Servicios.")
    if cur.execute(
        "SELECT TOP 1 r.id_venta FROM dbo.reembolso_proveedor r JOIN dbo.turno_caja t ON r.id_turno=t.id_turno "
        "WHERE t.id_empleado=? AND r.estado='PENDIENTE'", empleado,
    ).fetchval():
        raise HTTPException(409, "Resuelve los reembolsos pendientes de este turno en Ventas.")
    if cur.execute(
        "SELECT TOP 1 1 FROM dbo.orden_cobro WHERE empleado=? AND estado='PENDIENTE'", empleado,
    ).fetchval():
        raise HTTPException(409, "Resuelve primero los cobros pendientes de este cajero en Ventas.")


def bloquear_abierto(cur, turno, user, *, permitir_dueno=False):
    empleado = cur.execute(
        "SELECT id_empleado FROM dbo.turno_caja WHERE id_turno=?", turno,
    ).fetchval()
    if not empleado or (empleado != user["id_empleado"] and not (permitir_dueno and user["rol"] == "DUENO")):
        raise HTTPException(404, "Turno no encontrado.")
    if turno_venta(cur, empleado) != turno:
        raise HTTPException(409, "El turno cambió. Actualiza los datos antes de continuar.")
    return empleado


def saldo(cur, turno, *, exceptuar=None):
    # Mientras la pasarela responde, la parte en efectivo no se puede volver a gastar.
    return cur.execute(
        "SELECT esperado-ISNULL((SELECT SUM(efectivo) FROM dbo.reembolso_proveedor "
        "WHERE id_turno=? AND estado='PENDIENTE' AND (?=0 OR operacion<>?)),0) "
        "FROM dbo.v_saldos_turno WHERE id_turno=?",
        turno, int(exceptuar is not None), str(exceptuar) if exceptuar else None, turno,
    ).fetchval()

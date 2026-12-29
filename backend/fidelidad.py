"""El monedero almacena puntos enteros. Cada punto equivale a un centavo de descuento."""

from decimal import Decimal, ROUND_DOWN

from fastapi import HTTPException

from backend import sql_comun
from .fechas import get_cdmx_now_naive


def aplicar(detalle, puntos):
    """Distribuye el canje entre las partidas y conserva los centavos para devoluciones."""
    restantes = puntos
    for item in detalle:
        if not restantes:
            break
        descuento = Decimal(str(item["descuento_aplicado"]))
        neto = Decimal(str(item["precio"])) * item["cantidad"] - descuento
        usados = min(restantes, max(0, int(neto * 100)))
        item["puntos"] = usados
        item["descuento_aplicado"] = float(descuento + Decimal(usados) / 100)
        restantes -= usados
    if restantes:
        raise HTTPException(422, "El canje supera el importe disponible para descuento.")


def validar(cur, cliente, detalle):
    tasa = cur.execute(
        sql_comun.PORCENTAJE_MONEDERO, cliente,
    ).fetchval()
    usados = sum(i.get("puntos", 0) for i in detalle)
    if usados:
        saldo = cur.execute("SELECT saldo FROM dbo.v_monedero WHERE id_cliente=?", cliente).fetchval()
        if not saldo or usados > saldo:
            raise HTTPException(409, "Saldo de puntos insuficiente. Actualiza el monedero.")
    return tasa, usados


def registrar(cur, venta, cliente, detalle, importe, tasa, usados):
    if usados:
        for item in detalle:
            if item.get("puntos"):
                cur.execute(
                    "UPDATE c SET puntos_usados=? FROM dbo.costo_venta c "
                    "JOIN dbo.detalle_venta d ON c.id_detalle=d.id_detalle "
                    "WHERE d.id_venta=? AND d.id_producto=?", item["puntos"], venta, item["id_producto"],
                )
    if tasa or usados:
        cur.execute(
            "INSERT dbo.puntos(id_cliente,id_venta,fecha,porcentaje,ganados,usados) VALUES (?,?,?,?,?,?)",
            cliente, venta, get_cdmx_now_naive(), tasa, int(importe*tasa), usados,
        )


def devolver(cur, venta, folio):
    original = cur.execute(
        "SELECT id_cliente,porcentaje FROM dbo.puntos WHERE id_venta=? AND id_devolucion IS NULL", venta,
    ).fetchone()
    if not original:
        return
    cur.execute("SELECT 1 FROM dbo.monedero WITH (UPDLOCK,HOLDLOCK) WHERE id_cliente=?", original.id_cliente).fetchone()
    ganados, usados = cur.execute(
        "SELECT SUM(ganados),SUM(usados) FROM dbo.puntos WHERE id_venta=?", venta,
    ).fetchone()
    partidas = cur.execute(
        "SELECT d.total_linea-ISNULL(SUM(r.importe),0),c.puntos_usados,d.cantidad,ISNULL(SUM(r.cantidad),0) "
        "FROM dbo.detalle_venta d JOIN dbo.costo_venta c ON d.id_detalle=c.id_detalle "
        "LEFT JOIN dbo.detalle_devolucion r ON r.id_detalle=d.id_detalle WHERE d.id_venta=? "
        "GROUP BY d.id_detalle,d.total_linea,c.puntos_usados,d.cantidad", venta,
    ).fetchall()
    nuevos = int(sum(p[0] for p in partidas) * original.porcentaje)
    pendientes = sum(u - int((Decimal(u)*r/q).to_integral_value(rounding=ROUND_DOWN)) for _,u,q,r in partidas)
    cur.execute(
        "INSERT dbo.puntos(id_cliente,id_venta,id_devolucion,fecha,porcentaje,ganados,usados) VALUES (?,?,?,?,?,?,?)",
        original.id_cliente, venta, folio, get_cdmx_now_naive(), original.porcentaje, nuevos-ganados, pendientes-usados,
    )

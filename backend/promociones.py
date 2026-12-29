"""Promociones de venta para la caja web y la interfaz de escritorio."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from . import db, fechas, formatos, operaciones
from .utils import numero_finito


# La vigencia usa el mismo día local que la venta aunque SQL Server esté en UTC.
PROMOS_ACTIVAS_SQL = """
    SELECT p.id_promocion, p.nombre AS promo_nombre, p.tipo, p.valor, pd.cantidad_min
    FROM dbo.promocion p
    INNER JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
    WHERE pd.id_producto=?
      AND p.activa=1
      AND ISNULL(p.id_estatus,1)=1
      AND ISNULL(p.eliminado,0)=0
      AND ? BETWEEN p.fecha_inicio AND p.fecha_fin
      AND ? >= ISNULL(pd.cantidad_min,1)
    ORDER BY pd.cantidad_min DESC, p.id_promocion DESC;
"""

def mejor_promocion(
    cur: Any,
    id_producto: int,
    cantidad: int,
    precio_ui: Decimal,
    unidad_medida: str | None,
) -> dict[str, Any] | None:
    """Devuelve la promoción activa con mayor descuento, usando la conexión de la operación."""
    if id_producto <= 0 or cantidad <= 0:
        return None
    cur.execute(PROMOS_ACTIVAS_SQL, (id_producto, fechas.get_cdmx_now_naive().date(), cantidad))
    rows = db.registros(cur)

    if not rows:
        return None

    subtotal = operaciones.base_linea(cantidad, unidad_medida, precio_ui)
    mejor: dict[str, Any] | None = None
    mejor_desc = Decimal(0)
    for rec in rows:
        tipo = str(rec.get("tipo") or "").strip().upper()
        valor = numero_finito(rec.get("valor"), "El valor de la promoción no es válido.")
        if subtotal <= 0 or valor <= 0:
            descuento = Decimal(0)
        elif tipo == "PORCENTAJE":
            # Una promoción mal capturada (>100 %) no debe regalar la venta.
            descuento = min(
                (subtotal * valor / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                subtotal,
            )
        elif tipo == "FIJO":
            descuento = min(valor, subtotal).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        elif tipo in ("2X1", "3X2") and not formatos.is_granel_unit(unidad_medida):
            gratis = cantidad // (2 if tipo == "2X1" else 3)
            descuento = (precio_ui * gratis).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            continue
        if descuento > mejor_desc:
            mejor_desc = descuento
            mejor = {
                "id_promocion": formatos.safe_int(rec.get("id_promocion")) or None,
                "promo_nombre": str(rec.get("promo_nombre") or "").strip(),
                "tipo": tipo,
                "valor": valor,
                "cantidad_min": formatos.safe_int(rec.get("cantidad_min"), 1),
                "descuento_aplicado": descuento,
            }
    return mejor if mejor_desc > 0 else None

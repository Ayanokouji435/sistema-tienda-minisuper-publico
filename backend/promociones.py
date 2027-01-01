"""Promociones de venta para la caja."""

from decimal import Decimal
from typing import Any

from . import db, fechas, formatos, operaciones
from .utils import centavos, numero_finito


# La vigencia usa el mismo día local que la venta aunque SQL Server esté en UTC.
PROMOS_ACTIVAS_SQL = """
    SELECT p.id_promocion, p.nombre AS promo_nombre, p.tipo, p.valor, pd.cantidad_min
    FROM dbo.promocion p
    INNER JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
    CROSS JOIN (SELECT CAST(? AS CHAR(5)) hora) reloj
    WHERE pd.id_producto=?
      AND (reloj.hora BETWEEN p.hora_inicio AND p.hora_fin OR
           (p.hora_inicio>p.hora_fin AND (reloj.hora>=p.hora_inicio OR reloj.hora<=p.hora_fin)))
      AND p.activa=1
      AND ISNULL(p.id_estatus,1)=1
      AND ISNULL(p.eliminado,0)=0
      AND ? BETWEEN p.fecha_inicio AND p.fecha_fin
      AND ? >= ISNULL(pd.cantidad_min,1)
    UNION ALL
    SELECT NULL,CONCAT('Mayoreo desde ',t.minimo,' piezas'),'MAYOREO',t.mayoreo,t.minimo
    FROM dbo.tarifa_venta t WHERE t.id_producto=? AND t.minimo<=? AND ?=0
    ORDER BY cantidad_min DESC, id_promocion DESC;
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
    ahora = fechas.get_cdmx_now_naive()
    cur.execute(PROMOS_ACTIVAS_SQL, (ahora.strftime("%H:%M"), id_producto, ahora.date(), cantidad,
                                   id_producto, cantidad, int(formatos.is_granel_unit(unidad_medida))))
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
                centavos(subtotal * valor / 100),
                subtotal,
            )
        elif tipo == "MAYOREO":
            descuento = max(Decimal(0), subtotal - cantidad * valor)
        elif tipo == "PAQUETE" and not formatos.is_granel_unit(unidad_medida):
            piezas = formatos.safe_int(rec.get("cantidad_min"), 1)
            if piezas < 2:
                continue
            descuento = centavos((cantidad // piezas) * max(Decimal(0), precio_ui * piezas - valor))
        elif tipo == "FIJO":
            descuento = centavos(min(valor, subtotal))
        elif tipo in ("2X1", "3X2") and not formatos.is_granel_unit(unidad_medida):
            gratis = cantidad // (2 if tipo == "2X1" else 3)
            descuento = centavos(precio_ui * gratis)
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

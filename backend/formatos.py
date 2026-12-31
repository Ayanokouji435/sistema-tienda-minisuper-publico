from __future__ import annotations

from datetime import date, datetime
from typing import Any

PRETTY_HEADERS = {
    "id_producto": "Clave de producto",
    "numero_factura": "N.º de factura",
    "id_corte": "Folio",
    "id_ajuste": "ID ajuste",
    "nombre": "Nombre",
    "codigo_barras": "Código de barras",
    "marca": "Marca",
    "categoria": "Categoría",
    "precio_compra": "Precio compra",
    "precio_venta": "Precio venta",
    "stock": "Stock",
    "activo": "Activo",
    "id_cliente": "ID Cliente",
    "telefono": "Teléfono",
    "creado_en": "Creado",
    "actualizado_en": "Actualizado",
    "id_proveedor": "ID Proveedor",
    "id_empleado": "ID Empleado",
    "usuario": "Usuario",
    "password": "Contraseña",
    "rol": "Rol",
    "id_venta": "ID Venta",
    "fecha": "Fecha",
    "hora": "Hora",
    "total": "Total",
    "pago_recibido": "Pagó con",
    "cambio": "Cambio",
    "estado": "Estado",
    "metodo_pago": "Método de pago",
    "efectivo": "Efectivo",
    "credito": "Ajuste de crédito",
    "limite": "Límite",
    "comision": "Comisión",
    "deposito": "Depósito",
    "electronico": "Pago electrónico",
    "referencia_pago": "Referencia de pago",
    "canal_cobro": "Canal de cobro",
    "cliente": "Cliente",
    "empleado": "Empleado",
    "id_compra": "ID Compra",
    "id_promocion": "ID Promoción",
    "tipo": "Tipo",
    "valor": "Valor de descuento",
    "fecha_inicio": "Fecha inicio",
    "fecha_fin": "Fecha fin",
    "activa": "Activa",
    "id_movimiento": "ID Movimiento",
    "producto": "Producto",
    "referencia_tipo": "Referencia",
    "referencia_id": "ID Ref.",
    "nota": "Nota",
    "puede_ver_productos": "Ver productos",
    "puede_ver_stock": "Ver stock",
    "puede_ver_ventas": "Ver ventas",
    "puede_crear_ventas": "Crear ventas",
    "puede_crear_compras": "Crear compras",
    "puede_editar_inventario": "Editar inventario",
    "puede_gestionar_promociones": "Gestionar promociones",
    "puede_gestionar_empleados": "Gestionar empleados",
    "estatus": "Estatus",
    "id_estatus": "ID Estatus",
    "unidad_medida": "Unidad",
    "cantidad": "Cantidad",
    "importe": "Importe",
    "costo": "Costo",
    "diferencia": "Diferencia",
    "total_sistema": "Total sistema",
    "total_fisico": "Total físico",
    "folio": "N°",
    "_id_venta_real": "Folio de venta",
    "reembolsado": "Reembolsado acumulado",
    "_id_compra_real": "Folio de compra",
}


def pretty_cols(cols: list[str]) -> list[str]:
    """Transforma nombres técnicos de columnas en etiquetas más legibles."""
    return [PRETTY_HEADERS.get(c, c.replace("_", " ").title()) for c in cols]


def safe_float(value: Any, default: float = 0.0) -> float:
    """Convierte de forma segura un valor a float sin romper la ejecución."""
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return default


def safe_int(value: Any, default: int = 0) -> int:
    """Convierte de forma segura un valor a entero."""
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def is_decimal_unit(unit: str | None) -> bool:
    """Indica si una unidad de medida admite cantidades decimales."""
    return str(unit or "").strip().lower() in {
        "kg",
        "kilogramo",
        "kilogramos",
        "litro",
        "litros",
        "l",
        "granel",
    }


def is_granel_unit(unit: str | None) -> bool:
    """Determina si una unidad corresponde a un manejo a granel."""
    return str(unit or "").strip().lower() == "granel"


def db_price_to_ui(price: Any, unit: str | None) -> float:
    """Convierte precios desde base de datos al formato más usable en pantalla."""
    value = safe_float(price)
    return round(value * 1000.0, 2) if is_granel_unit(unit) else round(value, 2)


def format_compact_numeric(value: Any) -> str:
    """Reduce ruido visual al mostrar números enteros o decimales compactos."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Sí" if value else "No"
    if isinstance(value, str):
        s = value.strip()
        if s == "":
            return ""
        if any(ch.isalpha() for ch in s) or any(sym in s for sym in ["$", "%", ":", "/"]):
            return value
        try:
            num = float(s.replace(",", ""))
        except (TypeError, ValueError, OverflowError):
            return value
    else:
        try:
            num = float(value)
        except (TypeError, ValueError, OverflowError):
            return str(value)
    rounded = round(num, 2)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(round(rounded))
    return f"{rounded:.2f}".rstrip("0").rstrip(".")


def format_qty_value(qty: Any, unit: str | None) -> str:
    """Da formato legible a cantidades."""
    q = safe_int(qty) if is_granel_unit(unit) else safe_float(qty)
    if is_granel_unit(unit):
        qg = safe_int(q)
        if qg >= 1000 and qg % 1000 == 0:
            return f"{qg // 1000} kg"
        if qg >= 1000:
            return f"{qg // 1000}.{qg % 1000:03d}".rstrip("0") + " kg"
        return f"{qg} g"
    if is_decimal_unit(unit):
        return format_compact_numeric(q)
    return f"{safe_int(q)}"


def format_fecha_mx(value: Any) -> str:
    """Convierte cualquier valor de fecha al formato mexicano dd/MM/yyyy."""
    if value is None or value == "":
        return ""
    if isinstance(value, datetime):
        return (
            value.strftime("%d/%m/%Y %H:%M")
            if (value.hour or value.minute)
            else value.strftime("%d/%m/%Y")
        )
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    s = str(value).strip()
    # ISO "YYYY-MM-DD" o "YYYY-MM-DD HH:MM:SS"
    import re as _re

    m = _re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?", s)
    if m:
        base = f"{m.group(3)}/{m.group(2)}/{m.group(1)}"
        return f"{base} {m.group(4)}" if m.group(4) else base
    return s


def fecha_mx_segura(valor: Any) -> str:
    try:
        return format_fecha_mx(valor)
    except Exception:  # noqa: BLE001
        return str(valor or "")

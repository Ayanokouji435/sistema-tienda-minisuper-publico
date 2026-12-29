"""Mensajes de error de base de datos aptos para el cliente.

Las excepciones de pyodbc incluyen nombres de servidor, usuario, consultas y
rutas internas. El cliente solo recibe categorias de negocio conocidas; el
detalle completo queda en el log del servidor.
"""

from __future__ import annotations


def es_error_duplicado(exc: Exception) -> bool:
    texto = str(exc).lower()
    return any(
        marca in texto
        for marca in ("unique key", "duplicate key", "violation of unique", "ya existe")
    )


def mensaje_bd_seguro(exc: Exception, contexto: str = "completar la operación") -> str:
    """Traduce solo casos de negocio; nunca devuelve el texto crudo del motor."""
    texto = str(exc).lower()
    if "stock insuficiente" in texto or "stock negativo" in texto:
        return "Cantidad insuficiente en inventario. Revisa la existencia disponible."
    if "promoción inválida" in texto or "promocion invalida" in texto:
        return "La promoción no es válida para este producto, fecha o cantidad."
    if "producto inactivo" in texto:
        return "El producto está desactivado y no se puede vender."
    if es_error_duplicado(exc):
        return "El dato ingresado ya existe y no se puede repetir."
    if "ck_producto_stock" in texto:
        return "La existencia ingresada no es válida; no puede quedar en negativo."
    if "ck_producto_precio_venta" in texto:
        return "El precio de venta ingresado no es válido; no puede ser negativo."
    return f"No se pudo {contexto}. Intenta de nuevo; si persiste, revisa el registro del servidor."

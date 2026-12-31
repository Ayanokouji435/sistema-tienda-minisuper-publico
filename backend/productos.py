"""Alta de productos desde el catálogo y el escáner."""

from typing import Any

from fastapi import HTTPException

from . import db, sql_comun
from .db import advance_to_resultset, sql_cursor

INSERT_PRODUCTO_IDENTITY_SQL = """
    INSERT INTO dbo.producto(
        nombre, codigo_barras, marca, id_categoria, precio_compra, precio_venta, stock, activo, unidad_medida,
        stock_minimo, stock_maximo, ubicacion, contenido_neto, costo_promedio, fecha_caducidad, id_proveedor_principal
    )
    OUTPUT INSERTED.id_producto
    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
"""
INSERT_PRODUCTO_SQL = """
    INSERT INTO dbo.producto(
        id_producto, nombre, codigo_barras, marca, id_categoria, precio_compra, precio_venta, stock, activo, unidad_medida,
        stock_minimo, stock_maximo, ubicacion, contenido_neto, costo_promedio, fecha_caducidad, id_proveedor_principal
    )
    VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
"""


def validar_precio(precio, unidad):
    """El catálogo cotiza por kilogramo y la caja registra el precio por gramo o pieza."""
    limite = 1_000_000_000 if unidad == "granel" else 1_000_000
    if precio is None or not 0 < precio < limite:
        raise HTTPException(422, "El precio de venta debe ser positivo y caber en el precio unitario de la caja.")


def insertar_producto(vals: dict[str, Any]) -> int:
    """Obtiene el ID generado por SQL Server o lo reserva bajo bloqueo."""
    common = (
        vals["nombre"].strip(),
        vals.get("codigo_barras") or None,
        vals.get("marca") or None,
        int(vals["id_categoria"]) if vals.get("id_categoria") is not None else None,
        float(vals["precio_compra"] or 0),
        float(vals["precio_venta"]),
        round(float(vals["stock"])),
        int(vals.get("activo", 1)),
        vals.get("unidad_medida") or "pieza",
        float(vals.get("stock_minimo", 0)),
        float(vals.get("stock_maximo")) if vals.get("stock_maximo") not in (None, "") else None,
        vals.get("ubicacion") or None,
        vals.get("contenido_neto") or None,
        float(vals.get("costo_promedio", vals.get("precio_compra", 0)) or 0),
        vals.get("fecha_caducidad") or None,
        int(vals["id_proveedor_principal"])
        if vals.get("id_proveedor_principal") is not None
        else None,
    )

    with sql_cursor(commit=True) as cur:
        cur.execute("SELECT COLUMNPROPERTY(OBJECT_ID('dbo.producto'),'id_producto','IsIdentity');")
        if cur.fetchval():
            cur.execute(INSERT_PRODUCTO_IDENTITY_SQL, common)
            if not advance_to_resultset(cur):
                raise RuntimeError("No se pudo recuperar el ID del producto insertado.")
            return int(cur.fetchval())
        cur.execute(
            "SELECT ISNULL(MAX(id_producto),0)+1 FROM dbo.producto WITH (UPDLOCK, HOLDLOCK);"
        )
        nuevo_id = int(cur.fetchval())
        cur.execute(INSERT_PRODUCTO_SQL, (nuevo_id,) + common)
        return nuevo_id


def categoria_general():
    """Crea la categoría de respaldo solo si no existe y devuelve su clave y nombre."""
    db.execute(
        "IF NOT EXISTS (SELECT 1 FROM dbo.categoria WHERE nombre='General') "
        "INSERT INTO dbo.categoria(nombre) VALUES('General');"
    )
    return db.fetchone(sql_comun.CATEGORIA_GENERAL)

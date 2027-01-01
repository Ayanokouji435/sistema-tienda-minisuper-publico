"""Consultas de los catálogos de la tienda."""

from . import sql_comun
from .roles import CAMPOS


def consultas_catalogo(sql, reactivar, *, alias="", promocion=False):
    """Usa la misma proyección y orden para los dos estados de cada catálogo."""
    prefijo = f"{alias}." if alias else ""
    eliminado = f"ISNULL({prefijo}eliminado,0)"
    estatus = f"ISNULL({prefijo}id_estatus,1)"
    activos = f"{estatus}=1 AND {eliminado}=0"
    inactivos = f"{estatus}=2 OR {eliminado}=1"
    if promocion:
        activos = f"{eliminado}=0"
        inactivos = f"{eliminado}=1 OR {estatus}=2 OR ISNULL({prefijo}activa,1)=0"
    return {
        "activos": sql.format(estado=activos),
        "inactivos": sql.format(estado=inactivos),
        "reactivar": reactivar,
    }


def _contactos(tabla, reactivar):
    # Solo se construye con los dos nombres internos de catálogo.
    clave = f"id_{tabla}"
    return consultas_catalogo(
        f"""
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
               c.{clave} AS id, c.{clave} AS _id_{tabla}_real,
               c.nombre, c.telefono, c.creado_en, c.actualizado_en, e.nombre AS estatus
        FROM dbo.{tabla} c
        LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
        WHERE {{estado}}
        ORDER BY c.nombre;
        """, reactivar, alias="c",
    )


_PERMISOS = ", ".join(f"ISNULL(emp.{campo},0) AS {campo}" for campo in CAMPOS)

CATALOGOS = {
    "categorias": consultas_catalogo(
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio,
               id_categoria AS id, id_categoria AS _id_categoria_real, nombre
        FROM dbo.categoria WHERE {estado} ORDER BY nombre;
        """, sql_comun.REACTIVAR_CATEGORIA,
    ),
    "productos": consultas_catalogo(
        """
        SELECT TOP 1000 p.id_producto AS id, p.nombre, p.unidad_medida, p.codigo_barras,
               p.marca, c.nombre AS categoria, p.id_categoria, p.precio_compra, p.precio_venta,
               p.stock, p.activo, ISNULL(p.stock_minimo,0) AS stock_minimo, p.stock_maximo,
               p.ubicacion, p.contenido_neto, p.costo_promedio, p.fecha_caducidad, p.id_proveedor_principal
        FROM dbo.producto p LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
        WHERE {estado} ORDER BY p.id_producto;
        """, sql_comun.REACTIVAR_PRODUCTO, alias="p",
    ),
    "clientes": _contactos("cliente", sql_comun.REACTIVAR_CLIENTE),
    "proveedores": _contactos("proveedor", sql_comun.REACTIVAR_PROVEEDOR),
    "promociones": consultas_catalogo(
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
               p.id_promocion AS id, p.id_promocion AS _id_promocion_real,
               p.nombre, p.tipo, p.valor, p.fecha_inicio, p.fecha_fin, p.hora_inicio, p.hora_fin, p.activa,
               p.creado_en, p.actualizado_en,
               CASE WHEN COUNT(pd.id_producto) > 1 THEN 1 ELSE 0 END AS aplica_todos,
               MIN(pd.id_producto) AS id_producto,
               MIN(pd.cantidad_min) AS cantidad_min
        FROM dbo.promocion p
        LEFT JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
        WHERE {estado}
        GROUP BY p.id_promocion, p.nombre, p.tipo, p.valor,
                 p.fecha_inicio, p.fecha_fin, p.hora_inicio, p.hora_fin, p.activa,
                 p.creado_en, p.actualizado_en
        ORDER BY p.nombre;
        """,
        sql_comun.REACTIVAR_PROMOCION, alias="p", promocion=True,
    ),
    "empleados": consultas_catalogo(
        f"""
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio,
               emp.id_empleado AS id, emp.id_empleado AS _id_empleado_real,
               emp.nombre, emp.usuario, emp.rol, {_PERMISOS},
               emp.creado_en, emp.actualizado_en, e.nombre AS estatus
        FROM dbo.empleado emp LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
        WHERE {{estado}} ORDER BY emp.nombre;
        """, sql_comun.REACTIVAR_EMPLEADO, alias="emp",
    ),
}

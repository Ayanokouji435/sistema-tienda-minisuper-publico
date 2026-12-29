"""Listados de catálogos para el panel y la interfaz de escritorio."""

from . import sql_comun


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


CATALOGOS = {
    "categorias": consultas_catalogo(
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio,
               id_categoria AS id, id_categoria AS _id_categoria_real, nombre
        FROM dbo.categoria
        WHERE {estado}
        ORDER BY nombre;
        """,
        sql_comun.REACTIVAR_CATEGORIA,
    ),
    "productos": consultas_catalogo(
        """
        SELECT TOP 1000 p.id_producto AS id, p.nombre, p.unidad_medida,
               p.codigo_barras, p.marca, c.nombre AS categoria,
               p.id_categoria, p.precio_compra, p.precio_venta, p.stock, p.activo,
               ISNULL(p.stock_minimo,0) AS stock_minimo, p.stock_maximo,
               p.ubicacion, p.contenido_neto, p.costo_promedio,
               p.fecha_caducidad, p.id_proveedor_principal
        FROM dbo.producto p
        LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
        WHERE {estado}
        ORDER BY p.id_producto;
        """,
        sql_comun.REACTIVAR_PRODUCTO, alias="p",
    ),
    "clientes": consultas_catalogo(
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
               c.id_cliente AS id, c.id_cliente AS _id_cliente_real,
               c.nombre, c.telefono, c.creado_en, c.actualizado_en,
               e.nombre AS estatus
        FROM dbo.cliente c
        LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
        WHERE {estado}
        ORDER BY c.nombre;
        """,
        sql_comun.REACTIVAR_CLIENTE, alias="c",
    ),
    "proveedores": consultas_catalogo(
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
               p.id_proveedor AS id, p.id_proveedor AS _id_proveedor_real,
               p.nombre, p.telefono, p.creado_en, p.actualizado_en,
               e.nombre AS estatus
        FROM dbo.proveedor p
        LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
        WHERE {estado}
        ORDER BY p.nombre;
        """,
        sql_comun.REACTIVAR_PROVEEDOR, alias="p",
    ),
    "promociones": consultas_catalogo(
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
               p.id_promocion AS id, p.id_promocion AS _id_promocion_real,
               p.nombre, p.tipo, p.valor, p.fecha_inicio, p.fecha_fin, p.activa,
               p.creado_en, p.actualizado_en,
               CASE WHEN COUNT(pd.id_producto) > 1 THEN 1 ELSE 0 END AS aplica_todos,
               MIN(pd.id_producto) AS id_producto,
               MIN(pd.cantidad_min) AS cantidad_min
        FROM dbo.promocion p
        LEFT JOIN dbo.promocion_detalle pd ON pd.id_promocion = p.id_promocion
        WHERE {estado}
        GROUP BY p.id_promocion, p.nombre, p.tipo, p.valor,
                 p.fecha_inicio, p.fecha_fin, p.activa,
                 p.creado_en, p.actualizado_en
        ORDER BY p.nombre;
        """,
        sql_comun.REACTIVAR_PROMOCION, alias="p", promocion=True,
    ),
    "empleados": consultas_catalogo(
        """
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio,
               emp.id_empleado AS id, emp.id_empleado AS _id_empleado_real,
               emp.nombre, emp.usuario, emp.rol,
               ISNULL(emp.puede_ver_productos,0) AS puede_ver_productos,
               ISNULL(emp.puede_ver_stock,0) AS puede_ver_stock,
               ISNULL(emp.puede_ver_ventas,0) AS puede_ver_ventas,
               ISNULL(emp.puede_crear_ventas,0) AS puede_crear_ventas,
               ISNULL(emp.puede_crear_compras,0) AS puede_crear_compras,
               ISNULL(emp.puede_editar_inventario,0) AS puede_editar_inventario,
               ISNULL(emp.puede_gestionar_promociones,0) AS puede_gestionar_promociones,
               ISNULL(emp.puede_gestionar_empleados,0) AS puede_gestionar_empleados,
               ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
               ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
               ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
               emp.creado_en, emp.actualizado_en, e.nombre AS estatus
        FROM dbo.empleado emp
        LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
        WHERE {estado}
        ORDER BY emp.nombre;
        """,
        "UPDATE dbo.empleado SET password_actualizada_en=SYSUTCDATETIME(), eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME() WHERE id_empleado=?;", alias="emp",
    ),
}

# La tabla clásica no muestra la clave auxiliar ni los campos internos de edición.
CATALOGOS_QT = {
    "categorias": consultas_catalogo(
        """
        SELECT ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_categoria AS _id_categoria_real, nombre
        FROM dbo.categoria
        WHERE {estado}
        ORDER BY nombre;
        """,
        sql_comun.REACTIVAR_CATEGORIA,
    ),
    "productos": consultas_catalogo(
        """
        SELECT
            p.id_producto, p.nombre, p.unidad_medida, p.codigo_barras, p.marca,
            c.nombre AS categoria, p.precio_compra, p.precio_venta, p.stock, p.activo
        FROM dbo.producto p
        LEFT JOIN dbo.categoria c ON c.id_categoria = p.id_categoria
        WHERE {estado}
        ORDER BY p.id_producto;
        """,
        sql_comun.REACTIVAR_PRODUCTO, alias="p",
    ),
    "clientes": consultas_catalogo(
        """
        SELECT
            ROW_NUMBER() OVER (ORDER BY c.nombre) AS folio,
            c.id_cliente AS _id_cliente_real,
            c.nombre, c.telefono, c.creado_en, c.actualizado_en, e.nombre AS estatus
        FROM dbo.cliente c
        LEFT JOIN dbo.estatus e ON e.id_estatus = c.id_estatus
        WHERE {estado}
        ORDER BY c.nombre;
        """,
        sql_comun.REACTIVAR_CLIENTE, alias="c",
    ),
    "proveedores": consultas_catalogo(
        """
        SELECT
            ROW_NUMBER() OVER (ORDER BY p.nombre) AS folio,
            p.id_proveedor AS _id_proveedor_real,
            p.nombre, p.telefono, p.creado_en, p.actualizado_en, e.nombre AS estatus
        FROM dbo.proveedor p
        LEFT JOIN dbo.estatus e ON e.id_estatus = p.id_estatus
        WHERE {estado}
        ORDER BY p.nombre;
        """,
        sql_comun.REACTIVAR_PROVEEDOR, alias="p",
    ),
    "promociones": consultas_catalogo(
        """
        SELECT ROW_NUMBER() OVER (ORDER BY nombre) AS folio, id_promocion AS _id_promocion_real, nombre, tipo, valor, fecha_inicio, fecha_fin, activa, creado_en, actualizado_en
        FROM dbo.promocion
        WHERE {estado}
        ORDER BY nombre;
        """,
        sql_comun.REACTIVAR_PROMOCION, promocion=True,
    ),
    "empleados": consultas_catalogo(
        """
        SELECT
            ROW_NUMBER() OVER (ORDER BY emp.nombre) AS folio, emp.id_empleado AS _id_empleado_real, emp.nombre, emp.usuario, emp.rol,
            emp.puede_ver_productos, emp.puede_ver_stock, emp.puede_ver_ventas,
            emp.puede_crear_ventas, emp.puede_crear_compras,
            emp.puede_editar_inventario, emp.puede_gestionar_promociones, emp.puede_gestionar_empleados,
            ISNULL(emp.puede_gestionar_categorias,0) AS puede_gestionar_categorias,
            ISNULL(emp.puede_ajustar_inventario,0) AS puede_ajustar_inventario,
            ISNULL(emp.puede_exportar_reportes,0) AS puede_exportar_reportes,
            emp.creado_en, emp.actualizado_en, e.nombre AS estatus
        FROM dbo.empleado emp
        LEFT JOIN dbo.estatus e ON e.id_estatus = emp.id_estatus
        WHERE {estado}
        ORDER BY emp.nombre;
        """,
        sql_comun.REACTIVAR_EMPLEADO, alias="emp",
    ),
}

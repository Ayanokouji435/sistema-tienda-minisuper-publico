"""Sentencias parametrizadas utilizadas en más de un flujo de la tienda.

Cada operación conserva el cursor, la transacción y sus controles de acceso.
"""

# Catálogos
CATEGORIAS = """
SELECT id_categoria, nombre
FROM dbo.categoria
WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
ORDER BY nombre;
"""
CLIENTES = """
SELECT id_cliente AS id, nombre
FROM dbo.cliente
WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
ORDER BY nombre;
"""
PROVEEDORES = """
SELECT id_proveedor AS id, nombre
FROM dbo.proveedor
WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
ORDER BY nombre;
"""
CATEGORIA_GENERAL = """
SELECT TOP 1 id_categoria, nombre FROM dbo.categoria
WHERE nombre='General' ORDER BY id_categoria;
"""
NOMBRE_POR_CODIGO = "SELECT TOP 1 nombre FROM dbo.producto WHERE codigo_barras=? AND ISNULL(eliminado,0)=0;"
SELECCIONAR_CONTACTO = {
    tipo: f"""
        SELECT TOP 500 ROW_NUMBER() OVER (ORDER BY nombre) AS folio,
               id_{tipo} AS _id_{tipo}_real, nombre, telefono
        FROM dbo.{tipo}
        WHERE ISNULL(id_estatus,1)=1 AND ISNULL(eliminado,0)=0
        ORDER BY nombre;
    """
    for tipo in ("cliente", "proveedor")
}
REACTIVAR_CATEGORIA = "UPDATE dbo.categoria SET eliminado=0, id_estatus=1 WHERE id_categoria=?;"
ELIMINAR_CATEGORIA = "UPDATE dbo.categoria SET eliminado=1, id_estatus=2 WHERE id_categoria=?;"
REACTIVAR_CLIENTE = """
UPDATE dbo.cliente SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME()
WHERE id_cliente=?;
"""
ELIMINAR_CLIENTE = """
UPDATE dbo.cliente SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME()
WHERE id_cliente=?;
"""
REACTIVAR_EMPLEADO = """
UPDATE dbo.empleado SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME(), password_actualizada_en=SYSUTCDATETIME()
WHERE id_empleado=? AND rol <> 'DUENO';
"""
REACTIVAR_PRODUCTO = """
UPDATE dbo.producto SET eliminado=0, id_estatus=1, activo=1, actualizado_en=SYSDATETIME()
WHERE id_producto=?;
"""
ELIMINAR_PRODUCTO = """
UPDATE dbo.producto SET eliminado=1, id_estatus=2, activo=0, actualizado_en=SYSDATETIME()
WHERE id_producto=?;
"""
REACTIVAR_PROMOCION = """
UPDATE dbo.promocion SET eliminado=0, id_estatus=1, activa=1, actualizado_en=SYSDATETIME()
WHERE id_promocion=?;
"""
REACTIVAR_PROVEEDOR = """
UPDATE dbo.proveedor SET eliminado=0, id_estatus=1, actualizado_en=SYSDATETIME()
WHERE id_proveedor=?;
"""
ELIMINAR_PROVEEDOR = """
UPDATE dbo.proveedor SET eliminado=1, id_estatus=2, actualizado_en=SYSDATETIME()
WHERE id_proveedor=?;
"""

# Promociones
BORRAR_DETALLE_PROMOCION = "DELETE FROM dbo.promocion_detalle WHERE id_promocion=?;"
CONTAR_DETALLES_PROMOCION = "SELECT COUNT(*) FROM dbo.promocion_detalle WHERE id_promocion=?;"
PRIMER_DETALLE_PROMOCION = """
SELECT TOP 1 id_producto, cantidad_min
FROM dbo.promocion_detalle
WHERE id_promocion=?
ORDER BY id_producto;
"""

# Inventario
INSERTAR_AJUSTE = """
INSERT dbo.inventario_ajuste(fecha,id_producto,id_empleado,tipo,cantidad,nota,creado_por)
OUTPUT INSERTED.id_ajuste
VALUES (?,?,?,?,?,?,?)
"""
SALDO_LOTES = "SELECT ISNULL(SUM(saldo),0) FROM dbo.lote_producto WHERE id_producto=?"
STOCK_DISPONIBLE = """
SELECT stock
FROM dbo.producto WITH (UPDLOCK,HOLDLOCK)
WHERE id_producto=? AND activo=1 AND ISNULL(eliminado,0)=0
"""

# Caja y clientes
INSERTAR_MOVIMIENTO_CAJA = """
INSERT dbo.movimiento_caja(id_turno,fecha,id_empleado,tipo,importe,motivo,operacion)
VALUES (?,?,?,?,?,?,?)
"""
INSERTAR_CORTE = """
INSERT INTO dbo.corte_caja(fecha, id_empleado, total_sistema, total_fisico, diferencia, nota) VALUES(?, ?, ?, ?, ?, ?);
"""
VALIDAR_CLIENTE = """
SELECT 1
FROM dbo.cliente WITH (UPDLOCK,HOLDLOCK)
WHERE id_cliente=? AND id_estatus=1 AND ISNULL(eliminado,0)=0 AND nombre NOT IN ('Público general','Publico general')
"""
CONTAR_VENTAS = """
SELECT COUNT(*)
FROM dbo.venta
WHERE fecha >= CAST(? AS date) AND fecha < DATEADD(day, 1, CAST(? AS date));
"""
PORCENTAJE_MONEDERO = "SELECT porcentaje FROM dbo.monedero WITH (UPDLOCK,HOLDLOCK) WHERE id_cliente=?"
SALDO_VENTA = "SELECT saldo FROM dbo.v_saldo_cliente WHERE id_venta=?"

# Configuración
LEER_AJUSTE = "SELECT valor FROM dbo.app_config WHERE clave=?;"

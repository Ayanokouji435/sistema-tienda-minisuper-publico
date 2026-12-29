-- Una tienda nueva ya registra gramos, incluso cuando quedan menos de 200.
IF NOT EXISTS (SELECT 1 FROM dbo.producto WHERE unidad_medida = 'granel')
    AND NOT EXISTS (SELECT 1 FROM dbo.app_config WHERE clave = 'granel_legacy_kg_to_gramos_v1')
    INSERT dbo.app_config(clave, valor) VALUES ('granel_legacy_kg_to_gramos_v1', '1');
GO

-- El esquema público incluye los bloqueos de 0002, pero no los triggers
-- que contabilizan cada alta. No duplicar efectos en instalaciones anteriores.
IF COL_LENGTH('dbo.compra', 'numero_factura') IS NULL
    ALTER TABLE dbo.compra ADD numero_factura NVARCHAR(500) NULL;
IF COL_LENGTH('dbo.detalle_compra', 'tipo_unidad_compra') IS NULL
    ALTER TABLE dbo.detalle_compra ADD tipo_unidad_compra NVARCHAR(20) NULL;
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.triggers t
    JOIN sys.trigger_events e ON e.object_id = t.object_id
    WHERE t.parent_id = OBJECT_ID('dbo.detalle_venta') AND e.type_desc = 'INSERT'
      AND t.name <> 'trg_detalle_venta_lock' AND t.is_disabled = 0
)
EXEC(N'
CREATE TRIGGER dbo.trg_alta_venta_minisuper ON dbo.detalle_venta
AFTER INSERT AS
BEGIN
    SET NOCOUNT ON;

    UPDATE p SET stock = p.stock - d.cantidad, actualizado_en = SYSDATETIME()
    FROM dbo.producto p
    JOIN (
        SELECT id_producto, SUM(cantidad) AS cantidad
        FROM inserted GROUP BY id_producto
    ) d ON d.id_producto = p.id_producto;

    UPDATE c SET total = c.total + d.importe
    FROM dbo.venta c
    JOIN (
        SELECT id_venta, SUM(total_linea) AS importe
        FROM inserted GROUP BY id_venta
    ) d ON d.id_venta = c.id_venta;

    INSERT dbo.movimiento_inventario
        (fecha, id_producto, tipo, cantidad, referencia_tipo, referencia_id, id_empleado)
    SELECT c.fecha, d.id_producto, ''S'', d.cantidad, ''VENTA'', c.id_venta, c.id_empleado
    FROM inserted d JOIN dbo.venta c ON c.id_venta = d.id_venta;
END;');
GO

IF NOT EXISTS (
    SELECT 1 FROM sys.triggers t
    JOIN sys.trigger_events e ON e.object_id = t.object_id
    WHERE t.parent_id = OBJECT_ID('dbo.detalle_compra') AND e.type_desc = 'INSERT'
      AND t.name <> 'trg_detalle_compra_lock' AND t.is_disabled = 0
)
EXEC(N'
CREATE TRIGGER dbo.trg_alta_compra_minisuper ON dbo.detalle_compra
AFTER INSERT AS
BEGIN
    SET NOCOUNT ON;

    UPDATE p SET stock = p.stock + d.cantidad, actualizado_en = SYSDATETIME(),
        costo_promedio = ROUND((
            p.stock * COALESCE(NULLIF(p.costo_promedio, 0), p.precio_compra, 0)
            + d.importe * CASE WHEN p.unidad_medida = ''granel'' THEN 1000 ELSE 1 END
        ) / (p.stock + d.cantidad), 2)
    FROM dbo.producto p
    JOIN (
        SELECT id_producto, SUM(cantidad) AS cantidad, SUM(cantidad * costo) AS importe
        FROM inserted GROUP BY id_producto
    ) d ON d.id_producto = p.id_producto;

    UPDATE c SET total = c.total + d.importe
    FROM dbo.compra c
    JOIN (
        SELECT id_compra, SUM(subtotal) AS importe
        FROM inserted GROUP BY id_compra
    ) d ON d.id_compra = c.id_compra;

    INSERT dbo.movimiento_inventario
        (fecha, id_producto, tipo, cantidad, referencia_tipo, referencia_id, id_empleado)
    SELECT c.fecha, d.id_producto, ''E'', d.cantidad, ''COMPRA'', c.id_compra, c.id_empleado
    FROM inserted d JOIN dbo.compra c ON c.id_compra = d.id_compra;
END;');
GO

CREATE PROCEDURE dbo.sp_registrar_compra
    @id_proveedor INT,
    @id_empleado INT,
    @detalle_json NVARCHAR(MAX),
    @fecha DATETIME2,
    @numero_factura NVARCHAR(500) = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;
    BEGIN TRANSACTION;

    INSERT dbo.compra(fecha, total, id_proveedor, id_empleado, numero_factura)
    VALUES (ISNULL(@fecha, SYSDATETIME()), 0, @id_proveedor, @id_empleado, @numero_factura);
    DECLARE @id BIGINT = SCOPE_IDENTITY();

    INSERT dbo.detalle_compra(id_compra, id_producto, cantidad, costo, tipo_unidad_compra)
    SELECT @id, id_producto, cantidad, costo, tipo_unidad_compra
    FROM OPENJSON(@detalle_json) WITH (
        id_producto INT, cantidad INT, costo DECIMAL(12,6), tipo_unidad_compra NVARCHAR(20)
    );

    COMMIT;
    SELECT id_compra, total FROM dbo.compra WHERE id_compra = @id;
END;
GO

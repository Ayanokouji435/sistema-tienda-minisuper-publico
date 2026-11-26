-- 0002: refuerza la integridad de ventas/compras sin reescribir los triggers
-- historicos. Agrega un trigger que corre PRIMERO, valida cantidades positivas y
-- bloquea las filas de producto afectadas antes de que el trigger original
-- consulte/actualice el stock. Asi dos cajas concurrentes no pueden vender el
-- mismo stock por una condicion de carrera.
SET NOCOUNT ON;

IF OBJECT_ID(N'dbo.trg_detalle_venta_lock', N'TR') IS NOT NULL
    DROP TRIGGER dbo.trg_detalle_venta_lock;
GO

CREATE TRIGGER dbo.trg_detalle_venta_lock
ON dbo.detalle_venta
AFTER INSERT, UPDATE, DELETE
AS
BEGIN
    SET NOCOUNT ON;

    IF EXISTS (
        SELECT 1 FROM inserted
        WHERE cantidad IS NULL OR cantidad <= 0 OR cantidad <> FLOOR(cantidad)
    )
    BEGIN
        RAISERROR(N'Cantidad invalida: la cantidad vendida debe ser un entero mayor a 0.', 16, 1);
        ROLLBACK TRANSACTION;
        RETURN;
    END

    IF EXISTS (
        SELECT 1
        FROM inserted i
        LEFT JOIN dbo.producto p ON p.id_producto = i.id_producto
        WHERE p.id_producto IS NULL
           OR ISNULL(p.activo, 0) <> 1
           OR ISNULL(p.id_estatus, 1) <> 1
           OR ISNULL(p.eliminado, 0) <> 0
    )
    BEGIN
        RAISERROR(N'Producto invalido: inexistente, inactivo o eliminado.', 16, 1);
        ROLLBACK TRANSACTION;
        RETURN;
    END

    DECLARE @Productos TABLE (id_producto INT PRIMARY KEY);
    INSERT INTO @Productos (id_producto)
    SELECT id_producto FROM inserted
    UNION
    SELECT id_producto FROM deleted;

    -- Bloqueo pesimista por llave para serializar operaciones sobre el mismo
    -- producto. El trigger original hara la validacion/actualizacion real.
    UPDATE p
    SET p.stock = p.stock
    FROM dbo.producto p WITH (UPDLOCK, HOLDLOCK)
    INNER JOIN @Productos x ON x.id_producto = p.id_producto;
END;
GO

EXEC sp_settriggerorder @triggername = N'dbo.trg_detalle_venta_lock', @order = N'First', @stmttype = N'INSERT';
EXEC sp_settriggerorder @triggername = N'dbo.trg_detalle_venta_lock', @order = N'First', @stmttype = N'UPDATE';
EXEC sp_settriggerorder @triggername = N'dbo.trg_detalle_venta_lock', @order = N'First', @stmttype = N'DELETE';
GO

IF OBJECT_ID(N'dbo.trg_detalle_compra_lock', N'TR') IS NOT NULL
    DROP TRIGGER dbo.trg_detalle_compra_lock;
GO

CREATE TRIGGER dbo.trg_detalle_compra_lock
ON dbo.detalle_compra
AFTER INSERT, UPDATE, DELETE
AS
BEGIN
    SET NOCOUNT ON;

    IF EXISTS (
        SELECT 1 FROM inserted
        WHERE cantidad IS NULL OR cantidad <= 0 OR cantidad <> FLOOR(cantidad)
    )
    BEGIN
        RAISERROR(N'Cantidad invalida: la cantidad comprada debe ser un entero mayor a 0.', 16, 1);
        ROLLBACK TRANSACTION;
        RETURN;
    END

    IF EXISTS (
        SELECT 1
        FROM inserted i
        LEFT JOIN dbo.producto p ON p.id_producto = i.id_producto
        WHERE p.id_producto IS NULL
           OR ISNULL(p.activo, 0) <> 1
           OR ISNULL(p.id_estatus, 1) <> 1
           OR ISNULL(p.eliminado, 0) <> 0
    )
    BEGIN
        RAISERROR(N'Producto invalido: inexistente, inactivo o eliminado.', 16, 1);
        ROLLBACK TRANSACTION;
        RETURN;
    END

    DECLARE @Productos TABLE (id_producto INT PRIMARY KEY);
    INSERT INTO @Productos (id_producto)
    SELECT id_producto FROM inserted
    UNION
    SELECT id_producto FROM deleted;

    UPDATE p
    SET p.stock = p.stock
    FROM dbo.producto p WITH (UPDLOCK, HOLDLOCK)
    INNER JOIN @Productos x ON x.id_producto = p.id_producto;
END;
GO

EXEC sp_settriggerorder @triggername = N'dbo.trg_detalle_compra_lock', @order = N'First', @stmttype = N'INSERT';
EXEC sp_settriggerorder @triggername = N'dbo.trg_detalle_compra_lock', @order = N'First', @stmttype = N'UPDATE';
EXEC sp_settriggerorder @triggername = N'dbo.trg_detalle_compra_lock', @order = N'First', @stmttype = N'DELETE';
GO

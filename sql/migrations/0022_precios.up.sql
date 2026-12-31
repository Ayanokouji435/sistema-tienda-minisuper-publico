CREATE TABLE dbo.historial_precio (
    id_cambio BIGINT IDENTITY PRIMARY KEY,
    fecha_utc DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    id_producto INT NOT NULL REFERENCES dbo.producto(id_producto),
    id_empleado INT NULL REFERENCES dbo.empleado(id_empleado),
    venta_anterior DECIMAL(12,2) NULL,
    venta_actual DECIMAL(12,2) NULL,
    compra_anterior DECIMAL(12,2) NULL,
    compra_actual DECIMAL(12,2) NULL
);
CREATE INDEX IX_precio_producto ON dbo.historial_precio(id_producto,id_cambio);
GO
CREATE TRIGGER dbo.trg_historial_precio ON dbo.producto AFTER UPDATE AS
BEGIN
    SET NOCOUNT ON;
    IF NOT (UPDATE(precio_compra) OR UPDATE(precio_venta)) RETURN;
    INSERT dbo.historial_precio(id_producto,id_empleado,venta_anterior,venta_actual,compra_anterior,compra_actual)
    SELECT i.id_producto,CASE WHEN UPDATE(actualizado_por) THEN i.actualizado_por END,
           d.precio_venta,i.precio_venta,d.precio_compra,i.precio_compra
    FROM inserted i JOIN deleted d ON d.id_producto=i.id_producto
    WHERE EXISTS (SELECT i.precio_venta,i.precio_compra EXCEPT SELECT d.precio_venta,d.precio_compra);
END;

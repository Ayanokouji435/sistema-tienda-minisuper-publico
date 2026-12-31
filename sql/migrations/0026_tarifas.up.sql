CREATE TABLE dbo.tarifa_venta (
    id_producto INT PRIMARY KEY REFERENCES dbo.producto(id_producto),
    paquete INT NULL CHECK (paquete>=2),
    caja INT NULL CHECK (caja>=2),
    minimo INT NULL CHECK (minimo>=2),
    mayoreo DECIMAL(12,2) NULL CHECK (mayoreo>0),
    actualizado_por INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    CHECK ((minimo IS NULL AND mayoreo IS NULL) OR (minimo IS NOT NULL AND mayoreo IS NOT NULL))
);
ALTER TABLE dbo.carrito_suspendido ADD cotizacion NVARCHAR(MAX) NULL CONSTRAINT CK_carrito_cotizacion CHECK (ISJSON(cotizacion)=1);

-- Solo la confirmación verificada produce una venta y un movimiento de inventario.
IF OBJECT_ID(N'dbo.orden_cobro', N'U') IS NULL
BEGIN
    CREATE TABLE dbo.orden_cobro (
        orden CHAR(32) NOT NULL PRIMARY KEY,
        empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
        cliente INT NOT NULL REFERENCES dbo.cliente(id_cliente),
        metodo VARCHAR(20) NOT NULL,
        proveedor VARCHAR(20) NOT NULL,
        total DECIMAL(12,2) NOT NULL CHECK (total > 0),
        detalle NVARCHAR(MAX) NOT NULL,
        solicitud VARCHAR(160) NOT NULL,
        comercio VARCHAR(64) NOT NULL,
        enlace NVARCHAR(2048) NOT NULL,
        creada DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
        estado VARCHAR(16) NOT NULL DEFAULT 'PENDIENTE',
        id_venta BIGINT NULL REFERENCES dbo.venta(id_venta),
        UNIQUE(proveedor, solicitud)
    );
    CREATE INDEX IX_orden_caja ON dbo.orden_cobro (estado, empleado, creada);
    CREATE UNIQUE INDEX UX_orden_venta ON dbo.orden_cobro(id_venta) WHERE id_venta IS NOT NULL;
END;

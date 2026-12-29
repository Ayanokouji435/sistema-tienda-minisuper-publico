CREATE TABLE dbo.carrito_suspendido (
    id UNIQUEIDENTIFIER NOT NULL PRIMARY KEY,
    empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    cliente INT NULL REFERENCES dbo.cliente(id_cliente),
    fecha DATETIME2 NOT NULL,
    detalle NVARCHAR(MAX) NOT NULL CHECK (ISJSON(detalle)=1),
    revision INT NOT NULL DEFAULT 1,
    estado VARCHAR(12) NOT NULL DEFAULT 'SUSPENDIDO'
        CHECK (estado IN ('SUSPENDIDO','DESCARTADO','COBRADO','ORDEN'))
);
CREATE INDEX IX_carrito_empleado ON dbo.carrito_suspendido(empleado,estado,fecha);

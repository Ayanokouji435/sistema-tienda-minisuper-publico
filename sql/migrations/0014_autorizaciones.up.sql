CREATE TABLE dbo.pin_supervision (
    id_empleado INT PRIMARY KEY REFERENCES dbo.empleado(id_empleado),
    hash_pin VARCHAR(100) NOT NULL,
    actualizado DATETIME2 NOT NULL,
    fallos INT NOT NULL DEFAULT 0,
    bloqueo DATETIME2 NULL
);
CREATE TABLE dbo.autorizacion_precio (
    id_venta BIGINT NOT NULL REFERENCES dbo.venta(id_venta),
    id_producto INT NOT NULL REFERENCES dbo.producto(id_producto),
    autorizado_por INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    catalogo DECIMAL(16,6) NOT NULL,
    aplicado DECIMAL(16,6) NOT NULL,
    motivo NVARCHAR(160) NOT NULL,
    PRIMARY KEY(id_venta,id_producto)
);

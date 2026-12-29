-- Archivo de comprobantes externos por venta. Desvincular conserva el original.
CREATE TABLE dbo.cfdi_venta (
    id_cfdi BIGINT IDENTITY PRIMARY KEY,
    id_venta BIGINT NOT NULL REFERENCES dbo.venta(id_venta),
    folio UNIQUEIDENTIFIER NOT NULL,
    emisor NVARCHAR(13) NOT NULL,
    receptor NVARCHAR(13) NOT NULL,
    total DECIMAL(12,2) NOT NULL CHECK(total>0),
    comprobante VARBINARY(MAX) NOT NULL CHECK(DATALENGTH(comprobante) BETWEEN 1 AND 2000000),
    registrado DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    registrado_por INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    retirado DATETIME2 NULL,
    retirado_por INT NULL REFERENCES dbo.empleado(id_empleado),
    motivo NVARCHAR(200) NULL,
    CONSTRAINT CK_cfdi_retiro CHECK (
        (retirado IS NULL AND retirado_por IS NULL AND motivo IS NULL) OR
        (retirado IS NOT NULL AND retirado_por IS NOT NULL AND motivo IS NOT NULL)
    )
);
CREATE UNIQUE INDEX UX_cfdi_venta ON dbo.cfdi_venta(id_venta) WHERE retirado IS NULL;
CREATE UNIQUE INDEX UX_cfdi_folio ON dbo.cfdi_venta(folio) WHERE retirado IS NULL;
CREATE INDEX IX_cfdi_historial ON dbo.cfdi_venta(id_venta,id_cfdi);

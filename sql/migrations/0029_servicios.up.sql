CREATE TABLE dbo.servicio_caja (
    operacion UNIQUEIDENTIFIER PRIMARY KEY,
    folio VARCHAR(30) NOT NULL UNIQUE,
    id_turno BIGINT NOT NULL REFERENCES dbo.turno_caja(id_turno),
    fecha DATETIME2 NOT NULL,
    sku VARCHAR(20) NOT NULL,
    concepto NVARCHAR(160) NOT NULL,
    referencia VARCHAR(20) NOT NULL,
    importe DECIMAL(12,2) NOT NULL CHECK (importe>0),
    estado VARCHAR(12) NOT NULL DEFAULT 'PENDIENTE' CHECK (estado IN ('PENDIENTE','APROBADO','RECHAZADO')),
    autorizacion NVARCHAR(100),
    resuelto_por INT NULL REFERENCES dbo.empleado(id_empleado)
);
CREATE INDEX ix_servicio_pendiente ON dbo.servicio_caja(estado,id_turno);

CREATE TABLE dbo.timbrado (
    id_venta BIGINT NOT NULL REFERENCES dbo.venta(id_venta),
    ambiente VARCHAR(12) NOT NULL CHECK (ambiente IN ('PRUEBAS','PRODUCCION')),
    solicitud NVARCHAR(MAX) NOT NULL,
    externo VARCHAR(100),
    comprobante VARBINARY(MAX),
    iniciado_por INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    PRIMARY KEY (id_venta,ambiente)
);

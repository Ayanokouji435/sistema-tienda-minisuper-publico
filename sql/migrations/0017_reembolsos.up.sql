-- El intento sobrevive a un corte de red entre la pasarela y la caja.
CREATE TABLE dbo.reembolso_proveedor (
    operacion UNIQUEIDENTIFIER PRIMARY KEY,
    id_venta BIGINT NOT NULL REFERENCES dbo.venta(id_venta),
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    id_turno BIGINT NULL REFERENCES dbo.turno_caja(id_turno),
    efectivo DECIMAL(12,2) NOT NULL CHECK(efectivo>=0),
    electronico DECIMAL(12,2) NOT NULL CHECK(electronico>0),
    proveedor VARCHAR(16) NOT NULL CHECK(proveedor IN ('CLIP','MERCADO_PAGO')),
    pago VARCHAR(64) NOT NULL,
    solicitud NVARCHAR(MAX) NOT NULL CHECK(ISJSON(solicitud)=1),
    creado DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
    estado VARCHAR(12) NOT NULL DEFAULT 'PENDIENTE' CHECK(estado IN ('PENDIENTE','RECHAZADO','REGISTRADO')),
    externo VARCHAR(56) NULL,
    resolucion NVARCHAR(180) NULL,
    resuelto DATETIME2 NULL,
    resuelto_por INT NULL REFERENCES dbo.empleado(id_empleado),
    CONSTRAINT CK_reembolso_efectivo CHECK(
        (id_turno IS NULL AND efectivo=0) OR (id_turno IS NOT NULL AND efectivo>0)
    )
);
CREATE UNIQUE INDEX UX_reembolso_pendiente ON dbo.reembolso_proveedor(id_venta) WHERE estado='PENDIENTE';
CREATE INDEX IX_reembolso_turno ON dbo.reembolso_proveedor(id_turno,estado) INCLUDE(efectivo);
CREATE UNIQUE INDEX UX_reembolso_externo ON dbo.reembolso_proveedor(proveedor,externo) WHERE externo IS NOT NULL;

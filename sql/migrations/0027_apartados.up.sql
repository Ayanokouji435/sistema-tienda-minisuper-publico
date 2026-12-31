CREATE TABLE dbo.apartado (
    id_apartado BIGINT IDENTITY PRIMARY KEY,
    id_cliente INT NOT NULL REFERENCES dbo.cliente(id_cliente),
    fecha DATETIME2 NOT NULL,
    vence DATE NOT NULL,
    detalle NVARCHAR(MAX) NOT NULL CHECK(ISJSON(detalle)=1),
    total DECIMAL(12,2) NOT NULL CHECK(total>0),
    pagado DECIMAL(12,2) NOT NULL,
    estado VARCHAR(12) NOT NULL DEFAULT 'ACTIVO' CHECK (estado IN ('ACTIVO','ENTREGADO','CANCELADO')),
    id_venta BIGINT NULL REFERENCES dbo.venta(id_venta),
    CHECK (pagado BETWEEN 0 AND total)
);
CREATE TABLE dbo.abono_apartado (
    operacion UNIQUEIDENTIFIER PRIMARY KEY,
    id_apartado BIGINT NOT NULL REFERENCES dbo.apartado(id_apartado),
    id_turno BIGINT NOT NULL REFERENCES dbo.turno_caja(id_turno),
    fecha DATETIME2 NOT NULL,
    importe DECIMAL(12,2) NOT NULL CHECK(importe<>0)
);
CREATE INDEX IX_apartado_activo ON dbo.apartado(estado,id_apartado) INCLUDE(vence);
CREATE TABLE dbo.envase (
    id_envase BIGINT IDENTITY PRIMARY KEY,
    operacion UNIQUEIDENTIFIER UNIQUE NOT NULL,
    id_turno BIGINT NOT NULL REFERENCES dbo.turno_caja(id_turno),
    fecha DATETIME2 NOT NULL,
    concepto NVARCHAR(90) NOT NULL,
    deposito DECIMAL(12,2) NOT NULL CHECK(deposito>0),
    cantidad INT NOT NULL CHECK(cantidad>0),
    devueltos INT NOT NULL DEFAULT 0,
    CHECK (devueltos BETWEEN 0 AND cantidad)
);
CREATE TABLE dbo.retorno_envase (
    operacion UNIQUEIDENTIFIER PRIMARY KEY,
    id_envase BIGINT NOT NULL REFERENCES dbo.envase(id_envase),
    id_turno BIGINT NOT NULL REFERENCES dbo.turno_caja(id_turno),
    fecha DATETIME2 NOT NULL,
    cantidad INT NOT NULL CHECK(cantidad>0)
);

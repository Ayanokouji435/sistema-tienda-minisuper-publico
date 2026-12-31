CREATE TABLE dbo.pedido_compra (
    id_pedido BIGINT IDENTITY PRIMARY KEY,
    operacion UNIQUEIDENTIFIER NOT NULL UNIQUE,
    id_proveedor INT NOT NULL REFERENCES dbo.proveedor(id_proveedor),
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    fecha DATETIME2 NOT NULL,
    revision INT NOT NULL DEFAULT 1,
    estado VARCHAR(12) NOT NULL DEFAULT 'PENDIENTE' CHECK (estado IN ('PENDIENTE','PARCIAL','COMPLETO','CANCELADO')),
    cancelado_por INT NULL REFERENCES dbo.empleado(id_empleado)
);
CREATE TABLE dbo.partida_pedido (
    id_pedido BIGINT NOT NULL REFERENCES dbo.pedido_compra(id_pedido),
    id_producto INT NOT NULL REFERENCES dbo.producto(id_producto),
    unidad NVARCHAR(30) NOT NULL,
    solicitado INT NOT NULL CHECK (solicitado>0),
    recibido INT NOT NULL DEFAULT 0,
    costo DECIMAL(12,6) NOT NULL CHECK (costo>0),
    PRIMARY KEY (id_pedido,id_producto),
    CHECK (recibido BETWEEN 0 AND solicitado)
);
CREATE TABLE dbo.recepcion_pedido (
    id_compra BIGINT PRIMARY KEY REFERENCES dbo.compra(id_compra),
    id_pedido BIGINT NOT NULL REFERENCES dbo.pedido_compra(id_pedido),
    revision INT NOT NULL,
    UNIQUE (id_pedido,revision)
);
CREATE TABLE dbo.factura_compra (
    folio UNIQUEIDENTIFIER PRIMARY KEY,
    id_compra BIGINT NOT NULL UNIQUE REFERENCES dbo.compra(id_compra),
    emisor NVARCHAR(13) NOT NULL,
    xml_original VARBINARY(MAX) NOT NULL
);

CREATE TABLE dbo.sucursal (
    id_sucursal INT IDENTITY PRIMARY KEY,
    nombre NVARCHAR(80) NOT NULL UNIQUE,
    creada DATETIME2 NOT NULL DEFAULT SYSDATETIME(),
    id_empleado INT NULL REFERENCES dbo.empleado(id_empleado)
);
INSERT dbo.sucursal(nombre) VALUES (N'Matriz');
CREATE TABLE dbo.existencia_sucursal (
    id_sucursal INT NOT NULL REFERENCES dbo.sucursal(id_sucursal) CHECK(id_sucursal>1),
    id_producto INT NOT NULL REFERENCES dbo.producto(id_producto),
    lote BIGINT NOT NULL DEFAULT 0 CHECK(lote>=0),
    cantidad INT NOT NULL CHECK(cantidad>=0),
    PRIMARY KEY(id_sucursal,id_producto,lote)
);
CREATE TABLE dbo.traspaso (
    id_traspaso BIGINT IDENTITY PRIMARY KEY,
    operacion UNIQUEIDENTIFIER NOT NULL UNIQUE,
    origen INT NOT NULL REFERENCES dbo.sucursal(id_sucursal),
    destino INT NOT NULL REFERENCES dbo.sucursal(id_sucursal),
    id_producto INT NOT NULL REFERENCES dbo.producto(id_producto),
    id_lote BIGINT NULL REFERENCES dbo.lote_producto(id_lote),
    cantidad INT NOT NULL CHECK(cantidad>0),
    motivo NVARCHAR(120) NOT NULL,
    fecha DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    CHECK(origen<>destino)
);

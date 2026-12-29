CREATE TABLE dbo.lote_producto (
    id_lote BIGINT IDENTITY PRIMARY KEY,
    id_producto INT NOT NULL REFERENCES dbo.producto(id_producto),
    codigo NVARCHAR(60) NOT NULL,
    caducidad DATE NOT NULL,
    saldo INT NOT NULL CHECK(saldo>=0),
    UNIQUE(id_producto, codigo)
);
CREATE INDEX IX_lote_salida ON dbo.lote_producto(id_producto,caducidad,id_lote) INCLUDE(saldo);
CREATE TABLE dbo.movimiento_lote (
    id_movimiento BIGINT IDENTITY PRIMARY KEY,
    id_lote BIGINT NOT NULL REFERENCES dbo.lote_producto(id_lote),
    fecha DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    variacion INT NOT NULL CHECK(variacion<>0),
    tipo VARCHAR(12) NOT NULL CHECK(tipo IN ('ASIGNACION','COMPRA','VENTA','AJUSTE','DEVOLUCION')),
    referencia BIGINT NULL,
    id_venta BIGINT NULL REFERENCES dbo.venta(id_venta)
);
CREATE INDEX IX_lote_venta ON dbo.movimiento_lote(id_venta,id_lote);
ALTER TABLE dbo.inventario_ajuste ADD costo_perdida DECIMAL(18,2) NULL;

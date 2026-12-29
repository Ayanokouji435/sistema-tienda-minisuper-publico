-- Costo por pieza o kilogramo. Para el historial previo se toma la mejor estimación disponible.
CREATE TABLE dbo.costo_venta (
    id_detalle BIGINT PRIMARY KEY REFERENCES dbo.detalle_venta(id_detalle),
    costo DECIMAL(16,4) NOT NULL,
    divisor INT NOT NULL CHECK(divisor IN (1,1000)),
    estimado BIT NOT NULL
);
INSERT dbo.costo_venta(id_detalle,costo,divisor,estimado)
SELECT d.id_detalle,COALESCE(NULLIF(p.costo_promedio,0),p.precio_compra,0),
       CASE WHEN p.unidad_medida='granel' THEN 1000 ELSE 1 END,1
FROM dbo.detalle_venta d JOIN dbo.producto p ON p.id_producto=d.id_producto;

CREATE TABLE dbo.linea_credito (
    id_cliente INT PRIMARY KEY REFERENCES dbo.cliente(id_cliente),
    limite DECIMAL(12,2) NOT NULL CHECK(limite>=0),
    actualizado DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado)
);
ALTER TABLE dbo.devolucion ADD credito DECIMAL(12,2) NOT NULL
    CONSTRAINT DF_devolucion_credito DEFAULT 0 CONSTRAINT CK_devolucion_credito CHECK(credito>=0);
CREATE TABLE dbo.condicion_compra (
    id_compra BIGINT PRIMARY KEY REFERENCES dbo.compra(id_compra),
    a_credito BIT NOT NULL
);
CREATE TABLE dbo.mov_financiero (
    id_movimiento BIGINT IDENTITY PRIMARY KEY,
    operacion UNIQUEIDENTIFIER NOT NULL UNIQUE,
    fecha DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    tipo VARCHAR(12) NOT NULL,
    importe DECIMAL(12,2) NOT NULL CHECK(importe>0),
    id_venta BIGINT NULL REFERENCES dbo.venta(id_venta),
    id_compra BIGINT NULL REFERENCES dbo.compra(id_compra),
    id_turno BIGINT NULL REFERENCES dbo.turno_caja(id_turno),
    concepto NVARCHAR(120) NOT NULL,
    referencia VARCHAR(64) NULL,
    CHECK((id_turno IS NULL AND referencia IS NOT NULL) OR (id_turno IS NOT NULL AND referencia IS NULL)),
    CHECK((tipo='ABONO' AND id_venta IS NOT NULL AND id_compra IS NULL)
       OR (tipo='PROVEEDOR' AND id_compra IS NOT NULL AND id_venta IS NULL)
       OR (tipo='GASTO' AND id_compra IS NULL AND id_venta IS NULL))
);
CREATE UNIQUE INDEX UX_mov_banco ON dbo.mov_financiero(referencia) WHERE referencia IS NOT NULL;
CREATE INDEX IX_mov_fecha ON dbo.mov_financiero(fecha);
CREATE INDEX IX_mov_venta ON dbo.mov_financiero(id_venta);
CREATE INDEX IX_mov_compra ON dbo.mov_financiero(id_compra);
CREATE TABLE dbo.conciliacion (
    id_venta BIGINT PRIMARY KEY REFERENCES dbo.cobro_electronico(id_venta),
    fecha DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    referencia VARCHAR(64) NOT NULL,
    deposito DECIMAL(12,2) NOT NULL CHECK(deposito>0),
    comision DECIMAL(12,2) NOT NULL CHECK(comision>=0)
);
GO
CREATE VIEW dbo.v_saldo_cliente AS
SELECT v.id_venta,v.id_cliente,v.fecha,v.total,
       CAST(v.total - ISNULL(d.importe,0) - ISNULL(a.importe,0) AS DECIMAL(14,2)) AS saldo
FROM dbo.venta v
OUTER APPLY (SELECT CAST(SUM(credito) AS DECIMAL(14,2)) importe FROM dbo.devolucion WHERE id_venta=v.id_venta) d
OUTER APPLY (SELECT CAST(SUM(importe) AS DECIMAL(14,2)) importe FROM dbo.mov_financiero WHERE id_venta=v.id_venta) a
WHERE v.metodo_pago='CREDITO';
GO
CREATE VIEW dbo.v_saldo_proveedor AS
SELECT c.id_compra,c.id_proveedor,c.fecha,c.total,
       CAST(c.total - ISNULL(a.importe,0) AS DECIMAL(14,2)) AS saldo
FROM dbo.compra c JOIN dbo.condicion_compra k ON k.id_compra=c.id_compra
OUTER APPLY (SELECT CAST(SUM(importe) AS DECIMAL(14,2)) importe FROM dbo.mov_financiero WHERE id_compra=c.id_compra) a
WHERE k.a_credito=1;
GO
CREATE VIEW dbo.v_costo_neto AS
SELECT v.fecha,CAST(d.cantidad*c.costo/c.divisor AS DECIMAL(26,7)) costo,c.estimado
FROM dbo.detalle_venta d JOIN dbo.venta v ON v.id_venta=d.id_venta
JOIN dbo.costo_venta c ON c.id_detalle=d.id_detalle
UNION ALL
SELECT r.fecha,-CAST(s.cantidad*c.costo/c.divisor AS DECIMAL(26,7)),c.estimado
FROM dbo.detalle_devolucion s JOIN dbo.devolucion r ON s.id_devolucion=r.id_devolucion
JOIN dbo.costo_venta c ON c.id_detalle=s.id_detalle
WHERE s.reponer=1;
GO
ALTER VIEW dbo.v_ventas_netas AS
SELECT id_venta,fecha,total,1 AS transacciones FROM dbo.venta
UNION ALL
SELECT id_venta,fecha,-(efectivo+electronico+credito),0 FROM dbo.devolucion;
GO
ALTER VIEW dbo.v_caja_neta AS
SELECT id_venta,fecha,id_empleado,metodo_pago,total FROM dbo.v_pagos_venta
WHERE metodo_pago IS NULL OR metodo_pago<>'CREDITO'
UNION ALL
SELECT id_venta,fecha,id_empleado,'EFECTIVO',-efectivo FROM dbo.devolucion WHERE efectivo>0
UNION ALL
SELECT d.id_venta,d.fecha,d.id_empleado,v.metodo_pago,-d.electronico
FROM dbo.devolucion d JOIN dbo.venta v ON d.id_venta=v.id_venta WHERE d.electronico>0;

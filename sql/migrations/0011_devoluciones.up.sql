CREATE TABLE dbo.devolucion (
    id_devolucion BIGINT IDENTITY PRIMARY KEY,
    operacion UNIQUEIDENTIFIER NOT NULL UNIQUE,
    id_venta BIGINT NOT NULL REFERENCES dbo.venta(id_venta),
    fecha DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    id_turno BIGINT NULL REFERENCES dbo.turno_caja(id_turno),
    tipo VARCHAR(12) NOT NULL CHECK(tipo IN ('CANCELACION','DEVOLUCION')),
    motivo NVARCHAR(200) NOT NULL,
    efectivo DECIMAL(12,2) NOT NULL CHECK(efectivo>=0),
    electronico DECIMAL(12,2) NOT NULL CHECK(electronico>=0),
    referencia VARCHAR(64) NULL,
    CONSTRAINT CK_devolucion_referencia CHECK (
        (electronico=0 AND referencia IS NULL) OR (electronico>0 AND referencia IS NOT NULL)
    )
);
CREATE INDEX IX_devolucion_venta ON dbo.devolucion(id_venta);
CREATE INDEX IX_devolucion_fecha ON dbo.devolucion(fecha);
CREATE UNIQUE INDEX UX_devolucion_referencia ON dbo.devolucion(referencia) WHERE referencia IS NOT NULL;
CREATE TABLE dbo.detalle_devolucion (
    id_devolucion BIGINT NOT NULL REFERENCES dbo.devolucion(id_devolucion),
    id_detalle BIGINT NOT NULL REFERENCES dbo.detalle_venta(id_detalle),
    cantidad INT NOT NULL CHECK(cantidad>0),
    importe DECIMAL(12,2) NOT NULL CHECK(importe>=0),
    reponer BIT NOT NULL,
    PRIMARY KEY(id_devolucion,id_detalle)
);
GO
-- Los reembolsos afectan al día y al turno en que se entregó el dinero.
CREATE VIEW dbo.v_caja_neta AS
SELECT id_venta,fecha,id_empleado,metodo_pago,total FROM dbo.v_pagos_venta
UNION ALL
SELECT id_venta,fecha,id_empleado,'EFECTIVO',-efectivo FROM dbo.devolucion WHERE efectivo>0
UNION ALL
SELECT d.id_venta,d.fecha,d.id_empleado,v.metodo_pago,-d.electronico
FROM dbo.devolucion d JOIN dbo.venta v ON d.id_venta=v.id_venta WHERE d.electronico>0;
GO
CREATE VIEW dbo.v_ventas_netas AS
SELECT id_venta,fecha,total,1 AS transacciones FROM dbo.venta
UNION ALL
SELECT id_venta,fecha,-(efectivo+electronico),0 FROM dbo.devolucion;
GO
CREATE VIEW dbo.v_partidas_netas AS
SELECT v.fecha,d.id_producto,d.cantidad,d.total_linea FROM dbo.detalle_venta d JOIN dbo.venta v ON v.id_venta=d.id_venta
UNION ALL
SELECT r.fecha,d.id_producto,-s.cantidad,-s.importe
FROM dbo.detalle_devolucion s JOIN dbo.devolucion r ON s.id_devolucion=r.id_devolucion
JOIN dbo.detalle_venta d ON d.id_detalle=s.id_detalle;
GO
CREATE VIEW dbo.v_saldos_turno AS
SELECT t.id_turno,t.id_empleado,t.cajero,t.apertura,t.fondo,t.cierre,t.nota,t.cerrado_por,
       t.ventas,t.efectivo,t.tarjeta,t.transferencia,t.entradas,t.retiros,t.gastos,t.contado,t.diferencia,
       d.reembolsos, CASE WHEN t.cierre IS NULL THEN t.esperado - d.reembolsos ELSE t.esperado END AS esperado
FROM dbo.v_turnos t
CROSS APPLY (
    SELECT CAST(ISNULL(SUM(efectivo),0) AS DECIMAL(16,2)) AS reembolsos
    FROM dbo.devolucion WHERE id_turno=t.id_turno
) d;

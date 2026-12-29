CREATE TABLE dbo.turno_caja (
    id_turno BIGINT IDENTITY PRIMARY KEY,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    apertura DATETIME2 NOT NULL,
    fondo DECIMAL(12,2) NOT NULL CHECK(fondo >= 0),
    cierre DATETIME2 NULL,
    cerrado_por INT NULL REFERENCES dbo.empleado(id_empleado),
    esperado DECIMAL(14,2) NULL,
    contado DECIMAL(14,2) NULL CHECK(contado >= 0),
    nota NVARCHAR(300) NULL,
    CONSTRAINT CK_turno_cierre CHECK (
        (cierre IS NULL AND cerrado_por IS NULL AND esperado IS NULL AND contado IS NULL)
        OR (cierre IS NOT NULL AND cerrado_por IS NOT NULL AND esperado IS NOT NULL AND contado IS NOT NULL)
    )
);
CREATE UNIQUE INDEX UX_turno_abierto ON dbo.turno_caja(id_empleado) WHERE cierre IS NULL;
CREATE INDEX IX_turno_empleado ON dbo.turno_caja(id_empleado, id_turno DESC);
CREATE TABLE dbo.movimiento_caja (
    id_movimiento BIGINT IDENTITY PRIMARY KEY,
    id_turno BIGINT NOT NULL REFERENCES dbo.turno_caja(id_turno),
    fecha DATETIME2 NOT NULL,
    id_empleado INT NOT NULL REFERENCES dbo.empleado(id_empleado),
    tipo VARCHAR(12) NOT NULL CHECK (tipo IN ('ENTRADA','RETIRO','GASTO')),
    importe DECIMAL(12,2) NOT NULL CHECK (importe>0),
    motivo NVARCHAR(200) NOT NULL,
    operacion UNIQUEIDENTIFIER NOT NULL UNIQUE
);
CREATE INDEX IX_movimiento_turno ON dbo.movimiento_caja(id_turno,id_movimiento);
ALTER TABLE dbo.venta ADD id_turno BIGINT NULL CONSTRAINT FK_venta_turno REFERENCES dbo.turno_caja(id_turno);
GO
CREATE INDEX IX_venta_turno ON dbo.venta(id_turno) INCLUDE(metodo_pago,total,efectivo_mixto);
GO
CREATE VIEW dbo.v_turnos AS
SELECT t.id_turno, t.id_empleado, e.nombre AS cajero, t.apertura, t.fondo, t.cierre, t.nota,
       c.nombre AS cerrado_por, v.ventas, v.efectivo, v.tarjeta, v.transferencia,
       m.entradas, m.retiros, m.gastos, t.contado, t.contado - t.esperado AS diferencia,
       COALESCE(t.esperado, t.fondo + CAST(v.efectivo AS DECIMAL(16,2)) + CAST(m.entradas AS DECIMAL(16,2))
           - CAST(m.retiros AS DECIMAL(16,2)) - CAST(m.gastos AS DECIMAL(16,2))) AS esperado
FROM dbo.turno_caja t
JOIN dbo.empleado e ON e.id_empleado=t.id_empleado
LEFT JOIN dbo.empleado c ON c.id_empleado=t.cerrado_por
CROSS APPLY (
    SELECT COUNT(*) AS ventas,
           COALESCE(SUM(CASE WHEN metodo_pago='EFECTIVO' THEN total ELSE efectivo_mixto END),0) AS efectivo,
           COALESCE(SUM(CASE WHEN metodo_pago='TARJETA' THEN total-efectivo_mixto END),0) AS tarjeta,
           COALESCE(SUM(CASE WHEN metodo_pago='TRANSFERENCIA' THEN total-efectivo_mixto END),0) AS transferencia
    FROM dbo.venta WHERE id_turno=t.id_turno
) v
CROSS APPLY (
    SELECT COALESCE(SUM(CASE WHEN tipo='ENTRADA' THEN importe END),0) AS entradas,
           COALESCE(SUM(CASE WHEN tipo='RETIRO' THEN importe END),0) AS retiros,
           COALESCE(SUM(CASE WHEN tipo='GASTO' THEN importe END),0) AS gastos
    FROM dbo.movimiento_caja WHERE id_turno=t.id_turno
) m;

IF EXISTS(SELECT 1 FROM dbo.turno_caja)
    THROW 51001, 'Hay turnos registrados. No se puede perder su historial.', 1;
GO
DROP VIEW dbo.v_turnos;
DROP INDEX IX_venta_turno ON dbo.venta;
ALTER TABLE dbo.venta DROP CONSTRAINT FK_venta_turno;
ALTER TABLE dbo.venta DROP COLUMN id_turno;
DROP TABLE dbo.movimiento_caja;
DROP TABLE dbo.turno_caja;

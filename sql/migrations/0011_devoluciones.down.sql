IF EXISTS(SELECT 1 FROM dbo.devolucion)
    THROW 51003, 'No se puede eliminar el historial de devoluciones.', 1;
GO
DROP VIEW dbo.v_saldos_turno;
DROP VIEW dbo.v_partidas_netas;
DROP VIEW dbo.v_ventas_netas;
DROP VIEW dbo.v_caja_neta;
DROP TABLE dbo.detalle_devolucion;
DROP TABLE dbo.devolucion;

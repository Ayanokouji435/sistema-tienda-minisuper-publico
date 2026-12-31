IF EXISTS (SELECT 1 FROM dbo.meta_venta) OR EXISTS (SELECT 1 FROM dbo.reporte_periodico WHERE activo=1 OR pdf IS NOT NULL)
    THROW 51004, 'Hay metas o informes registrados. No se pueden eliminar.', 1;
DROP TABLE dbo.reporte_periodico;
DROP TABLE dbo.meta_venta;

IF EXISTS (SELECT 1 FROM dbo.servicio_caja) OR EXISTS (SELECT 1 FROM dbo.timbrado)
    THROW 50000, 'Existen operaciones de servicios o timbrado. Se conserva el historial.', 1;
DROP TABLE dbo.timbrado, dbo.servicio_caja;

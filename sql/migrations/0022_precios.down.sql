IF EXISTS (SELECT 1 FROM dbo.historial_precio)
    THROW 51001, 'Hay cambios de precio registrados. La reversión borraría el historial.', 1;
DROP TRIGGER dbo.trg_historial_precio;
DROP TABLE dbo.historial_precio;

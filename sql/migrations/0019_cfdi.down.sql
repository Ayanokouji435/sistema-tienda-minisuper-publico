IF EXISTS(SELECT 1 FROM dbo.cfdi_venta)
    THROW 50001, 'Hay CFDI archivados. No se puede revertir.', 1;
DROP TABLE dbo.cfdi_venta;

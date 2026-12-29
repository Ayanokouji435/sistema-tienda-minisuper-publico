IF EXISTS(SELECT 1 FROM dbo.reembolso_proveedor)
    THROW 50001, 'Hay solicitudes de reembolso. No se puede revertir.', 1;
DROP TABLE dbo.reembolso_proveedor;

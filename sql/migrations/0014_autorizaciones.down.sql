IF EXISTS (SELECT 1 FROM dbo.pin_supervision) OR EXISTS (SELECT 1 FROM dbo.autorizacion_precio)
    THROW 50001, 'Hay autorizaciones registradas. No se puede revertir.', 1;
DROP TABLE dbo.autorizacion_precio,dbo.pin_supervision;

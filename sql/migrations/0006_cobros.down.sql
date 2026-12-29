IF OBJECT_ID(N'dbo.cobro_electronico', N'U') IS NOT NULL
BEGIN
    IF EXISTS (SELECT 1 FROM dbo.cobro_electronico)
        THROW 51000, 'Hay comprobantes electrónicos. No se puede retirar esta migración.', 1;
    DROP TABLE dbo.cobro_electronico;
END;

IF OBJECT_ID(N'dbo.orden_cobro', N'U') IS NOT NULL
BEGIN
    IF EXISTS (SELECT 1 FROM dbo.orden_cobro)
        THROW 51000, 'Existen órdenes de cobro. No se puede retirar esta migración.', 1;
    DROP TABLE dbo.orden_cobro;
END;

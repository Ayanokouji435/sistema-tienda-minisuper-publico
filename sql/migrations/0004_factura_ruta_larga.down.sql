-- Volver a 100 caracteres solo si ningun registro se truncaria.
IF EXISTS (SELECT 1 FROM dbo.compra WHERE LEN(numero_factura) > 100)
BEGIN
    ;THROW 50001, N'No se puede reducir numero_factura: hay rutas de mas de 100 caracteres.', 1;
END;
IF COL_LENGTH(N'dbo.compra', N'numero_factura') > 200
BEGIN
    ALTER TABLE dbo.compra ALTER COLUMN numero_factura NVARCHAR(100) NULL;
END;
